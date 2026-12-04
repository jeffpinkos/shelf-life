ALTER TABLE hauls ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE items ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE sessions ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE photos ADD COLUMN IF NOT EXISTS deleted_at TIMESTAMPTZ;
ALTER TABLE photos ADD COLUMN IF NOT EXISTS created_at TIMESTAMPTZ NOT NULL DEFAULT now();
ALTER TABLE items ADD COLUMN IF NOT EXISTS next_up BOOLEAN NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS backup_history (
    id UUID PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    size_bytes BIGINT NOT NULL,
    row_counts JSONB NOT NULL
);
CREATE INDEX IF NOT EXISTS active_items_by_status ON items(status, next_up) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS active_sessions_by_date ON sessions(occurred_on DESC, created_at DESC) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS active_photos_by_owner ON photos(owner_type, owner_id, created_at) WHERE deleted_at IS NULL;
