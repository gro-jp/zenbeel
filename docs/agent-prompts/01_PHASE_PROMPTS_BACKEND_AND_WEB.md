# 01 — Copy-Paste Prompts: Rust Backend, AI Router, Accounting, Connectors, HARM Web & CLI/MCP

Copy and paste each prompt below sequentially (or across parallel worktrees after Milestone 1) into `claude`, `codex`, `gemini`, or `agy`.

---

## Prompt M1: Workspace Spine, ClickStack OTel/RUM, Envelope Crypto & Postgres RLS

```text
Read @AGENTS.md, @docs/specs/00_MASTER_ARCHITECTURE.md, @docs/specs/01_DATA_STORAGE_AND_SEARCH.md, and @docs/specs/08_OTEL_RUM_CLICKSTACK_AND_BUILD_PLAN.md completely before writing code.

Execute Milestone 1 (Foundation Spine) using strict TDD:
1. Initialize the Cargo workspace (`MIT OR Apache-2.0`) with all crate stubs matching `00_MASTER_ARCHITECTURE.md` Section 2, plus `deny.toml` rejecting AGPL, GPL, SSPL, and BUSL/BSL licenses.
2. Implement `crates/xtask`:
   - Compile `design/tokens.json` into CSS custom properties (`tokens.generated.css`), Swift (`Tokens.generated.swift`), and Kotlin (`Tokens.generated.kt`).
   - Add `openapi` export scaffolding using `utoipa`.
3. Implement `crates/zenbeel-core`:
   - Typed ULID wrappers, `PrivacyRing` (`Personal`, `Household`, `CloseFamily`, `FamilyFriends`, `Friends`, `Public` with strict enum ordering `0..=5`), `ItemKind`, domain error hierarchy, and streaming 64KiB-chunked `XChaCha20-Poly1305` envelope encryption (`DEK` wrapped by `KEK`) with `zeroize` memory wiping.
4. Implement `crates/zenbeel-telemetry`:
   - OTLP gRPC (`4317`) and HTTP (`4318`) initialization targeting ClickStack.
   - Axum W3C `traceparent` + `baggage` (`session.id` / `rum.sessionId`) extraction/injection middleware.
   - Authenticated `/api/v1/rum/v1/traces` and `/api/v1/rum/v1/logs` rate-limited proxy forwarding browser & mobile RUM payloads to ClickStack with mandatory PII attribute scrubbing.
5. Implement `crates/zenbeel-db`:
   - All SQL migrations from `01_DATA_STORAGE_AND_SEARCH.md`, `02_AI_OCR_ACCOUNTING_AND_CONNECTORS.md`, `04_WORKFLOWS_REMINDERS_AND_NOTIFY.md`, and `05_HARM_WEB_SOCIAL_AND_WEBMCP.md`.
   - `ScopedTx` guard enforcing `SET LOCAL app.actor_id` and `SET LOCAL app.share_token_hash` on every query with `FORCE ROW LEVEL SECURITY`.

Verification required before completion:
- `cargo fmt --all -- --check`
- `cargo clippy --workspace --all-targets -- -D warnings`
- Full unit + Postgres integration tests proving RLS blocks unauthorized cross-principal reads and OTLP spans export cleanly to ClickStack.
```

---

## Prompt M2: `BLAKE3` CAS Storage, 6-Ring `zenbeel-acl`, Timed Expiry & Tantivy Search

```text
Read @AGENTS.md, @docs/specs/01_DATA_STORAGE_AND_SEARCH.md, and @docs/specs/03_ACL_TIMED_SHARING_AND_SYNDICATION.md.

Implement Milestone 2 across `crates/zenbeel-storage`, `crates/zenbeel-acl`, and `crates/zenbeel-search` using strict TDD:
1. `zenbeel-storage`:
   - Content-addressable `BLAKE3` blob store (`raw/` for rings 1..5, `enc/` `XChaCha20-Poly1305` for `Personal` ring 0).
   - Resumable chunked upload staging (`PATCH` chunks with `X-Chunk-Blake3` + final Merkle digest verification) and batch `POST /api/v1/blobs/has` dedupe pre-check.
   - WebP derivative generator (`256px`, `1600px`) and byte-level EXIF/GPS circle redaction proxy matching the table in `03_ACL_TIMED_SHARING_AND_SYNDICATION.md` Section 3.1.
2. `zenbeel-acl`:
   - Deterministic 6-ring concentric ReBAC evaluator (`Owner` > `Trash` > `Explicit Deny` > `Concentric Ring` > `Active Share Grant` > `Deny 404`).
   - Millisecond-exact timed auto-expiring share validation (`expires_at > NOW()`) and atomic `max_views` decrement.
   - Explainable "Who Can See What" audit generator (`visibility-audit`) and read-only "View-As [Principal / Ring]" session context.
3. `zenbeel-search`:
   - Embedded pure-Rust `tantivy` indexer & searcher (multilingual Latin/CJK/Arabic/Urdu/Persian/Turkish tokenization, typo-tolerant fuzzy prefix, facets, amount range filters) with mandatory `AclFilterQuery` fast-fields + `pgvector` HNSW Reciprocal Rank Fusion (RRF) and RLS post-verification.

Write exhaustive boundary tests for all 6 rings, `expires_at - 1ms` vs `+ 1ms`, `max_views` exhaustion, EXIF GPS byte stripping, and zero-leak search filtering.
```

---

## Prompt M3: Pure-Rust Durable Workflows (`zenbeel-workflow`) & Multi-Channel Notifications (`zenbeel-notify`)

```text
Read @AGENTS.md and @docs/specs/04_WORKFLOWS_REMINDERS_AND_NOTIFY.md.

Implement Milestone 3 in `crates/zenbeel-workflow` and `crates/zenbeel-notify` using strict TDD:
1. `zenbeel-workflow`:
   - PostgreSQL durable execution engine using `FOR UPDATE SKIP LOCKED` heartbeated worker leases, `LISTEN/NOTIFY` sub-millisecond wakeup, and `workflow_journal` memoized step/signal replay.
   - OpenTelemetry Span Linking connecting waking timer spans back to `(origin_trace_id, origin_span_id)`.
   - Built-in sagas: `BillPaymentLifecycle` (IANA timezone milestones `-7d`, `-2d`, `Due`, `+1d Overdue`, handling `signal::mark_paid` and `signal::snooze` + `RRULE` recurrence), `DocumentExpiryRadar` (passports, IDs, certificates, warranties), and `TimedShareExpiryWorkflow`.
2. `zenbeel-notify`:
   - Pluggable `NotificationChannel` implementations with envelope-encrypted credentials for:
     a) Native Push (APNs + FCM + UnifiedPush + optional stateless push-relay client)
     b) Web Push (`RFC 8030` + `VAPID`)
     c) Email (`lettre` SMTP multipart + `.ics` bill due-date attachments)
     d) Telegram Bot API (with HMAC-signed inline callback buttons for `Mark Paid`, `Snooze 24h`, `Approve Webhook`)
     e) WhatsApp Cloud API (template sender + `X-Hub-Signature-256` webhook verifier)
     f) Slack (Block Kit Incoming Webhooks + Bot interactivity with `1 msg/sec` rate limiter and `429 Retry-After` backoff).

Include crash-recovery lease expiry tests and simulated webhook callback signal tests.
```

---

## Prompt M4: AI CLI Router, OCR Pre-Pass, Home Accounting Ledger & Office Connectors

```text
Read @AGENTS.md and @docs/specs/02_AI_OCR_ACCOUNTING_AND_CONNECTORS.md.

Implement Milestone 4 across `crates/zenbeel-ai-router`, `crates/zenbeel-ledger`, and `crates/zenbeel-connectors` using strict TDD:
1. `zenbeel-ai-router`:
   - Stage-1 pure-Rust pre-pass: EXIF/QuickTime timestamps, 64-bit `phash_64` near-duplicate grouping, embedded PDF text, and pure-Rust `ocrs` OCR layout extraction.
   - Stage-2 quota-aware headless CLI worker pool supporting `agy`, `claude`, `codex`, and `gemini` with ephemeral read-only temp sandboxes, environment scrubbing, `45s` timeouts, automatic failover across profiles on 429/non-zero exit, strict JSON schema parsing (`ClassificationResult`), and OTel `ai.cli.classify` spans.
   - Deterministic Life Taxonomy router + reversible Magic Sort batch/move ledger (`confidence >= 0.85` auto-file without widening ring ceiling; `< 0.85` -> Staging Inbox; 1-click atomic batch `undo`).
2. `zenbeel-ledger` (Home Accounting):
   - Integer minor-unit accounting entries (`ledger_accounts`, `ledger_entries`, `ledger_line_items`, `ledger_budgets`, `ledger_member_splits`) populated automatically from scanned receipts and utility bills.
   - Category burn-rate budget alerts (`85%` / `100%`), household member split settlement math, and 1-click **Fiscal Tax Pack** `.zip` generator (`CSV` + `JSON` + deterministically named receipt PDFs + `BLAKE3` manifest).
3. `zenbeel-connectors` (Office Webhooks & Token REST APIs):
   - Invoice & Purchase Order OCR trigger engine supporting `webhook_hmac`, `rest_json`, and `rest_multipart` (attaching original PDF) with envelope-encrypted `Bearer` / API Key / Basic / OAuth2 tokens.
   - Custom DNS SSRF guard, `Idempotency-Key`, `X-Zenbeel-Signature-256` HMAC signing, W3C `traceparent` header propagation, durable exponential backoff retries via `zenbeel-workflow`, and 1-click DLQ replay.
```

---

## Prompt M5: HARM Web (`HTMX 4.0` + `Maud` + Vanilla JS WC), Social Layer, External Syndication & WebMCP

```text
Read @AGENTS.md, @docs/specs/03_ACL_TIMED_SHARING_AND_SYNDICATION.md (Section 4), and @docs/specs/05_HARM_WEB_SOCIAL_AND_WEBMCP.md.

Implement Milestone 5 across `crates/zenbeel-web-ui`, `crates/zenbeel-syndication`, and `crates/zenbeel-server` using strict TDD (ZERO Node.js, ZERO SPA frameworks):
1. `zenbeel-web-ui`:
   - Responsive Desktop / Tablet / Mobile Web shell in `maud 0.27` + vendored `htmx 4.0` (`fetch()` core, `hx-sse` streaming, morphing swaps, explicit `:inherited` attributes, `htmx:before:request` / `htmx:after:swap` events).
   - Dual views: Editorial Photo Gallery + High-Density Operational Ledger (Files, Home Accounting charts/tables, Bills, Office Connector deliveries, Magic Sort Inbox).
   - Framework-less Vanilla JS Web Components: `<zb-timeline-scrubber>`, `<zb-lightbox>`, `<zb-pin-canvas>`, `<zb-ring-picker>` (6 rings + Timed Expiry + View-As toggle), `<zb-upload-dropzone>`.
   - `zenbeel-rum.js`: Browser OTel RUM recording `session.id`, `documentLoad`, Core Web Vitals (`LCP`, `INP`, `CLS`), JS errors, and injecting `traceparent` into every `htmx:before:request` and `fetch` call.
   - `zenbeel-webmcp.js`: Progressive `document.modelContext.registerTool(...)` integration with `AbortController` cleanup on HTMX swaps + declarative `<form toolname=...>` `event.agentInvoked` JSON submit bridge.
2. Social Layer & SSE Hub:
   - Circle Activity Feeds, threaded comments (supporting narrower-ring private household notes on wider-shared albums), emoji reactions, spatial coordinate pins on photos/PDFs, and Circle/Album Lounge streams streamed live via `axum` SSE (`maud` HTML for Web `hx-sse`, typed JSON for Native Mobile).
3. `zenbeel-syndication`:
   - OpenGraph / Twitter Card / `/oembed` SSR endpoints for `Public` and Timed links (with mandatory GPS stripping).
   - Durable `SocialPublishWorkflow` connectors for YouTube, Instagram, Facebook, LinkedIn, TikTok (`DIRECT_POST` + `MEDIA_UPLOAD` inbox fallback, PNG->JPEG conversion, 5-64MB chunking), Reddit OAuth, and X.
```

---

## Prompt M6: Unified `zenbeel` CLI, `stdio`/HTTP MCP Server, Cloud Importers & Cold Backup

```text
Read @AGENTS.md and @docs/specs/07_MCP_CLI_AND_IMPORTERS.md.

Implement Milestone 6 across `crates/zenbeel-cli`, `crates/zenbeel-mcp`, and `crates/zenbeel-importers` using strict TDD:
1. `zenbeel-cli`:
   - Complete `clap` CLI (`sync --watch`, `sort run/inbox/undo`, `search`, `share set/link/who`, `ledger summary`, `bills upcoming/mark-paid`, `connectors test`, `export tax-pack`, `import`, `backup`, `mcp`) with `--json` output and OTLP trace export.
2. `zenbeel-mcp`:
   - Dual-transport MCP server (`stdio` via `zenbeel mcp` and Streamable HTTP `/mcp` on `zenbeel-server`) enforced by circle-scoped capability tokens (`allowed_rings`, `allow_mutations`, hard block on unconfirmed `Public` promotion).
3. `zenbeel-importers` & Cold Backup:
   - Streaming Google Takeout importer stitching truncated `.supplemental-metadata.json` sidecars and deduplicating via `BLAKE3`.
   - Apple Photos / iCloud importer pairing `HEIC + MOV` Live Photos and `.AAE` non-destructive edits.
   - Android Motion Photo & filename-timestamp recovery importer.
   - Continuous `BLAKE3` bit-rot scrubber workflow + incremental `XChaCha20-Poly1305` encrypted S3/R2/NAS cold backup & restore verified end-to-end.
```
