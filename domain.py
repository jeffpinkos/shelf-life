"""Shared validation and serialization for Shelf Life."""
import base64
import binascii
import os
import re
import unicodedata
import uuid
from datetime import date, datetime, timezone
from pathlib import Path
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parent
MEDIA = {"book", "comic", "film", "tv", "music", "video_game", "tabletop_game"}
STATUSES = {"not_started", "in_progress", "completed", "abandoned"}
UNITS = {"pages", "episodes", "tracks", "chapters", "levels", "sessions", "percent", "other"}
MAX_PHOTO = 6 * 1024 * 1024
MAX_BODY = 36 * 1024 * 1024


class Problem(Exception):
    def __init__(self, message, status=400, code="invalid_request", **details):
        self.status = status
        self.payload = dict(error=message, code=code, **details)
        super().__init__(message)


def now():
    return datetime.now(timezone.utc).isoformat()


def text(data, key, default="", maximum=20000, required=False):
    value = data.get(key, default)
    if not isinstance(value, str):
        raise Problem(key.replace("_", " ").capitalize() + " must be text.")
    value = value.strip()
    if required and not value:
        raise Problem(key.replace("_", " ").capitalize() + " is required.")
    if len(value) > maximum:
        raise Problem(key.replace("_", " ").capitalize() + " is too long.")
    return value


def day(value, optional=False):
    if optional and value == "":
        return ""
    try:
        if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
            raise ValueError()
        date.fromisoformat(value)
        return value
    except ValueError:
        raise Problem("Choose a valid date.")


def number(data, key):
    value = data.get(key)
    if value in (None, ""):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Problem(key.capitalize() + " must be a number.")
    if not 0 <= value <= 1000000:
        raise Problem(key.capitalize() + " must be between 0 and 1,000,000.")
    return value


def normalized(value):
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(c for c in value if c.isalnum())


def read_item(data, current=None, acquired_on=None):
    if not isinstance(data, dict):
        raise Problem("Each item must be an object.")
    merged = dict(current or {})
    merged.update(data)
    item = {
        "title": text(merged, "title", maximum=300, required=True),
        "creator": text(merged, "creator", maximum=300),
        "media_type": text(merged, "media_type", default="book", maximum=30),
        "status": text(merged, "status", default="not_started", maximum=30),
        "condition": text(merged, "condition", maximum=150),
        "notes": text(merged, "notes"),
        "acquired_on": day(merged.get("acquired_on", acquired_on or ""), optional=True),
        "next_up": merged.get("next_up", False),
    }
    if item["media_type"] not in MEDIA or item["status"] not in STATUSES:
        raise Problem("Choose a valid media type and status.")
    if not isinstance(item["next_up"], bool):
        raise Problem("Next up must be true or false.")
    if item["status"] in {"completed", "abandoned"}:
        item["next_up"] = False
    return item


def read_photos(data):
    photos = data.get("photos", [])
    if not isinstance(photos, list) or len(photos) > 6:
        raise Problem("Add at most six photos at a time.")
    result = []
    signatures = {
        "image/png": (".png", lambda b: len(b) >= 24 and b.startswith(b"\x89PNG\r\n\x1a\n")),
        "image/jpeg": (".jpg", lambda b: len(b) >= 4 and b.startswith(b"\xff\xd8\xff")),
        "image/gif": (".gif", lambda b: len(b) >= 13 and b[:6] in (b"GIF87a", b"GIF89a")),
        "image/webp": (".webp", lambda b: len(b) >= 12 and b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
    }
    for image in photos:
        if not isinstance(image, str):
            raise Problem("A photo could not be read.")
        match = re.fullmatch(r"data:(image/(?:png|jpeg|gif|webp));base64,([A-Za-z0-9+/=\s]+)", image)
        if not match:
            raise Problem("Photos must be PNG, JPEG, GIF, or WebP images.")
        mime, encoded = match.groups()
        try:
            raw = base64.b64decode(re.sub(r"\s", "", encoded), validate=True)
        except (ValueError, binascii.Error):
            raise Problem("A photo contains invalid image data.")
        extension, check = signatures[mime]
        if len(raw) > MAX_PHOTO or not check(raw):
            raise Problem("Each photo must be a valid image no larger than 6 MB.")
        result.append((raw, mime, extension))
    return result


def record(row):
    """Keep the existing JSON API while using native PostgreSQL types."""
    return {
        key: ("" if key == "acquired_on" and value is None else
              value.isoformat() if isinstance(value, (date, datetime)) else
              str(value) if isinstance(value, uuid.UUID) else value)
        for key, value in row.items()
    }


def postgres_environment(database_url):
    """Pass credentials to PostgreSQL tools through environment, never argv."""
    environment = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
    names = {
        "dbname": "PGDATABASE", "host": "PGHOST", "hostaddr": "PGHOSTADDR",
        "port": "PGPORT", "user": "PGUSER", "password": "PGPASSWORD",
        "passfile": "PGPASSFILE", "service": "PGSERVICE", "options": "PGOPTIONS",
        "sslmode": "PGSSLMODE", "sslcert": "PGSSLCERT", "sslkey": "PGSSLKEY",
        "sslrootcert": "PGSSLROOTCERT", "sslcrl": "PGSSLCRL",
        "target_session_attrs": "PGTARGETSESSIONATTRS",
    }
    for key, value in conninfo_to_dict(database_url).items():
        if key in names:
            environment[names[key]] = value
    environment["PGCONNECT_TIMEOUT"] = "10"
    environment["PGAPPNAME"] = "Shelf Life backup"
    return environment


