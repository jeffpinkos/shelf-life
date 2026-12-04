import io
import json
import uuid
import zipfile
from pathlib import Path

import psycopg
from psycopg import sql

from app import Store, Problem, ROOT
from recovery import RecoveryManager, inspect_archive
from test_app import PostgreSQLTestCase, PNG

class CollectionFeatureTests(PostgreSQLTestCase):
    def item(self,title="Book",**values):
        return self.store.create_item(dict(title=title,**values))["id"]

    def test_version_one_is_upgraded_once_without_losing_entries(self):
        with self.other_database() as url:
            key=str(uuid.uuid4())
            with psycopg.connect(url) as db:
                db.execute((ROOT/"schema.sql").read_text())
                db.execute("""INSERT INTO items(id,title,media_type,status,created_at,updated_at)
                    VALUES (%s,'Existing','book','not_started',now(),now())""",(key,))
            upgraded=Store(Path(self.temp.name)/"v1",database_url=url)
            self.assertEqual(upgraded.state()["items"][0]["id"],key)
            Store(Path(self.temp.name)/"v1",database_url=url)
            with upgraded.connect() as db:
                self.assertEqual([r["version"] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version")],[1,2])

    def test_newer_schema_is_rejected(self):
        with self.store.connect() as db:
            db.execute("INSERT INTO schema_migrations(version) VALUES (99)")
        with self.assertRaisesRegex(RuntimeError,"newer"):
            Store(self.temp.name,database_url=self.database_url)

    def test_item_trash_and_restore_preserve_sessions_and_photos(self):
        key=self.item(photos=[PNG])
        session=self.store.create_session(dict(item_id=key,occurred_on="2026-12-02",notes="Still here"))["id"]
        original=self.store.state()
        self.store.delete("items",key)
        self.assertFalse(self.store.state()["items"])
        self.assertFalse(self.store.state()["sessions"])
        self.assertFalse(self.store.state()["photos"])
        self.assertEqual(self.store.trash({})["entries"][0]["child_count"],1)
        self.store.restore_entry("items",key)
        self.assertEqual(self.store.state(),original)
        self.assertEqual(self.store.state()["sessions"][0]["id"],session)

    def test_removed_photo_can_be_recovered(self):
        key=self.item(photos=[PNG])
        photo=self.store.state()["photos"][0]["id"]
        self.store.update("items",key,{"remove_photos":[photo]})
        self.assertFalse(self.store.state()["photos"])
        self.assertEqual(self.store.trash({})["entries"][0]["kind"],"photos")
        self.store.restore_entry("photos",photo)
        self.assertEqual(self.store.state()["photos"][0]["id"],photo)

    def test_session_restore_requires_its_item(self):
        key=self.item()
        session=self.store.create_session(dict(item_id=key,occurred_on="2026-12-02"))["id"]
        self.store.delete("sessions",session)
        self.store.delete("items",key)
        with self.assertRaises(Problem):
            self.store.restore_entry("sessions",session)
        self.store.restore_entry("items",key)
        self.store.restore_entry("sessions",session)
        self.assertEqual(len(self.store.state()["sessions"]),1)

    def test_trashed_items_do_not_trigger_duplicate_warnings(self):
        first=self.item("Same")
        self.store.delete("items",first)
        self.item("Same")
        self.store.restore_entry("items",first)
        self.assertEqual(len(self.store.state()["items"]),2)

    def test_next_up_is_removed_when_finished(self):
        key=self.item(next_up=True)
        self.assertEqual(self.store.home()["counts"]["next_up"],1)
        self.store.create_session(dict(item_id=key,occurred_on="2026-12-02",status="completed"))
        self.assertFalse(self.store.state()["items"][0]["next_up"])
        self.assertEqual(self.store.home()["next_up_ids"],[])

    def test_collection_search_filters_sort_and_pages(self):
        for title,kind in [("Echo","book"),("Delta","book"),("Charlie","music"),("Bravo","book"),("Alpha","book")]:
            self.item(title,media_type=kind)
        data=self.store.collection({"limit":"2","page":"2","sort":"title"})
        self.assertEqual([item["title"] for item in data["items"]],["Charlie","Delta"])
        self.assertEqual((data["total"],data["pages"]),(5,3))
        self.assertEqual(self.store.collection({"media_type":"music"})["items"][0]["title"],"Charlie")
        self.assertEqual(self.store.collection({"q":"BRAV"})["total"],1)

    def test_search_percent_and_underscore_are_literals(self):
        self.item("100% real")
        self.item("1000 fake")
        self.item("Under_score")
        self.assertEqual(self.store.collection({"q":"%"})["total"],1)
        self.assertEqual(self.store.collection({"q":"_"})["total"],1)

    def test_diary_search_month_media_and_pagination(self):
        book=self.item()
        record=self.item("Record",media_type="music")
        for key,day,note in [(book,"2026-11-20","Unsettling"),(book,"2026-12-01","Fascinating"),(record,"2026-12-02","Unsettling groove")]:
            self.store.create_session(dict(item_id=key,occurred_on=day,notes=note))
        self.assertEqual(self.store.activity({"month":"2026-11"})["total"],1)
        self.assertEqual(self.store.activity({"q":"unsettling","media_type":"music"})["total"],1)
        self.assertEqual(self.store.activity({"limit":"1","page":"2"})["sessions"][0]["occurred_on"],"2026-12-01")

    def test_home_and_item_history_are_bounded(self):
        key=self.item()
        for index in range(35):
            self.store.create_session(dict(item_id=key,occurred_on="2026-12-02",position="Page "+str(index)))
        self.assertEqual(len(self.store.home()["sessions"]),5)
        detail=self.store.detail("items",key)
        self.assertEqual(len(detail["sessions"]),25)
        self.assertEqual(detail["summary"]["sessions"],35)
        self.assertEqual(detail["item"]["last_position"],"Page 34")

    def test_invalid_query_options_are_rejected(self):
        for query in ({"sort":"drop table"},{"limit":"many"},{"media_type":"unknown"},{"status":"unknown"}):
            with self.assertRaises(Problem):
                self.store.collection(query)
        with self.assertRaises(Problem):
            self.store.activity({"month":"2026-99"})

    def test_backup_manifest_status_and_trash_are_preserved(self):
        key=self.item(photos=[PNG])
        self.store.delete("items",key)
        raw=self.store.backup()
        preview=inspect_archive(raw)
        self.assertEqual(preview["counts"]["items"],1)
        self.assertEqual(len(preview["images"]),1)
        self.assertEqual(len(self.store.backup_status()["history"]),1)

    def test_backup_rejects_modified_bytes_and_unsafe_paths(self):
        raw=self.store.backup()
        source=zipfile.ZipFile(io.BytesIO(raw))
        target=io.BytesIO()
        with zipfile.ZipFile(target,"w") as archive:
            for name in source.namelist():
                archive.writestr(name,source.read(name)+(b"changed" if name=="collection.sql" else b""))
        with self.assertRaises(Problem):
            inspect_archive(target.getvalue())
        unsafe=io.BytesIO()
        with zipfile.ZipFile(unsafe,"w") as archive:
            archive.writestr("collection.sql","-- PostgreSQL database dump\n")
            archive.writestr("../outside","not allowed")
        with self.assertRaises(Problem):
            inspect_archive(unsafe.getvalue())

    def test_restore_rejects_psql_shell_commands(self):
        target=io.BytesIO()
        with zipfile.ZipFile(target,"w") as archive:
            archive.writestr("collection.sql","-- PostgreSQL database dump\n\\! echo unsafe\n")
        with self.assertRaises(Problem):
            inspect_archive(target.getvalue())

    def test_separate_restore_switch_and_restart_preserve_original(self):
        key=self.item("Original",photos=[PNG])
        manager=RecoveryManager(self.temp.name,self.database_url,Store)
        copy=manager.restore(self.store.backup(),"Recovered shelf")
        def cleanup():
            with psycopg.connect(self.admin_url,autocommit=True) as db:
                db.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(copy["database_name"])))
        self.addCleanup(cleanup)
        self.assertEqual(manager.active_id,"original")
        recovered=manager.activate(copy["id"])
        self.assertEqual(recovered.state()["items"][0]["id"],key)
        recovered.create_item({"title":"Only in copy"})
        self.assertEqual(len(self.store.state()["items"]),1)
        reopened=RecoveryManager(self.temp.name,self.database_url,Store)
        self.assertEqual(len(reopened.open_active().state()["items"]),2)
        self.assertEqual(reopened.activate("original").state()["items"][0]["title"],"Original")
        with psycopg.connect(self.admin_url) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM pg_roles WHERE rolname LIKE 'sl_restore_%%'").fetchone()[0],0)
