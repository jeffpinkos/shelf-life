#!/usr/bin/env python3
"""Shelf Life: PostgreSQL-backed local collection application."""
import argparse
import base64
import binascii
import io
import json
import re
import os
import subprocess
from contextlib import contextmanager

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
import threading
import unicodedata
import uuid
import zipfile
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from domain import (
    ROOT, MEDIA, STATUSES, UNITS, MAX_PHOTO, MAX_BODY, Problem, now,
    text, day, number, normalized, read_item, read_photos, record, postgres_environment,
)
from db_schema import apply_schema
from collection_tools import CollectionTools
from recovery import RecoveryManager

from services import CollectionService
Store = CollectionService



class Handler(BaseHTTPRequestHandler):
    server_version = "ShelfLife/0.3"

    def log_message(self, format, *args):
        # Avoid logging user notes, titles, request bodies, or untrusted control characters.
        pass

    def reply(self, status, body, mime="application/json; charset=utf-8", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
                         "connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        for key, value in (headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def guard(self, mutation=False):
        port = self.server.server_port
        allowed = {"127.0.0.1:" + str(port), "localhost:" + str(port)}
        host = self.headers.get("Host", "")
        if host not in allowed:
            raise Problem("Shelf Life is available only from this computer.", 403, "local_only")
        origin = self.headers.get("Origin")
        if origin and origin not in {"http://" + h for h in allowed}:
            raise Problem("This request came from another website.", 403, "invalid_origin")
        if mutation and self.headers.get("X-Shelf-Life") != "1":
            raise Problem("The local application request header is missing.", 403, "invalid_origin")

    def body(self):
        if self.headers.get_content_type() != "application/json":
            raise Problem("Requests must contain JSON.", 415)
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            raise Problem("The request length is invalid.")
        if not 0 < length <= MAX_BODY:
            raise Problem("This request is too large. Use fewer or smaller photos.", 413)
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"),
                              parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
        except (ValueError, UnicodeError):
            raise Problem("The request contains invalid JSON.")
        if not isinstance(data, dict):
            raise Problem("The request must be a JSON object.")
        return data

    def archive_body(self):
        try:
            length = int(self.headers.get("Content-Length", "-1"))
        except ValueError:
            raise Problem("The backup length is invalid.")
        if not 0 < length <= 128 * 1024 * 1024:
            raise Problem("Choose a backup ZIP no larger than 128 MB.", 413)
        return self.rfile.read(length)

    def handle_request(self, method):
        try:
            self.guard(method != "GET")
            parsed = urlsplit(self.path)
            path = parsed.path
            store = self.server.store
            params = {key: values[-1] for key, values in parse_qs(parsed.query).items()}
            if method == "POST" and path in {"/api/restore-preview", "/api/restore-copy"}:
                raw = self.archive_body()
                if path == "/api/restore-preview":
                    return self.reply(200, self.server.recovery.preview(raw))
                return self.reply(201, self.server.recovery.restore(raw, params.get("name", "")))
            activation = re.fullmatch(r"/api/collections/(original|[a-f0-9-]{32,36})/activate", path)
            if method == "POST" and activation:
                self.body()
                self.server.store = self.server.recovery.activate(activation.group(1))
                return self.reply(200, {"collection_id": self.server.recovery.active_id})
            if method == "GET":
                if path == "/api/health":
                    with store.connect() as db:
                        db.execute("SELECT 1")
                    return self.reply(200, {"status": "ok", "database": "postgresql"})
                if path == "/api/home":
                    result = store.home(params.get("pick", ""))
                    result["collection_id"] = self.server.recovery.active_id
                    return self.reply(200, result)
                if path == "/api/collection":
                    return self.reply(200, store.collection(params))
                if path == "/api/activity":
                    return self.reply(200, store.activity(params))
                if path == "/api/trash":
                    return self.reply(200, store.trash(params))
                if path == "/api/backup-status":
                    result = store.backup_status()
                    result.update(self.server.recovery.status())
                    return self.reply(200, result)
                detail = re.fullmatch(r"/api/(items|hauls)/([a-f0-9-]{36})", path)
                if detail:
                    return self.reply(200, store.detail(detail.group(1), detail.group(2), params))
                if path == "/api/state":
                    return self.reply(200, store.state())
                if path == "/api/pick":
                    return self.reply(200, store.pick(parse_qs(parsed.query).get("exclude", [""])[0]))
                if path == "/api/backup":
                    return self.reply(200, store.backup(), "application/zip",
                                      {"Content-Disposition": 'attachment; filename="shelf-life-backup-' + date.today().isoformat() + '.zip"'})
                match = re.fullmatch(r"/photos/([a-f0-9-]{36})", path)
                if match:
                    with store.connect() as db:
                        row = db.execute("""SELECT p.filename,p.mime FROM photos p
                            WHERE p.id=%s AND p.deleted_at IS NULL AND (
                              (p.owner_type='item' AND EXISTS(SELECT 1 FROM items WHERE id=p.owner_id AND deleted_at IS NULL)) OR
                              (p.owner_type='haul' AND EXISTS(SELECT 1 FROM hauls WHERE id=p.owner_id AND deleted_at IS NULL))
                            )""", (match.group(1),)).fetchone()
                    if row and (store.images / row["filename"]).is_file():
                        return self.reply(200, (store.images / row["filename"]).read_bytes(), row["mime"])
                    raise Problem("Photo not found.", 404)
                if path in ("/", "/index.html"):
                    return self.reply(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
                if path.startswith("/static/"):
                    asset = (ROOT / path.lstrip("/")).resolve()
                    base = (ROOT / "static").resolve()
                    types = {".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
                             ".svg": "image/svg+xml", ".ttf": "font/ttf", ".woff2": "font/woff2", ".txt": "text/plain; charset=utf-8"}
                    if base in asset.parents and asset.is_file() and asset.suffix in types:
                        return self.reply(200, asset.read_bytes(), types[asset.suffix])
                raise Problem("Page not found.", 404, "not_found")
            restoration = re.fullmatch(r"/api/(hauls|items|sessions|photos)/([a-f0-9-]{36})/restore", path)
            if method == "POST" and restoration:
                self.body()
                return self.reply(200, store.restore_entry(*restoration.groups()))
            match = re.fullmatch(r"/api/(hauls|items|sessions)(?:/([a-f0-9-]{36}))?", path)
            if not match:
                raise Problem("Endpoint not found.", 404)
            table, key = match.groups()
            if method == "POST" and key is None:
                create = {"hauls": store.create_haul, "items": store.create_item, "sessions": store.create_session}[table]
                return self.reply(201, create(self.body()))
            if method == "PATCH" and key:
                return self.reply(200, store.update(table, key, self.body()))
            if method == "DELETE" and key:
                return self.reply(200, store.delete(table, key))
            raise Problem("Method not allowed.", 405)
        except Problem as problem:
            self.reply(problem.status, problem.payload)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            import traceback
            traceback.print_exc()
            self.reply(500, {"error": "Shelf Life could not complete that action. Your saved data is still available.", "code": "server_error"})

    def do_GET(self):
        self.handle_request("GET")

    def do_POST(self):
        self.handle_request("POST")

    def do_PATCH(self):
        self.handle_request("PATCH")

    def do_DELETE(self):
        self.handle_request("DELETE")


def create_server(directory, port=4317, database_url=None, host="127.0.0.1"):
    recovery = RecoveryManager(directory, database_url or os.environ.get("DATABASE_URL"), Store)
    store = recovery.open_active()
    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    server.recovery = recovery
    server.store = store
    return server


def main():
    parser = argparse.ArgumentParser(description="Run Shelf Life locally.")
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "4317")))
    parser.add_argument("--host", choices=("127.0.0.1", "0.0.0.0"), default="127.0.0.1")
    parser.add_argument("--data-dir", type=Path, default=Path(os.environ.get("DATA_DIR", str(ROOT / "data"))))
    parser.add_argument("--open", action="store_true", help="Open the local app in your browser.")
    args = parser.parse_args()
    server = create_server(args.data_dir, args.port, host=args.host)
    url = "http://127.0.0.1:" + str(server.server_port)
    print("Shelf Life is ready at " + url, flush=True)
    print("Database: PostgreSQL; photos: " + str(server.store.images), flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShelf Life stopped. Your collection is saved.", flush=True)
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
