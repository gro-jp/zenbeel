# 08 — 100% OpenTelemetry + End-to-End RUM on ClickStack & Phased Build Plan

## 1. Observability Mandate: Zero Blind Spots

Every component of **Zenbeel** exports correlated OpenTelemetry **Traces, Logs, Metrics, and Real User Monitoring (RUM) Sessions** into self-hosted **ClickStack** (`clickhouse/clickstack-all-in-one:2.40.0` in local/single-node mode, or separated ClickHouse + ClickStack OTel Collector + ClickStack UI in cluster deployments).

- **ClickStack Ports:**
  - `8080`: ClickStack Web UI (Session Replay/RUM explorer, Service Map, Trace Waterfalls, Log Search, Alerts, and ClickStack's built-in MCP server for AI debugging).
  - `4317`: OTLP gRPC ingestion (`zenbeel-server`, `zenbeel-cli`, background workflow workers).
  - `4318`: OTLP HTTP ingestion (`zenbeel-server` authenticated `/api/v1/rum/v1/{traces,logs}` proxy forwarding Web, iOS, and Android RUM payloads with `transform/session_id` preserved).

---

## 2. Universal Correlation Contract (W3C `traceparent` + `session.id`)

| Plane | SDK / Implementation | Required Resource & Span Attributes | Propagation Mechanism |
| :--- | :--- | :--- | :--- |
| **Web (HARM + WC)** | `zenbeel-rum.js` (Zero-Node vanilla ES module emitting OTLP/JSON to `/api/v1/rum/v1/traces` & `/logs`) | `service.name="zenbeel-web"`, `session.id` (`rum.sessionId`), `browser.url`, Core Web Vitals (`LCP`, `INP`, `CLS`), `htmx.target`, `htmx.trigger`, `webmcp.tool_name` | Hooks `htmx:before:request` & `fetch` wrapper to inject `traceparent` + `baggage: session.id=<id>`; captures `window.onerror` & `unhandledrejection`. |
| **iOS / iPadOS** | `opentelemetry-swift` 3.x (`URLSessionInstrumentation` + `Sessions` + `KSCrash`) | `service.name="zenbeel-ios"`, `session.id`, `device.model.identifier`, `os.version`, `app.screen.name`, `scanner.mode`, `sync.chunk_bytes` | Automatic W3C `traceparent` header on all `URLSession` requests; `forceFlush()` on `didEnterBackground`. |
| **Android** | `opentelemetry-android` (`android-agent` + OkHttp OTel interceptor) | `service.name="zenbeel-android"`, `session.id`, `device.manufacturer`, `os.version`, `app.screen.name`, `anr.detected`, `scanner.quads_found` | Automatic W3C `traceparent` header on all OkHttp API & upload calls; disk-buffered offline span queue. |
| **Rust Server** | `tracing` + `tracing-opentelemetry` + `opentelemetry-otlp` (gRPC `4317`) | `service.name="zenbeel-server"`, `session.id` (extracted from baggage), `zb.actor_id`, `zb.effective_ring`, `db.system="postgresql"`, `tantivy.hits` | Extracts incoming `traceparent`, propagates across `sqlx`, `tantivy`, SSE broadcasts, and outbound connectors. |
| **Durable Workflows** | `zenbeel-workflow` span linker | `zb.workflow.type`, `zb.workflow.id`, `zb.workflow.step`, `zb.workflow.attempt` | Stores `(origin_trace_id, origin_span_id)` in Postgres; attaches OTel **Span Link** on timer/signal wakeup. |
| **Local AI CLIs** | `zenbeel-ai-router` subprocess wrapper | `ai.provider` (`agy`/`claude`/`codex`/`gemini`), `ai.profile_id`, `ai.doc_kind`, `ai.confidence`, `ai.duration_ms`, `ai.exit_code` | Child span of upload/Magic Sort trace; captures stderr diagnostics on failure without logging raw PII text. |
| **Outbound Connectors** | `zenbeel-connectors` `reqwest` middleware | `zb.connector.id`, `zb.connector.transport`, `http.response.status_code`, `zb.idempotency_key` | Injects W3C `traceparent` into outbound office webhook/REST headers for cross-system distributed tracing. |

### Mandatory Telemetry Privacy Redaction
`zenbeel-telemetry` enforces an attribute scrubber before export: **NEVER** put raw OCR text, receipt line descriptions, `Personal` vault filenames, passwords, capability bearer tokens, or exact GPS coordinates into OTel span/log attributes—log only ULIDs (`item_id`), `BLAKE3` prefixes, `item_kind`, `privacy_ring`, byte counts, and timings.

---

## 3. Authenticated Browser & Mobile RUM Proxy (`/api/v1/rum/v1/*`)

Never expose raw ClickStack port `4318` unauthenticated to the public internet. Instead, `zenbeel-server` exposes:
- `POST /api/v1/rum/v1/traces` and `POST /api/v1/rum/v1/logs`
- Validates user session cookie, mobile bearer token, or rate-limited public-share visitor token (`60 req/min` IP token bucket, `256 KiB` max payload), enriches server-verified `client.geo` / `zb.instance_version`, and forwards OTLP payloads over internal network to `http://clickstack:4318/v1/{traces,logs}` with ClickStack's ingestion API key.

---

## 4. Phased 7-Milestone Implementation Plan (TDD Vertical Slices)

### Milestone 1: Workspace Spine, ClickStack OTel/RUM & PostgreSQL RLS Foundation
- Bootstrap Cargo workspace, `mise.toml`, `deploy/compose.yaml` (`pgvector:pg17` + `clickstack-all-in-one:2.40.0`), `crates/xtask` token/OpenAPI codegen, `zenbeel-core` (`XChaCha20-Poly1305` envelope crypto), `zenbeel-telemetry` (OTLP + `/api/v1/rum` proxy), and `zenbeel-db` base migrations + `ScopedTx` RLS harness.
- **Exit Gate:** End-to-end test proving a browser/API request with `traceparent` creates a single trace across `zenbeel-web` -> `axum` -> `sqlx` visible in ClickStack (`http://localhost:8080`).

### Milestone 2: `BLAKE3` CAS Storage, 6-Ring `zenbeel-acl`, Timed Expiry & Tantivy Search
- Implement `zenbeel-storage` (resumable chunked uploads, `Personal` encrypted AEAD streams, EXIF/GPS circle redaction proxy), `zenbeel-acl` (6 rings `Personal..Public`, millisecond-exact `expires_at` & `max_views`, "Who Can See What" audit + "View-As"), and `zenbeel-search` (embedded Tantivy + `pgvector` RRF hybrid search with ACL filter bitmasks).
- **Exit Gate:** 100% boundary test pass across all 6 rings, `expires_at +/- 1ms`, GPS byte stripping verification, and zero-leak search assertions.

### Milestone 3: Durable `zenbeel-workflow` Engine & Multi-Channel `zenbeel-notify`
- Implement PostgreSQL `FOR UPDATE SKIP LOCKED` + `LISTEN/NOTIFY` workflow runner, memoized step/signal journal, OTel Span Links on timer wakeups, `BillPaymentLifecycle`, `DocumentExpiryRadar`, `TimedShareExpiryWorkflow`, and notification adapters (APNs, FCM/UnifiedPush, VAPID Web Push, SMTP, Telegram inline callbacks, WhatsApp Cloud API, Slack Block Kit).
- **Exit Gate:** Simulated crash-recovery workflow test + Telegram/API `signal::mark_paid` integration test.

### Milestone 4: Rust Pre-Pass, Headless AI CLI Router, Home Accounting & Office Connectors
- Build Stage-1 pure-Rust EXIF/PDF/`ocrs` pre-pass, Stage-2 sandboxed quota-aware `agy` / `claude` / `codex` / `gemini` CLI multiplexer, reversible Magic Sort batch/undo ledger, `zenbeel-ledger` (Home Accounting entries, tax buckets, budgets, household splits, Fiscal Tax Pack `.zip`), and `zenbeel-connectors` (Invoice/PO HMAC webhooks & token REST delivery sagas with SSRF guard and 1-click replay).
- **Exit Gate:** Fixture suite classifying sample school certificate, TEPCO utility bill, grocery receipt (-> ledger total & budget alert), and B2B invoice (-> signed mock ERP webhook with `traceparent`).

### Milestone 5: HARM Web (`HTMX 4.0` + `Maud` + Vanilla JS WC), Social Layer, Syndication & WebMCP
- Build `zenbeel-web-ui` (Editorial Gallery + High-Density Ledger views, `<zb-timeline-scrubber>`, `<zb-lightbox>`, `<zb-pin-canvas>`, `<zb-ring-picker>`), 3-layer social feeds/spatial pins/Circle Lounges over `axum` SSE + `htmx 4.0` `hx-sse`, `document.modelContext` WebMCP tools + declarative forms, and `zenbeel-syndication` (OpenGraph/oEmbed + YouTube/FB/IG/LinkedIn/TikTok/Reddit/X publishing sagas).
- **Exit Gate:** Sub-2s `zenbeel-web-ui` incremental build, zero console errors, full Web RUM Core Web Vitals + HTMX swap traces in ClickStack.

### Milestone 6: Unified `zenbeel` CLI, `stdio`/HTTP MCP Server, Cloud Importers & Cold Backup
- Deliver `zenbeel-cli`, circle-scoped `zenbeel-mcp` (`stdio` + `/mcp`), Google Takeout sidecar-stitching importer, Apple Photos/Live Photo importer, Android/folder importer, `BLAKE3` bit-rot scrubber, and encrypted S3/NAS cold backup.
- **Exit Gate:** Golden fixture archive import test (truncated Google Takeout JSON + Live Photo pair) with zero duplicates and 100% capture-date restoration.

### Milestone 7: Pure Native `apps/ios` (SwiftUI) & `apps/android` (Jetpack Compose) Apps
- Build `apps/ios` (SwiftUI iPhone/iPad, `opentelemetry-swift` RUM, `VisionKit` doc + tabletop multi-photo print scanner, `PhotoKit` Live Photo background sync, `NSFileProviderReplicatedExtension`, Inbound/Outbound social Share Extensions).
- Build `apps/android` (Kotlin + Jetpack Compose phone/tablet, `opentelemetry-android` RUM, `CameraX` open-source doc + multi-photo print scanner, `WorkManager` Motion Photo sync, `DocumentsProvider`, social Share Intents).
- **Exit Gate:** End-to-end mobile scan of a receipt and a 4-photo tabletop print -> chunked upload -> AI classification -> Home Accounting entry -> unified mobile-to-Postgres trace visible in ClickStack.
