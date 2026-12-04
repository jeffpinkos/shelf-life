"""Apply numbered, transactional PostgreSQL schema migrations."""
import re

def apply_schema(db, root):
    migrations = []
    for path in sorted((root / "migrations").glob("*.sql")):
        match = re.fullmatch(r"(\d+)_.*\.sql", path.name)
        if not match:
            raise RuntimeError("Invalid database migration filename: " + path.name)
        migrations.append((int(match.group(1)), path))
    supported = {1, *(version for version, _ in migrations)}
    exists = db.execute("SELECT to_regclass('public.schema_migrations') AS relation").fetchone()["relation"]
    applied = {row["version"] for row in db.execute("SELECT version FROM schema_migrations")} if exists else set()
    if applied - supported:
        raise RuntimeError("This database needs a newer version of Shelf Life.")
    if not exists:
        db.execute((root / "schema.sql").read_text())
        applied.add(1)
    for version, path in migrations:
        if version not in applied:
            db.execute(path.read_text())
            db.execute("INSERT INTO schema_migrations(version) VALUES (%s)", (version,))
