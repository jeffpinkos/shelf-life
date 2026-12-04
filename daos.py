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

class CollectionDAO:
    def __init__(self, service):
        self.connect = service.connect
        self.require = service.require

    def visible_photos(self, db, item_ids=None, haul_ids=None):
        query = """SELECT p.id,p.owner_type,p.owner_id FROM photos p WHERE p.deleted_at IS NULL AND (
            (p.owner_type='item' AND EXISTS(SELECT 1 FROM items i WHERE i.id=p.owner_id AND i.deleted_at IS NULL)) OR
            (p.owner_type='haul' AND EXISTS(SELECT 1 FROM hauls h WHERE h.id=p.owner_id AND h.deleted_at IS NULL))
        )"""
        values = []
        if item_ids is not None or haul_ids is not None:
            query += " AND ((p.owner_type='item' AND p.owner_id=ANY(%s::uuid[])) OR (p.owner_type='haul' AND p.owner_id=ANY(%s::uuid[])))"
            values = [list(item_ids or []), list(haul_ids or [])]
        query += " ORDER BY p.created_at,p.id"
        return [record(row) for row in db.execute(query, values)]


    def collection(self, params):
        page, limit = pagination(params)
        where, values = ["i.deleted_at IS NULL"], []
        if params.get("backlog") in ("1", "true", True):
            where.append("i.status IN ('not_started','in_progress')")
        if params.get("next_up") in ("1", "true", True):
            where.append("i.next_up")
        for key, choices in (("media_type", MEDIA), ("status", STATUSES)):
            value = params.get(key, "")
            if value:
                if value not in choices:
                    raise Problem("Choose a valid " + key.replace("_", " ") + ".")
                where.append("i." + key + "=%s")
                values.append(value)
        if params.get("haul_id"):
            try:
                uuid.UUID(params["haul_id"])
            except ValueError:
                raise Problem("Choose a valid haul.")
            where.append("i.haul_id=%s")
            values.append(params["haul_id"])
        query = str(params.get("q", "")).strip()[:300]
        if query:
            where.append("(i.title ILIKE %s OR i.creator ILIKE %s OR i.notes ILIKE %s OR i.condition ILIKE %s)")
            values.extend([search_value(query)] * 4)
        sorts = {
            "title": "lower(i.title),i.id",
            "creator": "lower(i.creator),lower(i.title),i.id",
            "newest": "i.created_at DESC,i.id",
            "acquired": "i.acquired_on DESC NULLS LAST,i.created_at DESC,i.id",
            "oldest": "i.acquired_on ASC NULLS LAST,i.created_at ASC,i.id",
            "active": "recent.occurred_on DESC NULLS LAST,i.updated_at DESC,i.id",
            "priority": "(i.status='in_progress') DESC,i.next_up DESC,recent.occurred_on DESC NULLS LAST,lower(i.title),i.id",
        }
        sort = params.get("sort", "priority" if params.get("backlog") else "title")
        if sort not in sorts:
            raise Problem("Choose a valid collection order.")
        clause = " AND ".join(where)
        with self.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            total = db.execute("SELECT count(*) AS total FROM items i WHERE " + clause, values).fetchone()["total"]
            page = min(page, max(1, math.ceil(total / limit)))
            rows = [record(row) for row in db.execute(
                ITEM_SELECT + " WHERE " + clause + " ORDER BY " + sorts[sort] + " LIMIT %s OFFSET %s",
                values + [limit, (page-1)*limit])]
            return page_result(rows, total, page, limit, items=rows,
                               photos=self.visible_photos(db, [row["id"] for row in rows], []))


    def activity(self, params):
        page, limit = pagination(params)
        where, values = ["s.deleted_at IS NULL", "i.deleted_at IS NULL"], []
        query = str(params.get("q", "")).strip()[:300]
        if query:
            where.append("(s.notes ILIKE %s OR s.position ILIKE %s OR i.title ILIKE %s OR i.creator ILIKE %s)")
            values.extend([search_value(query)]*4)
        media = params.get("media_type", "")
        if media:
            if media not in MEDIA:
                raise Problem("Choose a valid media type.")
            where.append("i.media_type=%s")
            values.append(media)
        month = params.get("month", "")
        if month:
            try:
                year, number = map(int, month.split("-"))
                first = date(year, number, 1)
                last = date(year + (number == 12), number % 12 + 1, 1)
            except (ValueError, TypeError):
                raise Problem("Choose a valid month.")
            where.extend(["s.occurred_on>=%s", "s.occurred_on<%s"])
            values.extend([first, last])
        item_id = params.get("item_id", "")
        if item_id:
            try:
                uuid.UUID(item_id)
            except ValueError:
                raise Problem("Choose a valid item.")
            where.append("s.item_id=%s")
            values.append(item_id)
        clause = " AND ".join(where)
        with self.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            total = db.execute("SELECT count(*) AS total FROM sessions s JOIN items i ON i.id=s.item_id WHERE " + clause, values).fetchone()["total"]
            page = min(page, max(1, math.ceil(total/limit)))
            rows = [record(row) for row in db.execute(
                "SELECT s.* FROM sessions s JOIN items i ON i.id=s.item_id WHERE " + clause +
                " ORDER BY s.occurred_on DESC,s.created_at DESC,s.id LIMIT %s OFFSET %s",
                values + [limit, (page-1)*limit])]
            ids = list({row["item_id"] for row in rows})
            items = [record(row) for row in db.execute("SELECT * FROM items WHERE id=ANY(%s::uuid[])", (ids,))]
            return page_result(rows, total, page, limit, sessions=rows, items=items)


    def home(self, pick_id=""):
        with self.connect() as db:
            db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
            hauls = [record(row) for row in db.execute("""SELECT h.*,
                (SELECT count(*) FROM items i WHERE i.haul_id=h.id AND i.deleted_at IS NULL) AS item_count
                FROM hauls h WHERE h.deleted_at IS NULL ORDER BY h.acquired_on DESC,h.created_at DESC LIMIT 5""")]
            progress = [str(row["id"]) for row in db.execute("""SELECT i.id FROM items i
                LEFT JOIN LATERAL (SELECT max(occurred_on) AS last_date FROM sessions WHERE item_id=i.id AND deleted_at IS NULL) s ON true
                WHERE i.deleted_at IS NULL AND i.status='in_progress'
                ORDER BY s.last_date DESC NULLS LAST,i.updated_at DESC LIMIT 4""")]
            queue = [str(row["id"]) for row in db.execute("""SELECT id FROM items
                WHERE deleted_at IS NULL AND next_up AND status IN ('not_started','in_progress')
                ORDER BY updated_at DESC,id LIMIT 8""")]
            sessions = [record(row) for row in db.execute("""SELECT s.* FROM sessions s JOIN items i ON i.id=s.item_id
                WHERE s.deleted_at IS NULL AND i.deleted_at IS NULL
                ORDER BY s.occurred_on DESC,s.created_at DESC LIMIT 5""")]
            haul_ids = [row["id"] for row in hauls]
            previews = [str(row["id"]) for row in db.execute("""SELECT id FROM (
                SELECT id,row_number() OVER(PARTITION BY haul_id ORDER BY created_at,id) AS position
                FROM items WHERE deleted_at IS NULL AND haul_id=ANY(%s::uuid[])
                ) limited WHERE position<=4""", (haul_ids,))]
            pick = None
            if pick_id:
                try:
                    uuid.UUID(pick_id)
                    row = db.execute("SELECT id FROM items WHERE id=%s AND deleted_at IS NULL AND status IN ('not_started','in_progress')", (pick_id,)).fetchone()
                    pick = str(row["id"]) if row else None
                except ValueError:
                    pass
            if not pick:
                row = db.execute("SELECT id FROM items WHERE deleted_at IS NULL AND status IN ('not_started','in_progress') ORDER BY random() LIMIT 1").fetchone()
                pick = str(row["id"]) if row else None
            ids = list(set(progress + queue + previews + [row["item_id"] for row in sessions] + ([pick] if pick else [])))
            items = [record(row) for row in db.execute(ITEM_SELECT + " WHERE i.id=ANY(%s::uuid[])", (ids,))]
            counts = db.execute("""SELECT count(*) AS items,
                count(*) FILTER(WHERE status IN ('not_started','in_progress')) AS backlog,
                count(*) FILTER(WHERE status='in_progress') AS in_progress,
                count(*) FILTER(WHERE next_up AND status IN ('not_started','in_progress')) AS next_up
                FROM items WHERE deleted_at IS NULL""").fetchone()
            return dict(hauls=hauls, items=items, sessions=sessions, photos=self.visible_photos(db, ids, haul_ids),
                        in_progress_ids=progress, next_up_ids=queue, pick_id=pick, counts=dict(counts))


    def detail(self, table, key, params=None):
        params = params or {}
        with self.connect() as db:
            entry = self.require(db, table, key)
            if table == "hauls":
                items = [record(row) for row in db.execute(ITEM_SELECT + " WHERE i.haul_id=%s AND i.deleted_at IS NULL ORDER BY lower(i.title),i.id", (key,))]
                entry["item_count"] = len(items)
                return dict(haul=entry, hauls=[entry], items=items, sessions=[],
                            photos=self.visible_photos(db, [row["id"] for row in items], [key]))
            item = record(db.execute(ITEM_SELECT + " WHERE i.id=%s", (key,)).fetchone())
            haul = db.execute("SELECT * FROM hauls WHERE id=%s AND deleted_at IS NULL", (entry["haul_id"],)).fetchone() if entry["haul_id"] else None
            summary = dict(db.execute("""SELECT count(*) AS sessions,coalesce(sum(minutes),0) AS minutes
                                        FROM sessions WHERE item_id=%s AND deleted_at IS NULL""", (key,)).fetchone())
            photos = self.visible_photos(db, [key], [])
        history = self.activity(dict(params, item_id=key, limit=25))
        return dict(item=item, items=[item], hauls=[record(haul)] if haul else [], sessions=history["sessions"],
                    photos=photos, history={name:history[name] for name in ("page","pages","total","limit")}, summary=summary)


    def trash(self, params):
        page, limit = pagination(params)
        union = """SELECT 'items' AS kind,id,title AS title,deleted_at,
                       (SELECT count(*) FROM sessions WHERE item_id=items.id AND deleted_at IS NULL) AS child_count
                    FROM items WHERE deleted_at IS NOT NULL
                    UNION ALL SELECT 'hauls',id,name,deleted_at,0 FROM hauls WHERE deleted_at IS NOT NULL
                    UNION ALL SELECT 'sessions',s.id,i.title,s.deleted_at,0 FROM sessions s
                       JOIN items i ON i.id=s.item_id WHERE s.deleted_at IS NOT NULL
                    UNION ALL SELECT 'photos',p.id,coalesce(i.title,h.name,'Saved photo'),p.deleted_at,0 FROM photos p
                       LEFT JOIN items i ON p.owner_type='item' AND i.id=p.owner_id
                       LEFT JOIN hauls h ON p.owner_type='haul' AND h.id=p.owner_id
                       WHERE p.deleted_at IS NOT NULL"""
        with self.connect() as db:
            total = db.execute("SELECT count(*) AS total FROM (" + union + ") entries").fetchone()["total"]
            page = min(page, max(1,math.ceil(total/limit)))
            rows = [record(row) for row in db.execute("SELECT * FROM (" + union + ") entries ORDER BY deleted_at DESC,id LIMIT %s OFFSET %s",
                                                     (limit,(page-1)*limit))]
        return page_result(rows,total,page,limit,entries=rows)


    def pick(self, exclude=""):
        try:
            ignored = str(uuid.UUID(exclude)) if exclude else None
        except ValueError:
            ignored = None
        with self.connect() as db:
            row = db.execute("""SELECT id FROM items WHERE deleted_at IS NULL AND status IN ('not_started','in_progress')
                ORDER BY CASE WHEN id=%s::uuid THEN 1 ELSE 0 END,random() LIMIT 1""", (ignored,)).fetchone()
        return {"id": str(row["id"]) if row else None}


    def backup_status(self):
        with self.connect() as db:
            history = [record(row) for row in db.execute("SELECT * FROM backup_history ORDER BY created_at DESC LIMIT 5")]
            counts = {table: db.execute(sql.SQL("SELECT count(*) AS total FROM {}").format(sql.Identifier(table))).fetchone()["total"]
                      for table in ("items","hauls","sessions","photos")}
        return {"history": history, "counts": counts}


