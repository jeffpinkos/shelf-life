"""Browsing, queue, recovery and backup operations for the collection store."""
import calendar
import hashlib
import io
import json
import math
import secrets
import subprocess
import uuid
import zipfile
from datetime import date
from pathlib import Path

from psycopg import sql
from psycopg.types.json import Jsonb

from domain import MEDIA, STATUSES, Problem, record, now, postgres_environment

ITEM_SELECT = """
    SELECT i.*, recent.occurred_on AS last_session, position.position AS last_position
    FROM items i
    LEFT JOIN LATERAL (
        SELECT occurred_on FROM sessions
        WHERE item_id=i.id AND deleted_at IS NULL
        ORDER BY occurred_on DESC, created_at DESC LIMIT 1
    ) recent ON true
    LEFT JOIN LATERAL (
        SELECT position FROM sessions
        WHERE item_id=i.id AND deleted_at IS NULL AND position<>''
        ORDER BY occurred_on DESC, created_at DESC LIMIT 1
    ) position ON true
"""

def pagination(params):
    try:
        page = max(1, int(params.get("page", 1)))
        limit = max(1, min(100, int(params.get("limit", 24))))
    except (TypeError, ValueError):
        raise Problem("Choose a valid page and page size.")
    return page, limit

def search_value(value):
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"

def page_result(rows, total, page, limit, **extra):
    return dict(total=total, page=page, pages=max(1, math.ceil(total / limit)), limit=limit, **extra)

class CollectionTools:





    def delete(self, table, key):
        with self.write() as db:
            self.require(db, table, key)
            db.execute(sql.SQL("UPDATE {} SET deleted_at=now() WHERE id=%s").format(sql.Identifier(table)), (key,))
        return {"deleted": key, "table": table}

    def restore_entry(self, table, key):
        with self.write() as db:
            row = self.require(db, table, key, include_deleted=True)
            if table == "sessions":
                if db.execute("SELECT deleted_at FROM items WHERE id=%s", (row["item_id"],)).fetchone()["deleted_at"]:
                    raise Problem("Restore the item first, then its individual sessions.", 409)
            if table == "photos":
                owner = "items" if row["owner_type"] == "item" else "hauls"
                self.require(db, owner, row["owner_id"])
            db.execute(sql.SQL("UPDATE {} SET deleted_at=NULL WHERE id=%s").format(sql.Identifier(table)), (key,))
        return {"id": key, "table": table}




    def backup(self):
        with self.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            snapshot = db.execute("SELECT pg_export_snapshot() AS snapshot").fetchone()["snapshot"]
            photos = db.execute("SELECT filename FROM photos ORDER BY filename").fetchall()
            counts = {table: db.execute(sql.SQL("SELECT count(*) AS total FROM {}").format(sql.Identifier(table))).fetchone()["total"]
                      for table in ("hauls","items","sessions","photos")}
            version = db.execute("SELECT max(version) AS version FROM schema_migrations").fetchone()["version"]
            try:
                dump = subprocess.run(["pg_dump","--clean","--if-exists","--no-owner","--no-privileges","--schema=public",
                                       "--format=plain","--snapshot="+snapshot],
                    env=postgres_environment(self.database_url),capture_output=True,check=True,timeout=90).stdout
            except (OSError,subprocess.SubprocessError):
                raise Problem("PostgreSQL could not create the backup. Your collection has not changed.",500,"backup_failed") from None
            output = io.BytesIO()
            files = {"collection.sql": hashlib.sha256(dump).hexdigest()}
            with zipfile.ZipFile(output,"w",compression=zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("collection.sql",dump)
                for photo in photos:
                    filename = photo["filename"]
                    path = self.images / filename
                    if Path(filename).name != filename or not path.is_file():
                        raise Problem("A saved photo is missing; the backup was not created.",500,"backup_failed")
                    content = path.read_bytes()
                    name = "photos/"+filename
                    files[name] = hashlib.sha256(content).hexdigest()
                    archive.writestr(name,content)
                archive.writestr("manifest.json",json.dumps(dict(format="shelf-life-postgresql",version=2,
                    schema_version=version,created_at=now(),counts=counts,files=files),indent=2))
                archive.writestr("RESTORE.txt",
                    "Shelf Life PostgreSQL backup\n\n"
                    "The Backups screen can preview this ZIP and restore a separate copy.\n"
                    "Your current collection is never overwritten by that flow.\n\n"
                    "For manual recovery, restore into a NEW empty PostgreSQL database.\n"
                    "Use PostgreSQL 18 or newer client tools and run:\n"
                    '  psql "$DATABASE_URL" --set ON_ERROR_STOP=1 --file collection.sql\n'
                    "Copy photos/ into the restored app's data/photos directory.\n")
            content = output.getvalue()
        with self.write() as db:
            db.execute("INSERT INTO backup_history(id,size_bytes,row_counts) VALUES (%s,%s,%s)",
                       (str(uuid.uuid4()),len(content),Jsonb(counts)))
        return content
