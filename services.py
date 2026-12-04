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

from daos import CollectionDAO
from session_dao import SessionDAO

class CollectionService(CollectionTools):
    # A transaction-scoped database lock also protects duplicate checks across processes.
    WRITE_LOCK = 73583117

    def __init__(self, directory, database_url=None, session_dao=None):
        self.database_url = database_url or os.environ.get("DATABASE_URL")
        if not self.database_url:
            raise RuntimeError("DATABASE_URL is required. Start Shelf Life with Start.command or python3 manage.py start.")
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.images = self.directory / "photos"
        self.images.mkdir(exist_ok=True)
        self.lock = threading.RLock()
        self.dao = CollectionDAO(self)
        self.session_dao = session_dao if session_dao is not None else SessionDAO()
        with self.write() as db:
            apply_schema(db, ROOT)

    def connect(self):
        return psycopg.connect(self.database_url, row_factory=dict_row,
                               connect_timeout=10, options="-c timezone=UTC")

    @contextmanager
    def write(self):
        with self.lock, self.connect() as db:
            db.execute("SET LOCAL lock_timeout = '15s'")
            db.execute("SELECT pg_advisory_xact_lock(%s)", (self.WRITE_LOCK,))
            yield db

    @staticmethod
    def require(db, table, key, include_deleted=False):
        if table not in {"hauls", "items", "sessions", "photos"}:
            raise Problem("Unknown collection table.")
        try:
            uuid.UUID(str(key))
        except (ValueError, TypeError, AttributeError):
            raise Problem("Choose a valid collection entry.")
        query = sql.SQL("SELECT * FROM {} WHERE id=%s").format(sql.Identifier(table))
        if not include_deleted:
            query += sql.SQL(" AND deleted_at IS NULL")
        row = db.execute(query, (key,)).fetchone()
        if row is None:
            raise Problem("That entry no longer exists.", 404, "not_found")
        if table == "sessions" and not include_deleted:
            Store.require(db, "items", row["item_id"])
        return record(row)

    def state(self):
        with self.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            return {
                "hauls": [record(r) for r in db.execute("SELECT * FROM hauls WHERE deleted_at IS NULL ORDER BY acquired_on DESC, created_at DESC")],
                "items": [record(r) for r in db.execute("SELECT * FROM items WHERE deleted_at IS NULL ORDER BY lower(title), title, id")],
                "sessions": [record(r) for r in db.execute("SELECT s.* FROM sessions s JOIN items i ON i.id=s.item_id WHERE s.deleted_at IS NULL AND i.deleted_at IS NULL ORDER BY s.occurred_on DESC, s.created_at DESC")],
                "photos": self.visible_photos(db),
            }

    def duplicates(self, db, proposed, ignore=None):
        existing = [record(r) for r in db.execute("SELECT id, title, creator, media_type FROM items WHERE deleted_at IS NULL")]
        duplicates = []
        for item in proposed:
            matches = []
            for candidate in existing:
                if ignore and candidate.get("id") == ignore:
                    continue
                same_title = normalized(item["title"]) == normalized(candidate["title"])
                same_creator = not item["creator"] or not candidate["creator"] or normalized(item["creator"]) == normalized(candidate["creator"])
                if same_title and same_creator and item["media_type"] == candidate["media_type"]:
                    matches.append(candidate)
            if matches:
                duplicates.append(dict(title=item["title"], matches=matches))
            existing.append(item)
        return duplicates

    def check_duplicates(self, db, proposed, data, ignore=None):
        duplicates = self.duplicates(db, proposed, ignore)
        if duplicates and data.get("allow_duplicates") is not True:
            raise Problem("These titles may already be in your collection. Review the matches before saving another copy.",
                          409, "duplicate_items", duplicates=duplicates)

    def save_photos(self, db, owner_type, owner_id, photos, written):
        for raw, mime, extension in photos:
            key = str(uuid.uuid4())
            filename = key + extension
            path = self.images / filename
            path.write_bytes(raw)
            written.append(path)
            db.execute("INSERT INTO photos(id,owner_type,owner_id,filename,mime) VALUES (%s,%s,%s,%s,%s)", (key, owner_type, owner_id, filename, mime))

    def remove_photos(self, db, owner_type, owner_id, data):
        keys = data.get("remove_photos", [])
        if not isinstance(keys, list) or not all(isinstance(k, str) for k in keys):
            raise Problem("Photo selection is invalid.")
        # Immutable image files stay until the entry is committed; unreferenced files are harmless.
        for key in keys:
            db.execute("UPDATE photos SET deleted_at=now() WHERE id=%s AND owner_type=%s AND owner_id=%s AND deleted_at IS NULL", (key, owner_type, owner_id))

    def create_haul(self, data):
        name = text(data, "name", required=True, maximum=300)
        acquired_on = day(data.get("acquired_on"))
        notes = text(data, "notes")
        source = data.get("items", [])
        if not isinstance(source, list) or not 1 <= len(source) <= 100:
            raise Problem("A haul needs between one and 100 items.")
        items = [read_item(item, acquired_on=acquired_on) for item in source]
        image_sets = [read_photos(data)] + [read_photos(item) for item in source]
        written = []
        key, timestamp = str(uuid.uuid4()), now()
        try:
            with self.write() as db:
                self.check_duplicates(db, items, data)
                db.execute("INSERT INTO hauls(id,name,acquired_on,notes,created_at,updated_at) VALUES (%s,%s,%s,%s,%s,%s)", (key, name, acquired_on, notes, timestamp, timestamp))
                self.save_photos(db, "haul", key, image_sets[0], written)
                for item, images in zip(items, image_sets[1:]):
                    item_id = str(uuid.uuid4())
                    db.execute("""INSERT INTO items
                        (id,haul_id,title,creator,media_type,status,condition,notes,acquired_on,created_at,updated_at,next_up)
                        VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (item_id, key, item["title"], item["creator"], item["media_type"], item["status"],
                         item["condition"], item["notes"], item["acquired_on"] or None, timestamp, timestamp, item["next_up"]))
                    self.save_photos(db, "item", item_id, images, written)
            return {"id": key}
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            raise

    def create_item(self, data):
        item = read_item(data)
        photos = read_photos(data)
        haul_id = data.get("haul_id") or None
        if haul_id is not None and not isinstance(haul_id, str):
            raise Problem("Haul selection is invalid.")
        written = []
        key, timestamp = str(uuid.uuid4()), now()
        try:
            with self.write() as db:
                if haul_id:
                    haul = self.require(db, "hauls", haul_id)
                    if not item["acquired_on"]:
                        item["acquired_on"] = haul["acquired_on"]
                self.check_duplicates(db, [item], data)
                db.execute("""INSERT INTO items
                    (id,haul_id,title,creator,media_type,status,condition,notes,acquired_on,created_at,updated_at,next_up)
                    VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (key, haul_id, item["title"], item["creator"], item["media_type"], item["status"],
                     item["condition"], item["notes"], item["acquired_on"] or None, timestamp, timestamp, item["next_up"]))
                self.save_photos(db, "item", key, photos, written)
            return {"id": key}
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            raise

    def update(self, table, key, data):
        photos = read_photos(data) if table in ("hauls", "items") else []
        written = []
        try:
            with self.write() as db:
                current = self.require(db, table, key)
                if table == "items":
                    fields = read_item(data, current=current)
                    if any(fields[f] != current[f] for f in ("title", "creator", "media_type")):
                        self.check_duplicates(db, [fields], data, ignore=key)
                    self.remove_photos(db, "item", key, data)
                    self.save_photos(db, "item", key, photos, written)
                elif table == "hauls":
                    merged = dict(current, **data)
                    fields = {
                        "name": text(merged, "name", required=True, maximum=300),
                        "acquired_on": day(merged["acquired_on"]),
                        "notes": text(merged, "notes"),
                    }
                    self.remove_photos(db, "haul", key, data)
                    self.save_photos(db, "haul", key, photos, written)
                else:
                    fields = self.session_fields(dict(current, **data))
                    fields.pop("item_id")
                fields["updated_at"] = now()
                assignments = sql.SQL(",").join(
                    sql.SQL("{}=%s").format(sql.Identifier(field)) for field in fields)
                values = [None if field == "acquired_on" and value == "" else value
                          for field, value in fields.items()]
                db.execute(sql.SQL("UPDATE {} SET {} WHERE id=%s").format(
                    sql.Identifier(table), assignments), values + [key])
            return {"id": key}
        except Exception:
            for path in written:
                path.unlink(missing_ok=True)
            raise

    def session_fields(self, data):
        unit = text(data, "unit", default="pages", maximum=30)
        if unit not in UNITS:
            raise Problem("Choose a valid progress unit.")
        return {
            "item_id": text(data, "item_id", maximum=50, required=True),
            "occurred_on": day(data.get("occurred_on")),
            "minutes": number(data, "minutes"),
            "amount": number(data, "amount"),
            "unit": unit,
            "position": text(data, "position", maximum=300),
            "notes": text(data, "notes"),
        }

    def create_session(self, data):
        fields = self.session_fields(data)
        status = data.get("status")
        if status == "" or status is None:
            status = None
        if status is not None and (not isinstance(status, str) or status not in STATUSES):
            raise Problem("Choose a valid item status.")
        try:
            uuid.UUID(fields["item_id"])
        except (ValueError, TypeError, AttributeError):
            raise Problem("Choose a valid collection entry.")
        key, timestamp = str(uuid.uuid4()), now()
        with self.write() as db:
            item = self.session_dao.find_active_item(db, fields["item_id"])
            if item is None:
                raise Problem("That entry no longer exists.", 404, "not_found")
            self.session_dao.insert(db, key, fields, timestamp)
            next_status = status or ("in_progress" if item["status"] == "not_started" else None)
            if next_status is not None:
                self.session_dao.update_item_status(db, fields["item_id"], next_status, timestamp)
        return {"id": key}


    def visible_photos(self, db, item_ids=None, haul_ids=None):
        return self.dao.visible_photos(db, item_ids, haul_ids)


    def collection(self, params):
        return self.dao.collection(params)


    def activity(self, params):
        return self.dao.activity(params)


    def home(self, pick_id=''):
        return self.dao.home(pick_id)


    def detail(self, table, key, params=None):
        return self.dao.detail(table, key, params)


    def trash(self, params):
        return self.dao.trash(params)


    def pick(self, exclude=''):
        return self.dao.pick(exclude)


    def backup_status(self):
        return self.dao.backup_status()


Store = CollectionService
