-- Shelf Life PostgreSQL schema, version 1.
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS hauls (
    id UUID PRIMARY KEY, name TEXT NOT NULL, acquired_on DATE NOT NULL,
    notes TEXT NOT NULL DEFAULT '', created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS items (
    id UUID PRIMARY KEY, haul_id UUID REFERENCES hauls(id) ON DELETE SET NULL,
    title TEXT NOT NULL, creator TEXT NOT NULL DEFAULT '',
    media_type TEXT NOT NULL CHECK(media_type IN ('book','comic','film','tv','music','video_game','tabletop_game')),
    status TEXT NOT NULL DEFAULT 'not_started' CHECK(status IN ('not_started','in_progress','completed','abandoned')),
    condition TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    acquired_on DATE, created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    id UUID PRIMARY KEY, item_id UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    occurred_on DATE NOT NULL,
    minutes DOUBLE PRECISION CHECK(minutes >= 0 AND minutes <= 1000000),
    amount DOUBLE PRECISION CHECK(amount >= 0 AND amount <= 1000000),
    unit TEXT NOT NULL DEFAULT 'pages' CHECK(unit IN ('pages','episodes','tracks','chapters','levels','sessions','percent','other')),
    position TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL, updated_at TIMESTAMPTZ NOT NULL
);
CREATE TABLE IF NOT EXISTS photos (
    id UUID PRIMARY KEY, owner_type TEXT NOT NULL CHECK(owner_type IN ('haul','item')),
    owner_id UUID NOT NULL, filename TEXT NOT NULL UNIQUE, mime TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS data_migrations (
    source_name TEXT PRIMARY KEY, source_digest TEXT NOT NULL,
    imported_at TIMESTAMPTZ NOT NULL DEFAULT now(), row_counts JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS sessions_by_item ON sessions(item_id, occurred_on DESC, created_at DESC);
CREATE INDEX IF NOT EXISTS items_by_haul ON items(haul_id);
CREATE INDEX IF NOT EXISTS photos_by_owner ON photos(owner_type, owner_id);
INSERT INTO schema_migrations(version) VALUES (1) ON CONFLICT DO NOTHING;
