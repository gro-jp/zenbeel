-- SPDX-License-Identifier: MIT OR Apache-2.0
-- Additive receipt storage. Existing items and legacy file operations remain valid.
CREATE TABLE upload_receipts (
    owner_id UUID NOT NULL,
    request_id UUID NOT NULL,
    item_id UUID NOT NULL,
    parent_id UUID,
    name TEXT NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    ring SMALLINT NOT NULL DEFAULT 0 CHECK (ring = 0),
    byte_size BIGINT NOT NULL CHECK (byte_size BETWEEN 0 AND 26214400),
    blake3_hash TEXT NOT NULL CHECK (blake3_hash ~ '^[0-9a-f]{64}$'),
    created_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (owner_id, request_id),
    UNIQUE (item_id, owner_id),
    FOREIGN KEY (item_id, owner_id) REFERENCES items(id, owner_id)
);
ALTER TABLE upload_receipts ENABLE ROW LEVEL SECURITY;
ALTER TABLE upload_receipts FORCE ROW LEVEL SECURITY;
CREATE POLICY local_workspace ON upload_receipts
    USING (owner_id = NULLIF(current_setting('app.actor_id', true), '')::uuid
        AND ring = 0 AND current_setting('app.verified_rings', true) = '0')
    WITH CHECK (owner_id = NULLIF(current_setting('app.actor_id', true), '')::uuid
        AND ring = 0 AND current_setting('app.verified_rings', true) = '0');
