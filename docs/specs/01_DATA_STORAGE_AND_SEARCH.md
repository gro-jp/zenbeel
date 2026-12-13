# 01 — Data Plane, `BLAKE3` CAS Storage, PostgreSQL RLS & Tantivy Search

## 1. Content-Addressable Blob Storage (`crates/zenbeel-storage`)

All binary payloads (RAW/JPEG/HEIC photos, Live Photo `.mov` pairs, scanned multi-page PDFs, Drive archives, derivatives) are stored by their **256-bit `BLAKE3` digest** so identical files uploaded from a phone, Google Takeout, and a laptop occupy disk once while preserving independent metadata items and ring permissions.

### 1.1 On-Disk / Tiered Layout

```text
$ZENBEEL_DATA_DIR/
├── blobs/
│   ├── raw/ab/cd/abcd1234...64hex.blob          # Plaintext CAS (Rings: Household -> Public)
│   └── enc/ef/01/ef019876...64hex.enc           # XChaCha20-Poly1305 encrypted (Personal Vault)
├── derivatives/
│   ├── thumb_sm/ab/cd/abcd1234..._256.webp      # 256px grid thumbnail
│   ├── thumb_lg/ab/cd/abcd1234..._1600.webp     # 1600px lightbox / AI vision preview
│   └── redacted/ab/cd/abcd1234..._clean.jpg     # Cached EXIF/GPS-stripped outer-ring derivative
├── staging/
│   └── uploads/{upload_ulid}/{chunk_idx}.part   # Resumable chunked mobile/CLI uploads
└── tantivy_index/                               # Embedded pure-Rust search segments
```

- **Encrypted `Personal` Ring Blobs:** When an item resides in Ring `0` (`Personal`), its blob and thumbnails are encrypted with a unique 256-bit Data Encryption Key (`DEK`) using `XChaCha20-Poly1305` (64 KiB chunked AEAD stream so range requests still work without buffering multi-GB videos in RAM). The `DEK` is wrapped by the user's Vault Master Key (`KEK`, derived via `Argon2id` or Passkey PRF/OS Keychain secret) and stored in `vault_wrapped_keys`.
- **Resumable Chunked Uploads:** Supports `PATCH /api/v1/uploads/{upload_id}` with `Content-Range` and per-chunk `X-Chunk-Blake3` headers plus final root `BLAKE3` verification—allowing native iOS/Android background tasks to survive Wi-Fi/cellular drops seamlessly.

---

## 2. PostgreSQL 17 Schema & Row-Level Security (`crates/zenbeel-db`)

Required extensions: `CREATE EXTENSION IF NOT EXISTS vector;` and `CREATE EXTENSION IF NOT EXISTS pgcrypto;`.
All primary keys use time-sortable **ULIDs** stored as `UUID` (16 bytes, monotonic B-tree locality).

### 2.1 Core Identity, Circles & Items DDL

```sql
-- 6 Concentric Privacy Rings (0 = tightest, 5 = world-readable)
CREATE TYPE privacy_ring AS ENUM (
    'personal',        -- 0: Owner only, envelope-encrypted at rest
    'household',       -- 1: Immediate co-living household
    'close_family',    -- 2: Parents, siblings, children across households
    'family_friends',  -- 3: Trusted extended family & close family friends
    'friends',         -- 4: General friend circle
    'public'           -- 5: Unauthenticated internet / OpenGraph / timed public links
);

CREATE TYPE item_kind AS ENUM (
    'photo', 'video', 'live_photo', 'document', 'receipt',
    'invoice', 'purchase_order', 'certificate', 'identity_doc',
    'utility_bill', 'warranty', 'generic_file', 'folder', 'album'
);

CREATE TABLE principals (
    id              UUID PRIMARY KEY,
    handle          TEXT NOT NULL UNIQUE,
    display_name    TEXT NOT NULL,
    email           TEXT UNIQUE,
    avatar_item_id  UUID,
    is_owner        BOOLEAN NOT NULL DEFAULT FALSE,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Maps each contact/member into an owner's concentric ring
CREATE TABLE ring_memberships (
    owner_id        UUID NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
    member_id       UUID NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
    ring            privacy_ring NOT NULL CHECK (ring <> 'personal'),
    granted_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at      TIMESTAMPTZ, -- Optional timed ring membership (e.g., houseguest)
    PRIMARY KEY (owner_id, member_id)
);

CREATE TABLE blobs (
    blake3_hash     CHAR(64) PRIMARY KEY,
    byte_size       BIGINT NOT NULL,
    mime_type       TEXT NOT NULL,
    is_encrypted    BOOLEAN NOT NULL DEFAULT FALSE,
    width_px        INT,
    height_px       INT,
    duration_ms     BIGINT,
    phash_64        BIGINT, -- Perceptual image hash for near-duplicate grouping
    storage_tier    TEXT NOT NULL DEFAULT 'local_cas',
    verified_at     TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE items (
    id                  UUID PRIMARY KEY,
    owner_id            UUID NOT NULL REFERENCES principals(id),
    parent_id           UUID REFERENCES items(id) ON DELETE SET NULL,
    kind                item_kind NOT NULL,
    title               TEXT NOT NULL,
    virtual_path        TEXT NOT NULL, -- e.g. '/Household/Bills/Utilities/2026-12/tepco.pdf'
    primary_blob_hash   CHAR(64) REFERENCES blobs(blake3_hash),
    paired_blob_hash    CHAR(64) REFERENCES blobs(blake3_hash), -- Live Photo MOV / .AAE edit
    effective_ring      privacy_ring NOT NULL DEFAULT 'personal',
    inherit_parent_ring BOOLEAN NOT NULL DEFAULT TRUE,
    captured_at         TIMESTAMPTZ,
    timezone_iana       TEXT,
    gps_lat             DOUBLE PRECISION,
    gps_lon             DOUBLE PRECISION,
    exif_safe_json      JSONB NOT NULL DEFAULT '{}'::jsonb,
    exif_sensitive_json JSONB NOT NULL DEFAULT '{}'::jsonb, -- Serial numbers, home SSID, exact GPS
    ocr_text            TEXT,
    ai_summary          TEXT,
    ai_classification   JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding           vector(768), -- pgvector semantic/visual embedding
    is_trashed          BOOLEAN NOT NULL DEFAULT FALSE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_items_owner_ring_captured ON items (owner_id, effective_ring, captured_at DESC);
CREATE INDEX idx_items_parent ON items (parent_id) WHERE NOT is_trashed;
CREATE INDEX idx_items_virtual_path ON items (owner_id, virtual_path);
CREATE INDEX idx_items_embedding_hnsw ON items USING hnsw (embedding vector_cosine_ops);

-- Envelope encryption keys for 'personal' ring items
CREATE TABLE vault_wrapped_keys (
    item_id         UUID PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    wrapped_dek     BYTEA NOT NULL,
    nonce           BYTEA NOT NULL,
    kek_key_id      TEXT NOT NULL,
    rotated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Ad-hoc item/folder/album overrides & Timed Auto-Expiring Shares
CREATE TABLE share_grants (
    id                  UUID PRIMARY KEY,
    item_id             UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    granted_by          UUID NOT NULL REFERENCES principals(id),
    target_principal_id UUID REFERENCES principals(id) ON DELETE CASCADE,
    target_ring         privacy_ring,
    capability_token_h  CHAR(64) UNIQUE, -- BLAKE3 hash of bearer URL token for guest/public links
    effect              TEXT NOT NULL CHECK (effect IN ('allow', 'deny')),
    can_comment         BOOLEAN NOT NULL DEFAULT TRUE,
    can_download        BOOLEAN NOT NULL DEFAULT TRUE,
    keep_gps_exif       BOOLEAN NOT NULL DEFAULT FALSE,
    password_argon2     TEXT,
    max_views           INT,
    view_count          INT NOT NULL DEFAULT 0,
    expires_at          TIMESTAMPTZ, -- Millisecond-exact auto-expiry
    revoked_at          TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_share_grants_item_active ON share_grants (item_id)
    WHERE revoked_at IS NULL;
CREATE INDEX idx_share_grants_expiry ON share_grants (expires_at)
    WHERE expires_at IS NOT NULL AND revoked_at IS NULL;
```

### 2.2 PostgreSQL Row-Level Security (Defense-in-Depth)

Every `sqlx` request transaction begins with a mandatory `ScopedTx` wrapper:
```sql
SELECT set_config('app.actor_id', $1, true);          -- UUID or '00000000-0000-0000-0000-000000000000' for anonymous
SELECT set_config('app.share_token_hash', $2, true);  -- Optional capability link hash
```

RLS policy on `items`:
```sql
ALTER TABLE items ENABLE ROW LEVEL SECURITY;
ALTER TABLE items FORCE ROW LEVEL SECURITY;

CREATE POLICY items_concentric_isolation ON items
    FOR SELECT
    USING (
        -- 1. Owner sees everything
        owner_id = NULLIF(current_setting('app.actor_id', true), '')::UUID
        OR (
            NOT is_trashed
            -- 2. Explicit active deny always blocks non-owners
            AND NOT EXISTS (
                SELECT 1 FROM share_grants sg
                WHERE sg.item_id = items.id
                  AND sg.effect = 'deny'
                  AND sg.revoked_at IS NULL
                  AND (sg.expires_at IS NULL OR sg.expires_at > NOW())
                  AND sg.target_principal_id = NULLIF(current_setting('app.actor_id', true), '')::UUID
            )
            AND (
                -- 3. Public ring item
                effective_ring = 'public'
                -- 4. Concentric ring membership (member in inner ring sees inner..public)
                OR (
                    effective_ring <> 'personal'
                    AND EXISTS (
                        SELECT 1 FROM ring_memberships rm
                        WHERE rm.owner_id = items.owner_id
                          AND rm.member_id = NULLIF(current_setting('app.actor_id', true), '')::UUID
                          AND (rm.expires_at IS NULL OR rm.expires_at > NOW())
                          AND rm.ring <= items.effective_ring -- Enum order: household < close_family < family_friends < friends < public
                    )
                )
                -- 5. Active Timed / Capability / Principal Share Grant
                OR EXISTS (
                    SELECT 1 FROM share_grants sg
                    WHERE sg.item_id = items.id
                      AND sg.effect = 'allow'
                      AND sg.revoked_at IS NULL
                      AND (sg.expires_at IS NULL OR sg.expires_at > NOW())
                      AND (sg.max_views IS NULL OR sg.view_count < sg.max_views)
                      AND (
                          sg.target_principal_id = NULLIF(current_setting('app.actor_id', true), '')::UUID
                          OR (
                              sg.capability_token_h IS NOT NULL
                              AND sg.capability_token_h = NULLIF(current_setting('app.share_token_hash', true), '')
                          )
                      )
                )
            )
        )
    );
```

---

## 3. Embedded Pure-Rust Search Engine (`crates/zenbeel-search`)

Built on **Tantivy** (`MIT`) + PostgreSQL `pgvector` with **zero external search sidecars**:

1. **Tantivy Schema Fields:**
   - `item_id` (`STRING | STORED`)
   - `owner_id` (`STRING | FAST`)
   - `kind` (`STRING | FAST`)
   - `effective_ring_rank` (`U64 | FAST`: `0=personal .. 5=public`)
   - `allowed_principals` (`STRING` multi-valued token facet)
   - `denied_principals` (`STRING` multi-valued token facet)
   - `earliest_grant_expiry_ms` (`I64 | FAST`)
   - `title` (`TEXT`, fuzzy + prefix n-gram analyzer, boost `3.0`)
   - `virtual_path_facets` (`FACET`, e.g., `/Household/Receipts/2026/12`)
   - `ocr_and_body` (`TEXT`, multilingual tokenizer supporting Latin, CJK, Arabic/Urdu/Persian/Turkish scripts)
   - `merchant_or_vendor` (`TEXT | FAST`, boost `2.5`)
   - `captured_epoch_s` (`I64 | FAST | INDEXED`)
   - `amount_minor` (`I64 | FAST`, for range queries like `receipts > 5000 JPY`)

2. **ACL-Safe Hybrid Retrieval:**
   - Every Tantivy query injects a mandatory boolean `AclFilterQuery` derived from the caller's `actor_id` and verified ring rank (`effective_ring_rank >= caller_ring_rank` OR `allowed_principals` match, excluding `denied_principals`).
   - Top-K results from Tantivy BM25/fuzzy query and `pgvector` HNSW cosine similarity are merged via **Reciprocal Rank Fusion (RRF)** and verified against PostgreSQL RLS IDs before hydration—guaranteeing zero unauthorized existence leaks even during race-condition permission revocations.
