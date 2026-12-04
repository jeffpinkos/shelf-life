
                CREATE TABLE IF NOT EXISTS hauls (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, acquired_on TEXT NOT NULL,
                    notes TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS items (
                    id TEXT PRIMARY KEY, haul_id TEXT REFERENCES hauls(id) ON DELETE SET NULL,
                    title TEXT NOT NULL, creator TEXT NOT NULL DEFAULT '',
                    media_type TEXT NOT NULL CHECK(media_type IN ('book','comic','film','tv','music','video_game','tabletop_game')),
                    status TEXT NOT NULL DEFAULT 'not_started' CHECK(status IN ('not_started','in_progress','completed','abandoned')),
                    condition TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
                    acquired_on TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, item_id TEXT NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                    occurred_on TEXT NOT NULL, minutes REAL CHECK(minutes >= 0),
                    amount REAL CHECK(amount >= 0), unit TEXT NOT NULL DEFAULT 'pages',
                    position TEXT NOT NULL DEFAULT '', notes TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS photos (
                    id TEXT PRIMARY KEY, owner_type TEXT NOT NULL CHECK(owner_type IN ('haul','item')),
                    owner_id TEXT NOT NULL, filename TEXT NOT NULL, mime TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS sessions_by_item ON sessions(item_id, occurred_on);
                CREATE INDEX IF NOT EXISTS items_by_haul ON items(haul_id);
                CREATE INDEX IF NOT EXISTS photos_by_owner ON photos(owner_type, owner_id);
                PRAGMA user_version=1;
            