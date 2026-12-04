#!/usr/bin/env python3
"""Import a SQLite collection once, atomically, without changing the source."""
import argparse
from contextlib import closing
import hashlib
import json
import os
import sqlite3
import uuid
from pathlib import Path

from psycopg import sql
from psycopg.types.json import Jsonb
from app import Store, ROOT

TABLES = ("hauls", "items", "sessions", "photos")


def import_collection(source, store):
    source = Path(source).resolve()
    if not source.is_file():
        raise ValueError("The SQLite source database does not exist.")
    with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as legacy:
        legacy.row_factory = sqlite3.Row
        legacy.execute("BEGIN")
        if legacy.execute("PRAGMA user_version").fetchone()[0] != 1:
            raise ValueError("Only Shelf Life SQLite schema version 1 can be imported.")
        if legacy.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("The SQLite database did not pass its integrity check.")
        if legacy.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("The SQLite database has broken references.")
        records = {table: [dict(row) for row in legacy.execute("SELECT * FROM " + table + " ORDER BY id")]
                   for table in TABLES}

    images = []
    image_hashes = {}
    for photo in records["photos"]:
        filename = photo["filename"]
        if Path(filename).name != filename or filename in ("", ".", ".."):
            raise ValueError("A source photo has an invalid filename.")
        original = source.parent / "photos" / filename
        if not original.is_file():
            raise ValueError("A source photo is missing; nothing was imported.")
        content = original.read_bytes()
        image_hashes[filename] = hashlib.sha256(content).hexdigest()
        images.append((filename, content))
    digest = hashlib.sha256(json.dumps(
        {"records": records, "photos": image_hashes},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
    counts = {table: len(rows) for table, rows in records.items()}
    written = []
    temporary = []
    try:
        with store.write() as db:
            previous = db.execute("SELECT source_digest FROM data_migrations WHERE source_name=%s",
                                  ("sqlite-v1",)).fetchone()
            if previous:
                if previous["source_digest"] != digest:
                    raise ValueError("The SQLite source changed after it was imported. Stop the old app and review both collections.")
                return {"status": "already_imported", "counts": counts}
            if any(db.execute(sql.SQL("SELECT EXISTS(SELECT 1 FROM {}) AS populated").format(
                    sql.Identifier(table))).fetchone()["populated"] for table in TABLES):
                raise ValueError("The PostgreSQL collection is not empty. Nothing was imported.")
            for filename, content in images:
                target = store.images / filename
                if target.exists():
                    if not target.is_file() or target.read_bytes() != content:
                        raise ValueError("A destination photo differs from the source. Nothing was imported.")
                    continue
                staging = store.images / (".migration-" + uuid.uuid4().hex)
                temporary.append(staging)
                staging.write_bytes(content)
                staging.replace(target)
                written.append(target)
            for table in TABLES:
                for row in records[table]:
                    values = [None if key == "acquired_on" and value == "" else value
                              for key, value in row.items()]
                    query = sql.SQL("INSERT INTO {} ({}) VALUES ({})").format(
                        sql.Identifier(table),
                        sql.SQL(",").join(map(sql.Identifier, row.keys())),
                        sql.SQL(",").join(sql.Placeholder() for _ in row))
                    db.execute(query, values)
            for table, expected in counts.items():
                actual = db.execute(sql.SQL("SELECT count(*) AS total FROM {}").format(
                    sql.Identifier(table))).fetchone()["total"]
                if actual != expected:
                    raise ValueError("Import counts did not match; the import was rolled back.")
            db.execute("INSERT INTO data_migrations(source_name, source_digest, row_counts) VALUES (%s,%s,%s)",
                       ("sqlite-v1", digest, Jsonb(counts)))
        return {"status": "imported", "counts": counts}
    except Exception:
        for path in written:
            path.unlink(missing_ok=True)
        raise
    finally:
        for path in temporary:
            path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    args = parser.parse_args()
    directory = Path(os.environ.get("DATA_DIR", str(ROOT / "data")))
    source = args.source or directory / "shelf-life.sqlite3"
    store = Store(directory)
    if not source.is_file():
        print("No legacy SQLite database found. PostgreSQL is ready.", flush=True)
        return
    result = import_collection(source, store)
    print("SQLite migration: " + result["status"] + "; " + json.dumps(result["counts"]), flush=True)


if __name__ == "__main__":
    main()
