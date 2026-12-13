-- SPDX-License-Identifier: MIT OR Apache-2.0
CREATE TABLE IF NOT EXISTS items (
    id UUID PRIMARY KEY,
    owner_id UUID NOT NULL,
    parent_id UUID,
    name TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    kind TEXT NOT NULL CHECK (kind IN ('file', 'folder')),
    ring SMALLINT NOT NULL DEFAULT 0 CHECK (ring = 0),
    byte_size BIGINT NOT NULL DEFAULT 0 CHECK (byte_size BETWEEN 0 AND 26214400),
    blake3_hash TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    trashed_at TIMESTAMPTZ,
    UNIQUE (id, owner_id),
    FOREIGN KEY (parent_id, owner_id) REFERENCES items(id, owner_id),
    CHECK ((kind = 'folder' AND parent_id IS NULL AND byte_size = 0 AND blake3_hash IS NULL)
        OR (kind = 'file' AND blake3_hash ~ '^[0-9a-f]{64}$'))
);
CREATE UNIQUE INDEX IF NOT EXISTS items_active_name
    ON items (owner_id, parent_id, name) NULLS NOT DISTINCT WHERE trashed_at IS NULL;
CREATE INDEX IF NOT EXISTS items_parent ON items (owner_id, parent_id);
ALTER TABLE items ENABLE ROW LEVEL SECURITY;
ALTER TABLE items FORCE ROW LEVEL SECURITY;
CREATE POLICY local_workspace ON items
    USING (owner_id = NULLIF(current_setting('app.actor_id', true), '')::uuid
        AND ring = 0 AND current_setting('app.verified_rings', true) = '0')
    WITH CHECK (owner_id = NULLIF(current_setting('app.actor_id', true), '')::uuid
        AND ring = 0 AND current_setting('app.verified_rings', true) = '0');
