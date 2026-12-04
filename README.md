# Shelf Life

A personal desktop app for hauls, the things you own, and time spent with them.
The app and PostgreSQL 18 run locally in Docker Compose. Postico connects to the same database.

## Start

Start Docker Desktop, then double-click **Start.command**, or run:

    python3 manage.py start --open

Open http://127.0.0.1:4317. Containers run in the background, so closing the terminal is fine.
Docker Desktop and the Mac's existing Python 3 are the only host requirements.
The first start downloads images, builds the app, and generates a private .env file.

    python3 manage.py stop
    python3 manage.py status

Start.command opens the browser. Stop.command stops the app and database without deleting their data.
To change ports, edit APP_PORT or POSTGRES_PORT in .env and start again.

## Postico

Double-click **Postico.command** to open the saved **Shelf Life** connection.
It reads the generated password from .env and passes it directly to Postico.

| Field | Value |
| --- | --- |
| Host | 127.0.0.1 |
| Port | 5438 |
| Database | shelf_life |
| User | shelf_life |
| Password | Generated in .env; Postico.command supplies it |

Both published ports bind to 127.0.0.1. The database is available only on this computer.
Do not publish .env or include it in shared source archives.
If you change POSTGRES_PASSWORD after the database has been initialized, also change the role's password in PostgreSQL; the image's initialization variable does not rotate an existing password.

## Storage and migration

- PostgreSQL records live in the persistent Docker volume **shelf-life-postgres**.
- Uploaded photos remain in **data/photos/** beside the source.
- The original **data/shelf-life.sqlite3** is retained as a migration source.
- Pre-migration rollback files are in **data/migration-backup-*/** when migrated from the SQLite version.

On start, the importer checks for an old SQLite collection and imports it in one PostgreSQL transaction.
It preserves IDs, haul relationships, dates, notes, sessions, status, and photo contents.
An import marker prevents repeated imports; a changed SQLite source or nonempty destination causes a clear failure.
It never modifies or deletes the SQLite source. The app uses PostgreSQL after migration.
On an empty first installation there is nothing to import.

Do not run the old SQLite app alongside the PostgreSQL app after migration.
Use Docker Compose's stop/start commands to retain records. Do not delete the named volume or run docker compose down --volumes unless you intend to erase the PostgreSQL database.

## Backups and restore

**Download backup** exports a ZIP containing a native PostgreSQL 18 SQL dump, referenced photos, and RESTORE.txt.
The dump and photo list share one PostgreSQL snapshot, including when sessions are being added.
Restore into a new empty PostgreSQL database with PostgreSQL 18 or newer client tools:

    psql "$DATABASE_URL" --set ON_ERROR_STOP=1 --file collection.sql

Copy the exported photos into the restored app's data/photos directory.
The database volume and the photo folder together form the live collection; a database dump alone does not include image files.

## First version

- Enter books, comics, films, TV, music, video games, and tabletop games manually.
- Create dated hauls with multiple items, optional photos, and notes.
- Search titles, creators, condition, and notes; filter by media and status.
- Duplicate warnings allow deliberate additional copies after review.
- Home shows recent hauls, one random unfinished owned item, and recent activity.
- Record editable, backdated sessions with notes, amount/unit, stopping point, and minutes.
- The first session starts an item. Finishing is explicit; later sessions do not reopen it.
- Finished and abandoned items remain owned but leave the backlog.
- Removing a haul keeps its items and sessions; removing an item deletes its sessions.
- Overall reactions are written notes, with no numeric ratings.

Social features, automatic recognition, metadata lookup, prices, spreadsheet imports, and wishlists remain outside this version.

## Source and tests

- app.py: HTTP API, PostgreSQL transactions, photos, snapshot backups.
- schema.sql: native UUID/date/timestamp columns, relationships, indexes, schema version.
- migrate_sqlite.py: atomic one-time legacy import.
- compose.yaml and Dockerfile: database, app, and separate ephemeral test database.
- manage.py: start, stop, status, test, and Postico connection launcher.
- static/: browser JavaScript modules and styles.

Run the domain, API, backup-restore, concurrency, and migration checks:

    python3 manage.py test

Tests use a separate PostgreSQL service with temporary storage and a fresh database per test.
They do not connect to the live collection.

For host-side Python development, use Python 3.10+, install requirements.txt in a virtual environment,
install PostgreSQL 18 client tools, and set DATABASE_URL before running app.py.
The Docker image provides these dependencies automatically.
