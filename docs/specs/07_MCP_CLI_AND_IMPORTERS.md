# 07 — Unified `zenbeel` CLI, Dual-Transport MCP Server, Cloud Importers & Cold Backup

## 1. Unified Rust CLI (`crates/zenbeel-cli`, binary: `zenbeel`)

Every subcommand supports `--json` for deterministic scripting/agent pipelines and emits OTLP spans (`service.name = "zenbeel-cli"`) to ClickStack when `OTEL_EXPORTER_OTLP_ENDPOINT` is configured.

```bash
# Bidirectional folder sync & headless daemon watch
zenbeel sync ./Documents /Personal/Documents --watch

# Scan or ingest folders into AI CLI Magic Sort (with dry-run or undo)
zenbeel sort run ./Unsorted_Downloads --provider auto --dry-run
zenbeel sort inbox list
zenbeel sort undo <batch_ulid>

# Typo-tolerant + semantic search across files, OCR text, receipts, and EXIF
zenbeel search "electricity bill november 2026" --ring household --json

# 6-Ring sharing, timed auto-expiring links & visibility inspection
zenbeel share set <item_id> --ring close_family
zenbeel share link <item_id> --expires-in 24h --max-views 3 --strip-gps
zenbeel share who <item_id>

# Home Accounting, Bills & Office Connectors
zenbeel ledger summary --month 2026-12
zenbeel bills upcoming --days 14
zenbeel bills mark-paid <bill_item_id> --receipt ./payment_slip.pdf
zenbeel connectors test <connector_id> --sample-item <invoice_id>
zenbeel export tax-pack --year 2026 --out ./zenbeel-tax-pack-2026.zip

# Cloud Importers & Encrypted 3-2-1 Cold Backups
zenbeel import google-takeout ./takeout-*.zip --default-ring personal
zenbeel import apple-photos ~/Pictures/Photos\ Library.photoslibrary
zenbeel backup run --target s3://my-cold-bucket/zenbeel --verify-blake3

# Launch local stdio MCP server for Claude Code, Codex, Gemini CLI, or agy
zenbeel mcp --max-ring household
```

---

## 2. Dual-Transport Model Context Protocol Server (`crates/zenbeel-mcp`)

Supports both **Local `stdio`** (`zenbeel mcp`) and **Remote Streamable HTTP (`/mcp`)** on `zenbeel-server`.

### 2.1 Capability-Scoped MCP Tokens (Zero Over-Privileged Agent Access)
Every MCP session binds to a `mcp_capability_tokens` record restricting:
- `allowed_rings`: e.g., grant a tax-prep AI agent read access ONLY to `/Household/Receipts/**` and `/Personal/Taxes/2026/**` while cryptographically blocking family photos and passport scans.
- `allow_mutations`: `read_only` | `stage_only` | `write_non_public` (MCP tokens are NEVER permitted to promote `Personal` items directly to `Public` without human UI approval).

### 2.2 Exposed MCP Tools & Resources

| MCP Tool Name | Mode | Description |
| :--- | :--- | :--- |
| `zenbeel_search` | Read | Hybrid Tantivy + `pgvector` search across filenames, OCR, tags, merchants, dates, and amounts. |
| `zenbeel_get_item_details` | Read | Returns structured metadata, OCR text, accounting line items, and visibility provenance. |
| `zenbeel_who_can_see` | Read | Runs the deterministic `zenbeel-acl` visibility matrix for an item or folder. |
| `zenbeel_ledger_query` | Read | Aggregates Home Accounting expenses, tax buckets, budgets, and household member splits. |
| `zenbeel_upcoming_reminders` | Read | Lists upcoming utility bill due dates, expiring passports/certificates, and warranties. |
| `zenbeel_stage_magic_sort` | Stage | Runs AI classification on inbox/folder items and stages moves in a reversible batch. |
| `zenbeel_create_timed_share` | Write | Creates an auto-expiring capability link (capped at the MCP token's `max_ring` ceiling). |
| `zenbeel_trigger_connector` | Write | Triggers or replays an approved Invoice/PO outbound webhook or REST office connector. |

Resources exposed via `zenbeel://item/{id}/ocr`, `zenbeel://ledger/{year}/{month}`, and `zenbeel://inbox/magic-sort`.

---

## 3. Lossless Multi-Cloud Importers (`crates/zenbeel-importers`)

Executed as resumable, checkpointed `zenbeel-workflow` sagas so 500 GB+ multi-archive imports survive restarts cleanly:

1. **Google Takeout (`Photos` + `Drive`):**
   - Streams `.zip` / `.tgz` archives directly without extracting 500 GB to temp disk first.
   - **Truncated JSON Sidecar Stitcher:** Handles Google Takeout's notorious filename quirks (`IMG_1234.JPG.supplemental-metadata.json`, 46-char truncated `.suppl.json`, `(1)` collision suffixes, and edited `-edited` variants). Restores original `photoTakenTime`, `geoData`, `people` tags, `description`, `favorited`, and album memberships while deduplicating identical files across year-folders and album-folders via `BLAKE3`!
2. **Apple Ecosystem (`macOS .photoslibrary`, iCloud Photo Exports, iOS PhotoKit):**
   - Reads `originals/` + `resources/renders/` (or exported folder structures), pairs **Live Photos** (`HEIC` + `MOV` sharing `ContentIdentifier` metadata UUID), preserves burst stacks and favorites, and attaches `.AAE` edit sidecars without destroying raw originals.
3. **Android, Messaging Exports & Raw Folder Trees:**
   - Preserves Android Motion Photos, reconstructs stripped EXIF timestamps from filename patterns (`IMG-20210814-WA0003.jpg`, `PXL_20261102_041522123.jpg`, `Screenshot_2026...`), deduplicates via `BLAKE3`, and optionally queues unorganized non-photo documents into **Magic Sort**.

---

## 4. `BLAKE3` Bit-Rot Scrubber & Encrypted 3-2-1 Cold Backup

1. **Continuous Integrity Scrubber (`BitRotScrubWorkflow`):**
   - Background low-IOPS task reads ~3.5% of CAS blobs per day (100% monthly cycle), recomputes `BLAKE3`, updates `blobs.verified_at`, and immediately restores from cold backup + alerts via `zenbeel-notify` if silent storage corruption is ever detected.
2. **Zero-Knowledge Encrypted Cold Backup (`zenbeel backup`):**
   - Streams incremental `XChaCha20-Poly1305` encrypted content-defined chunks + encrypted PostgreSQL logical snapshot manifest to any S3-compatible bucket (Cloudflare R2, AWS S3 Glacier, Backblaze B2, MinIO) or remote ZFS/SFTP NAS target—ensuring full disaster recovery even if the primary home server is lost.
