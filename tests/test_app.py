import base64
import io
import json
import sqlite3
import os
import subprocess
import uuid
from contextlib import contextmanager

import psycopg
from psycopg import sql
from psycopg.conninfo import make_conninfo
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
from unittest.mock import patch

from app import Store, Problem, create_server, postgres_environment
from migrate_sqlite import import_collection

PNG = "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAusB9Y9Zl1sAAAAASUVORK5CYII="


class PostgreSQLTestCase(unittest.TestCase):
    def setUp(self):
        self.admin_url = os.environ.get("TEST_DATABASE_URL")
        if not self.admin_url:
            raise RuntimeError("Run tests with python3 manage.py test; an isolated PostgreSQL test service is required.")
        self.temp = tempfile.TemporaryDirectory()
        self.database_name = "shelf_life_test_" + uuid.uuid4().hex
        with psycopg.connect(self.admin_url, autocommit=True) as db:
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(self.database_name)))
        self.database_url = make_conninfo(self.admin_url, dbname=self.database_name)
        self.store = Store(self.temp.name, database_url=self.database_url)

    def tearDown(self):
        with psycopg.connect(self.admin_url, autocommit=True) as db:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(self.database_name)))
        self.temp.cleanup()

    @contextmanager
    def other_database(self):
        name = "shelf_life_restore_" + uuid.uuid4().hex
        with psycopg.connect(self.admin_url, autocommit=True) as db:
            db.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            yield make_conninfo(self.admin_url, dbname=name)
        finally:
            with psycopg.connect(self.admin_url, autocommit=True) as db:
                db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))


class StoreTests(PostgreSQLTestCase):

    def item(self, title="Test Book", **fields):
        return self.store.create_item(dict(title=title, media_type="book", **fields))["id"]

    def session(self, item, **fields):
        return self.store.create_session({"item_id": item, "occurred_on": "2026-12-02", **fields})["id"]

    def test_empty_collection_and_restart_persistence(self):
        self.assertEqual(self.store.state(), dict(hauls=[], items=[], sessions=[], photos=[]))
        key = self.item(notes="An overall reaction.", condition="Well-loved")
        reopened = Store(self.temp.name, database_url=self.database_url)
        row = reopened.state()["items"][0]
        self.assertEqual((row["id"], row["notes"], row["condition"]), (key, "An overall reaction.", "Well-loved"))

    def test_mixed_haul_creates_all_items_atomically(self):
        key = self.store.create_haul(dict(name="Weekend", acquired_on="2026-11-28", items=[
            dict(title="Book", media_type="book"), dict(title="Record", media_type="music"),
            dict(title="Game", media_type="tabletop_game")]))["id"]
        state = self.store.state()
        self.assertEqual(len(state["items"]), 3)
        self.assertTrue(all(item["haul_id"] == key and item["acquired_on"] == "2026-11-28" for item in state["items"]))

    def test_invalid_item_does_not_save_partial_haul(self):
        with self.assertRaises(Problem):
            self.store.create_haul(dict(name="Invalid", acquired_on="2026-12-02", items=[
                dict(title="Valid", media_type="book"), dict(title="", media_type="book")]))
        self.assertFalse(self.store.state()["hauls"])
        self.assertFalse(self.store.state()["items"])

    def test_duplicate_warning_and_explicit_extra_copy(self):
        self.item("The Big Clock", creator="Kenneth Fearing")
        with self.assertRaises(Problem) as failure:
            self.item(" the big CLOCK! ", creator="Kenneth Fearing")
        self.assertEqual(failure.exception.status, 409)
        self.item("The Big Clock", creator="Kenneth Fearing", allow_duplicates=True)
        self.assertEqual(len(self.store.state()["items"]), 2)

    def test_duplicate_within_batch_and_missing_creator(self):
        self.item("Existing")
        with self.assertRaises(Problem):
            self.item("Existing", creator="An author")
        with self.assertRaises(Problem) as failure:
            self.store.create_haul(dict(name="Same batch", acquired_on="2026-12-02", items=[
                dict(title="New title", media_type="book"), dict(title="NEW TITLE", media_type="book")]))
        self.assertEqual(failure.exception.status, 409)
        self.assertEqual(len(self.store.state()["items"]), 1)

    def test_same_title_different_creator_or_medium_is_allowed(self):
        self.item("Home", creator="Author A")
        self.item("Home", creator="Author B")
        self.store.create_item(dict(title="Home", creator="Author A", media_type="film"))
        self.assertEqual(len(self.store.state()["items"]), 3)

    def test_editing_notes_does_not_warn_about_deliberate_duplicate(self):
        first = self.item("Copies")
        self.item("Copies", allow_duplicates=True)
        self.store.update("items", first, dict(notes="I like this copy."))
        self.assertEqual(next(i for i in self.store.state()["items"] if i["id"] == first)["notes"], "I like this copy.")

    def test_session_fields_zeroes_and_backdated_order(self):
        item = self.item()
        later = self.session(item, amount=0, minutes=0, position="Page 43", unit="pages", notes="A session.")
        earlier = self.session(item, occurred_on="2026-11-01", position="Page 8")
        sessions = self.store.state()["sessions"]
        self.assertEqual([s["id"] for s in sessions], [later, earlier])
        self.assertEqual((sessions[0]["amount"], sessions[0]["minutes"]), (0, 0))
        self.assertEqual(self.store.state()["items"][0]["status"], "in_progress")

    def test_finished_and_abandoned_are_excluded_from_pick(self):
        item = self.item()
        self.session(item, status="completed")
        self.session(item, notes="A second reading.")
        self.assertEqual(self.store.state()["items"][0]["status"], "completed")
        self.assertIsNone(self.store.pick()["id"])
        self.store.update("items", item, dict(status="abandoned"))
        self.assertIsNone(self.store.pick()["id"])

    def test_pick_avoids_current_item_when_another_is_available(self):
        first, second = self.item("One"), self.item("Two")
        self.assertEqual(self.store.pick(first)["id"], second)
        self.store.update("items", second, dict(status="completed"))
        self.assertEqual(self.store.pick(first)["id"], first)

    def test_session_edit_and_delete(self):
        item = self.item()
        key = self.session(item, amount=3, unit="chapters")
        self.store.update("sessions", key, dict(amount=4, position="Chapter 5", occurred_on="2026-11-19"))
        row = self.store.state()["sessions"][0]
        self.assertEqual((row["amount"], row["position"], row["occurred_on"]), (4, "Chapter 5", "2026-11-19"))
        self.store.delete("sessions", key)
        self.assertFalse(self.store.state()["sessions"])

    def test_deleting_haul_keeps_items_and_sessions(self):
        haul = self.store.create_haul(dict(name="Batch", acquired_on="2026-12-02", items=[dict(title="Book")]))["id"]
        item = self.store.state()["items"][0]["id"]
        self.session(item)
        self.store.delete("hauls", haul)
        self.assertEqual(self.store.state()["items"][0]["haul_id"], haul)
        self.assertEqual(len(self.store.state()["sessions"]), 1)

    def test_deleting_item_cascades_sessions_and_photo_records(self):
        item = self.item(photos=[PNG])
        self.session(item)
        self.store.delete("items", item)
        state = self.store.state()
        self.assertFalse(state["items"] or state["sessions"] or state["photos"])

    def test_backup_restores_database_and_all_photos(self):
        self.item(photos=[PNG])
        with zipfile.ZipFile(io.BytesIO(self.store.backup())) as archive:
            self.assertIn("RESTORE.txt", archive.namelist())
            self.assertGreater(len(archive.read("RESTORE.txt").decode().splitlines()), 6)
            images = [name for name in archive.namelist() if name.startswith("photos/")]
            self.assertEqual(len(images), 1)
            self.assertEqual(archive.read(images[0]), base64.b64decode(PNG.split(",")[1]))
            with self.other_database() as url:
                result = subprocess.run(
                    ["psql", "--set", "ON_ERROR_STOP=1"],
                    env=postgres_environment(url), input=archive.read("collection.sql"), capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode())
                restored_dir = Path(self.temp.name) / "restored"
                for filename in images:
                    target = restored_dir / filename
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(archive.read(filename))
                restored = Store(restored_dir, database_url=url)
                self.assertEqual(restored.state(), self.store.state())
                with zipfile.ZipFile(io.BytesIO(restored.backup())) as second_backup:
                    self.assertEqual(second_backup.read(images[0]), archive.read(images[0]))

    def test_failed_photo_write_rolls_back_database_and_files(self):
        original = self.store.save_photos
        calls = [0]
        def failing(*args):
            calls[0] += 1
            if calls[0] == 2:
                raise OSError("Simulated disk error")
            return original(*args)
        with patch.object(self.store, "save_photos", side_effect=failing):
            with self.assertRaises(OSError):
                self.store.create_haul(dict(name="Rollback", acquired_on="2026-12-02", photos=[PNG], items=[dict(title="Rollback item")]))
        self.assertFalse(self.store.state()["hauls"] or self.store.state()["items"] or self.store.state()["photos"])
        self.assertFalse(list(self.store.images.iterdir()))

    def test_validation_rejects_bad_dates_numbers_and_photos(self):
        item = self.item()
        for payload in (dict(minutes=-1), dict(amount=True), dict(minutes=float("nan")), dict(occurred_on="2026-02-30")):
            with self.assertRaises(Problem):
                self.session(item, **payload)
        with self.assertRaises(Problem):
            self.item("Bad photo", photos=["data:image/svg+xml;base64,PHN2Zz4="])
        self.assertFalse(self.store.state()["sessions"])

    def test_concurrent_duplicate_additions_are_serialized(self):
        barrier = threading.Barrier(2)
        results = []
        def add():
            barrier.wait()
            try:
                self.item("Same concurrent title")
                results.append("saved")
            except Problem as error:
                results.append(error.status)
        threads = [threading.Thread(target=add) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertCountEqual(results, ["saved", 409])


class ApiTests(PostgreSQLTestCase):
    def setUp(self):
        super().setUp()
        self.server = create_server(self.temp.name, 0, database_url=self.database_url)
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.02), daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:" + str(self.server.server_port)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        super().tearDown()

    def request(self, path, method="GET", data=None, headers=None):
        request_headers = {"X-Shelf-Life": "1", "Content-Type": "application/json"}
        request_headers.update(headers or {})
        payload = json.dumps(data).encode() if data is not None else None
        request = urllib.request.Request(self.base + path, method=method, data=payload, headers=request_headers)
        try:
            return urllib.request.urlopen(request)
        except urllib.error.HTTPError as error:
            return error

    def test_home_static_modules_and_state(self):
        for path, mime in (("/", "text/html"), ("/static/app.js", "text/javascript"), ("/static/styles.css", "text/css")):
            with self.request(path) as response:
                self.assertEqual(response.status, 200)
                self.assertIn(mime, response.headers["Content-Type"])
                self.assertTrue(response.read())
        with self.request("/api/state") as response:
            self.assertEqual(json.load(response)["items"], [])

    def test_create_edit_and_read_item_through_api(self):
        with self.request("/api/items", "POST", dict(title="API item", media_type="comic")) as response:
            self.assertEqual(response.status, 201)
            key = json.load(response)["id"]
        with self.request("/api/items/" + key, "PATCH", dict(notes="A reaction.")) as response:
            self.assertEqual(response.status, 200)
        with self.request("/api/state") as response:
            self.assertEqual(json.load(response)["items"][0]["notes"], "A reaction.")

    def test_origin_host_and_application_header_are_checked(self):
        for headers in ({"Origin": "https://another-site.example"}, {"Host": "another-site.example"}, {"X-Shelf-Life": ""}):
            with self.request("/api/items", "POST", dict(title="Blocked"), headers) as response:
                self.assertEqual(response.status, 403)
        self.assertFalse(self.server.store.state()["items"])

    def test_internal_files_and_traversal_are_not_served(self):
        for path in ("/app.py", "/data/shelf-life.sqlite3", "/static/../app.py", "/static/%2e%2e/app.py"):
            with self.request(path) as response:
                self.assertEqual(response.status, 404)

    def test_photo_round_trip_and_backup_download(self):
        with self.request("/api/items", "POST", dict(title="Photo", photos=[PNG])) as response:
            self.assertEqual(response.status, 201)
        photo = self.server.store.state()["photos"][0]["id"]
        with self.request("/photos/" + photo) as response:
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertEqual(response.read(), base64.b64decode(PNG.split(",")[1]))
        with self.request("/api/backup") as response:
            self.assertEqual(response.headers["Content-Type"], "application/zip")
            self.assertTrue(zipfile.is_zipfile(io.BytesIO(response.read())))

    def test_non_object_payload_is_rejected(self):
        with self.request("/api/items", "POST", ["invalid"]) as response:
            self.assertEqual(response.status, 400)



class PostgreSQLMigrationTests(PostgreSQLTestCase):
    def legacy(self):
        directory = Path(self.temp.name) / "legacy"
        directory.mkdir()
        path = directory / "shelf-life.sqlite3"
        with sqlite3.connect(path) as db:
            db.executescript((Path(__file__).parent / "legacy_schema.sql").read_text())
            stamp = "2026-12-02T18:00:00+00:00"
            haul, item, session, photo = (str(uuid.uuid4()) for _ in range(4))
            db.execute("INSERT INTO hauls VALUES (?,?,?,?,?,?)",
                       (haul, "Original haul", "2026-11-19", "Haul notes", stamp, stamp))
            db.execute("INSERT INTO items VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                       (item, haul, "Original book", "An author", "book", "in_progress",
                        "Well-loved", "An overall reaction.", "", stamp, stamp))
            db.execute("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?,?)",
                       (session, item, "2026-11-20", 0, 42, "pages", "Page 43", "Session notes", stamp, stamp))
            db.execute("INSERT INTO photos VALUES (?,?,?,?,?)",
                       (photo, "item", item, photo + ".png", "image/png"))
        images = directory / "photos"
        images.mkdir()
        (images / (photo + ".png")).write_bytes(base64.b64decode(PNG.split(",")[1]))
        return path, item, photo

    def test_import_preserves_ids_notes_dates_sessions_and_photos(self):
        source, item, photo = self.legacy()
        source_bytes = source.read_bytes()
        result = import_collection(source, self.store)
        self.assertEqual(result, {"status": "imported", "counts": {"hauls": 1, "items": 1, "sessions": 1, "photos": 1}})
        state = self.store.state()
        self.assertEqual(state["items"][0]["id"], item)
        self.assertEqual(state["items"][0]["acquired_on"], "")
        self.assertEqual(state["items"][0]["notes"], "An overall reaction.")
        self.assertEqual(state["sessions"][0]["occurred_on"], "2026-11-20")
        self.assertEqual(state["sessions"][0]["minutes"], 0)
        self.assertEqual(state["photos"][0]["id"], photo)
        self.assertEqual((self.store.images / (photo + ".png")).read_bytes(),
                         base64.b64decode(PNG.split(",")[1]))
        self.assertEqual(source.read_bytes(), source_bytes)

    def test_import_is_idempotent_and_detects_changed_source(self):
        source, _, _ = self.legacy()
        import_collection(source, self.store)
        self.assertEqual(import_collection(source, self.store)["status"], "already_imported")
        with sqlite3.connect(source) as db:
            db.execute("UPDATE items SET notes='A later change'")
        with self.assertRaisesRegex(ValueError, "changed"):
            import_collection(source, self.store)
        self.assertEqual(len(self.store.state()["items"]), 1)

    def test_import_refuses_nonempty_destination(self):
        source, _, _ = self.legacy()
        self.store.create_item({"title": "Already in PostgreSQL"})
        with self.assertRaisesRegex(ValueError, "not empty"):
            import_collection(source, self.store)
        self.assertEqual(self.store.state()["items"][0]["title"], "Already in PostgreSQL")
        self.assertFalse(list(self.store.images.iterdir()))

    def test_missing_source_photo_does_not_import_partial_data(self):
        source, _, photo = self.legacy()
        (source.parent / "photos" / (photo + ".png")).unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            import_collection(source, self.store)
        self.assertEqual(self.store.state(), {"hauls": [], "items": [], "sessions": [], "photos": []})

    def test_failed_import_rolls_back_rows_and_copied_photos(self):
        source, _, _ = self.legacy()
        with sqlite3.connect(source) as db:
            db.execute("UPDATE items SET created_at='invalid timestamp'")
        with self.assertRaises(psycopg.Error):
            import_collection(source, self.store)
        self.assertEqual(self.store.state(), {"hauls": [], "items": [], "sessions": [], "photos": []})
        self.assertFalse(list(self.store.images.iterdir()))

    def test_duplicate_checks_are_serialized_across_store_instances(self):
        other = Store(self.temp.name, database_url=self.database_url)
        barrier = threading.Barrier(2)
        outcomes = []
        def add(store):
            barrier.wait()
            try:
                store.create_item({"title": "Shared title"})
                outcomes.append("saved")
            except Problem as error:
                outcomes.append(error.status)
        threads = [threading.Thread(target=add, args=(store,)) for store in (self.store, other)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=20)
            self.assertFalse(thread.is_alive())
        self.assertCountEqual(outcomes, ["saved", 409])

    def test_postgresql_column_types_and_foreign_keys(self):
        with self.store.connect() as db:
            types = {row["column_name"]: row["data_type"] for row in db.execute(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_name='items'")}
        self.assertEqual(types["id"], "uuid")
        self.assertEqual(types["acquired_on"], "date")
        self.assertEqual(types["created_at"], "timestamp with time zone")


if __name__ == "__main__":
    unittest.main()
