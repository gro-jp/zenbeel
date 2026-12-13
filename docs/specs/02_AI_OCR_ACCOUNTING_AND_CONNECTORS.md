# 02 — Local AI CLI Router, OCR Taxonomy, Home Accounting & Office Connectors

## 1. Two-Stage Ingestion & Local AI CLI Multiplexer (`crates/zenbeel-ai-router`)

Zenbeel never blocks upload responsiveness on AI latency and never wastes AI CLI subscription tokens on trivial duplicates.

### 1.1 Stage 1: Instant Pure-Rust Pre-Pass (`< 40 ms` for images, `< 250 ms` for PDFs)
1. **Hash & Exact Dedupe:** Compute `BLAKE3` digest during stream write; short-circuit blob extraction if hash already exists in `blobs`.
2. **Metadata & Perceptual Hash:** Extract EXIF/XMP/IPTC (`kamadak-exif`), QuickTime creation atoms for videos/Live Photos, and 64-bit DCT perceptual hash (`phash_64`) to stack near-duplicate photo bursts.
3. **Text & Layout Pre-Extraction:**
   - Native PDF text layer extraction (`lopdf` / `pdf-extract`).
   - Pure-Rust local OCR (`ocrs` + `rten` detection/recognition models, `MIT OR Apache-2.0`) on scanned receipts, invoices, certificates, and document images, outputting bounding-box text lines + layout reading order.

### 1.2 Stage 2: Quota-Aware Headless AI CLI Worker Pool

`zenbeel-ai-router` dispatches downscaled `1600px` WebP thumbnails + Stage-1 OCR text to an async pool of configured local CLI workers:

| Provider Adapter | Default Headless Invocation | Quota / Health Strategy |
| :--- | :--- | :--- |
| **`agy`** (Antigravity / Gemini CLI wrapper) | `agy -p --output-format json --json-schema <schema_file>` | Polls `agy usage --json`; prefers flash/fast tier for routine receipts, escalates ambiguous multi-page contracts. |
| **`claude`** (Claude Code CLI) | `claude -p --output-format json --json-schema <schema> --no-session-persistence` | Supports multiple concurrent `$CLAUDE_CONFIG_DIR` worker profiles (`profile-01..N`) with automatic cooldown on 429/quota exit. |
| **`codex`** (OpenAI Codex CLI) | `codex exec --sandbox read-only --output-schema <schema_file> -` | Isolated read-only temp dir containing only the redacted `1600px` image + OCR `.txt`. |
| **`gemini`** (Google Gemini CLI) | `gemini -p --output-format json` | Schema-validated with automatic 1-turn JSON repair fallback. |

**Subprocess Sandbox Rules:**
- Every CLI subprocess executes inside an ephemeral empty temp directory (`/tmp/zenbeel-ai-{ulid}/`) containing ONLY the resized preview and pre-extracted OCR text—never the live blob directory, database socket, or `.env` secrets.
- `tokio::process::Command` enforces `kill_on_drop(true)`, scrubbed environment variables (passing only the target CLI's specific home/auth profile dir), hard wall-clock timeout (`45s`), and an OpenTelemetry span (`ai.cli.classify`) recording `ai.provider`, `ai.profile_id`, `ai.latency_ms`, `ai.exit_code`, and `ai.confidence`.

---

## 2. Canonical Classification JSON Schema & Reversible Magic Sort

### 2.1 AI Output Contract (`ClassificationResult`)

```json
{
  "doc_kind": "receipt | invoice | purchase_order | utility_bill | certificate | identity_doc | warranty | photo | generic_file",
  "confidence": 0.96,
  "suggested_title": "2026-12-13 OK Store Yokohama Groceries",
  "suggested_virtual_path": "/Household/Receipts/Groceries/2026/12",
  "suggested_ring": "household",
  "tags": ["groceries", "food", "yokohama"],
  "summary": "Grocery receipt from OK Store totaling 6,480 JPY incl. 8% reduced consumption tax.",
  "important_dates": {
    "document_date": "2026-12-13",
    "due_date": null,
    "expiry_date": null
  },
  "accounting_receipt": {
    "merchant_name": "OK Store",
    "merchant_tax_id": "T1234567890123",
    "currency": "JPY",
    "subtotal_minor": 6000,
    "tax_buckets": [
      { "rate_bps": 800, "label": "Reduced 8%", "tax_minor": 480 }
    ],
    "total_minor": 6480,
    "payment_method": "credit_card",
    "category": "groceries",
    "line_items": [
      { "description": "Hokkaido Milk 1L", "qty": 2, "unit_minor": 218, "total_minor": 436, "tax_rate_bps": 800 }
    ]
  },
  "b2b_document": null
}
```

### 2.2 Deterministic Life Taxonomy & Reversible Move Ledger
- **Default Taxonomy Roots:**
  - `/Personal/Identity/` (Passports, IDs, MyNumber/SSN, Visas -> triggers Expiry Radar)
  - `/Personal/Certificates/Education/` (Degrees, transcripts, school certificates)
  - `/Personal/Taxes/{YYYY}/`
  - `/Household/Bills/Utilities/{YYYY}/{MM}/` (Electricity, water, gas, fiber -> triggers Bill Payment Saga)
  - `/Household/Receipts/{Category}/{YYYY}/{MM}/` (Groceries, dining, medical, transit, electronics -> commits to Home Accounting)
  - `/Household/Warranties/` (Appliances, servers, vehicles -> triggers Warranty Expiry Radar)
  - `/Business/Invoices/{YYYY}/{MM}/` & `/Business/PurchaseOrders/{YYYY}/{MM}/` (-> triggers Office Connectors)
  - `/CloseFamily/Photos/{YYYY}/{Event_Or_Month}/`
- **Confidence Gating & 1-Click Undo (`magic_sort_batches` & `magic_sort_moves`):**
  - Items with `confidence >= 0.85` auto-file into `suggested_virtual_path`, recording `(batch_id, item_id, previous_path, new_path, previous_ring, new_ring)` in `magic_sort_moves`. Note: AI **never** auto-promotes an item to an outer ring wider than the upload folder's configured ceiling (`Personal` by default for raw uploads unless uploaded inside a `Household` dropbox).
  - Items with `confidence < 0.85` stay in `/Inbox/NeedsReview` and appear in the **Magic Sort Staging Inbox** on Web, iOS, and Android for 1-tap batch approval or correction.
  - Running `POST /api/v1/magic-sort/{batch_id}/undo` or `zenbeel sort undo <batch_id>` atomically restores every item in the batch.

---

## 3. Built-In Home Accounting Engine (`crates/zenbeel-ledger`)

Whenever a `receipt` or `utility_bill` is confirmed (automatically above threshold or via 1-tap mobile scan review), `zenbeel-ledger` records structured financial entries in minor currency units (`BIGINT`, e.g., integer Yen or cents—never floating-point):

```sql
CREATE TABLE ledger_accounts (
    id              UUID PRIMARY KEY,
    owner_id        UUID NOT NULL REFERENCES principals(id),
    scope_ring      privacy_ring NOT NULL DEFAULT 'household' CHECK (scope_ring IN ('personal', 'household')),
    name            TEXT NOT NULL, -- e.g. 'Household Shared Expenses', 'Personal Tax Deductible'
    base_currency   CHAR(3) NOT NULL DEFAULT 'JPY',
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE ledger_entries (
    id                  UUID PRIMARY KEY,
    ledger_id           UUID NOT NULL REFERENCES ledger_accounts(id) ON DELETE CASCADE,
    source_item_id      UUID NOT NULL UNIQUE REFERENCES items(id) ON DELETE CASCADE,
    paid_by_principal   UUID NOT NULL REFERENCES principals(id),
    entry_date          DATE NOT NULL,
    merchant_name       TEXT NOT NULL,
    merchant_tax_id     TEXT, -- e.g. Qualified Invoice Issuer T-number / VAT ID
    category            TEXT NOT NULL, -- groceries, utilities, medical, education, hardware, etc.
    currency            CHAR(3) NOT NULL,
    subtotal_minor      BIGINT NOT NULL,
    tax_total_minor     BIGINT NOT NULL,
    total_minor         BIGINT NOT NULL,
    tax_breakdown_json  JSONB NOT NULL DEFAULT '[]'::jsonb,
    payment_method      TEXT,
    is_tax_deductible   BOOLEAN NOT NULL DEFAULT FALSE,
    tax_category        TEXT, -- e.g. 'medical_expense_deduction', 'home_office'
    reconciled          BOOLEAN NOT NULL DEFAULT FALSE,
    notes               TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE ledger_line_items (
    id              UUID PRIMARY KEY,
    entry_id        UUID NOT NULL REFERENCES ledger_entries(id) ON DELETE CASCADE,
    line_index      INT NOT NULL,
    description     TEXT NOT NULL,
    quantity        NUMERIC(12, 3) NOT NULL DEFAULT 1,
    unit_minor      BIGINT NOT NULL,
    tax_rate_bps    INT,
    total_minor     BIGINT NOT NULL
);

CREATE TABLE ledger_budgets (
    id              UUID PRIMARY KEY,
    ledger_id       UUID NOT NULL REFERENCES ledger_accounts(id) ON DELETE CASCADE,
    category        TEXT NOT NULL,
    monthly_limit_minor BIGINT NOT NULL,
    alert_pct       INT NOT NULL DEFAULT 85, -- Fires notification at 85% and 100%
    UNIQUE (ledger_id, category)
);

CREATE TABLE ledger_member_splits (
    entry_id        UUID NOT NULL REFERENCES ledger_entries(id) ON DELETE CASCADE,
    principal_id    UUID NOT NULL REFERENCES principals(id),
    share_minor     BIGINT NOT NULL,
    settled_at      TIMESTAMPTZ,
    PRIMARY KEY (entry_id, principal_id)
);
```

### Home Accounting Capabilities
- **Monthly Category Rollups & Burn Alerts:** Tracks daily/monthly spend by category (`groceries`, `utilities`, `medical`, `dining`, `childcare/education`), firing a `zenbeel-notify` alert when a category crosses `alert_pct` (default `85%`).
- **Household Member Split & Settlement:** Calculates net balances across `Household` members (`Who paid` vs `Equal/Custom % split`).
- **1-Click Fiscal Tax Pack Exporter:** Exports `CSV` + `JSON` summary ledgers bundled into a `.zip` with every underlying receipt/bill PDF renamed deterministically (`2026-12-13_medical_6480JPY_clinic-receipt_<shortid>.pdf`) and SHA-256/BLAKE3 manifest for accountants or tax audits.

---

## 4. Invoice & Purchase Order OCR -> Office Webhook & API Connectors (`crates/zenbeel-connectors`)

When Zenbeel scans or ingests a B2B document (`invoice`, `purchase_order`, `quote`, `delivery_note`), it extracts:
- `doc_type`, `document_number` (`INV-2026-0412`), `po_reference` (`PO-9981`), `issue_date`, `due_date`
- `vendor_name`, `vendor_tax_id`, `vendor_iban_or_bank_json`, `buyer_name`
- `currency`, `net_minor`, `tax_minor`, `gross_minor`, `tax_buckets[]`, `line_items[]`

### 4.1 Outbound Connector Architecture

Users configure one or more **Office Connectors** in Web UI or CLI (`zenbeel connectors add`):

```sql
CREATE TABLE outbound_connectors (
    id                  UUID PRIMARY KEY,
    owner_id            UUID NOT NULL REFERENCES principals(id) ON DELETE CASCADE,
    name                TEXT NOT NULL, -- e.g. 'Zenex Backoffice ERP', 'Freee / Accounting Webhook'
    enabled             BOOLEAN NOT NULL DEFAULT TRUE,
    trigger_doc_kinds   item_kind[] NOT NULL, -- e.g. '{invoice,purchase_order}'
    trigger_path_prefix TEXT,                 -- Optional folder filter e.g. '/Business/'
    auto_fire_min_conf  REAL NOT NULL DEFAULT 0.92, -- Below this, queues for 1-click 'Approve & Send'
    transport_kind      TEXT NOT NULL CHECK (transport_kind IN ('webhook_hmac', 'rest_json', 'rest_multipart')),
    endpoint_url        TEXT NOT NULL,
    http_method         TEXT NOT NULL DEFAULT 'POST' CHECK (http_method IN ('POST', 'PUT', 'PATCH')),
    auth_scheme         TEXT NOT NULL CHECK (auth_scheme IN ('none', 'bearer', 'api_key_header', 'basic', 'oauth2_client_credentials', 'hmac_sha256_only')),
    auth_header_name    TEXT, -- e.g. 'X-API-Key' or 'Authorization'
    encrypted_secret    BYTEA, -- XChaCha20-Poly1305 wrapped API token / HMAC secret / OAuth client secret
    secret_nonce        BYTEA,
    custom_headers_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    payload_template    TEXT, -- Deterministic JSON pointer / MiniJinja template (MIT/Apache-2.0)
    attach_original_pdf BOOLEAN NOT NULL DEFAULT TRUE,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE connector_deliveries (
    id                  UUID PRIMARY KEY,
    connector_id        UUID NOT NULL REFERENCES outbound_connectors(id) ON DELETE CASCADE,
    item_id             UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    workflow_run_id     UUID NOT NULL,
    idempotency_key     TEXT NOT NULL UNIQUE, -- 'zb_deliv_{connector_id}_{item_id}_{doc_hash}'
    status              TEXT NOT NULL CHECK (status IN ('awaiting_approval', 'queued', 'delivered', 'retrying', 'failed_dlq')),
    attempt_count       INT NOT NULL DEFAULT 0,
    last_http_status    INT,
    last_response_body  TEXT,
    otel_trace_id       CHAR(32) NOT NULL,
    next_attempt_at     TIMESTAMPTZ,
    delivered_at        TIMESTAMPTZ,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 4.2 Delivery Security, Idempotency & Tracing Guarantees
1. **SSRF Guard:** Outbound URLs resolve through a custom `reqwest` DNS resolver rejecting loopback, link-local (`169.254.169.254` cloud metadata), and RFC1918 private IPs unless the instance admin explicitly enables `ALLOW_LAN_CONNECTOR_TARGETS=true` for on-prem ERPs.
2. **Cryptographic Signing & Idempotency:** Every outbound call includes:
   - `Idempotency-Key: <idempotency_key>`
   - `X-Zenbeel-Timestamp: <unix_epoch_sec>`
   - `X-Zenbeel-Signature-256: sha256=<HMAC-SHA256(timestamp + "." + raw_body)>`
   - `traceparent: 00-<trace_id>-<span_id>-01` (linking Zenbeel's ClickStack trace directly into your office app's telemetry!)
3. **Durable Retries & 1-Click Replay:** Managed by `zenbeel-workflow` with exponential jittered backoff (`10s`, `1m`, `5m`, `30m`, `2h`, `12h`, max 6 attempts) before parking in `failed_dlq` and alerting via `zenbeel-notify` (Push/Slack/Telegram) with a **Replay Now** action.
