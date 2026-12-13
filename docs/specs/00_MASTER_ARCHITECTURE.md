# 00 — Master Architecture, Monorepo & Engineering Baseline

## 1. Product Vision & Scope

**Zenbeel** (`MIT OR Apache-2.0`) is a self-hosted personal and household digital life operating system uniting:
1. **Visual Memory Engine (Google Photos / Immich equivalent):** High-density 120fps timelines, RAW/HEIC/Live Photo/Motion Photo support, tabletop multi-photo scanner splitting, perceptual near-duplicate stacking, and optional offline face clustering.
2. **File & Document Archive (Google Drive / CamScanner equivalent):** Arbitrary hierarchical/tagged folders, versioned content-addressable `BLAKE3` blobs, hardware edge-detecting multi-page PDF scanning, school certificates, passports/IDs, warranties, and contracts.
3. **Local AI CLI Auto-Classifier & Magic Sort:** Rust OCR/EXIF pre-pass feeding a quota-aware pool of headless AI CLIs (`agy`, `claude`, `codex`, `gemini`) with deterministic folder taxonomy routing and an append-only undo ledger.
4. **Home Accounting & B2B Office Connectors:** Automatic receipt extraction into an integrated household accounting & tax-pack ledger (`zenbeel-ledger`), plus invoice/PO extraction routed to external office apps via HMAC webhooks and token-authenticated REST APIs (`zenbeel-connectors`).
5. **6-Ring Concentric Social Platform & External Syndication:** `Personal` (encrypted) -> `Household` -> `Close Family` -> `Family Friends` -> `Friends` -> `Public`, millisecond-exact **Timed Auto-Expiring Shares**, "Who Can See What" explainable matrix, "View-As" mode, item comments/spatial pins/Circle Lounge streams, and 3-path publishing to YouTube, Facebook, Instagram, LinkedIn, TikTok, Reddit, and X.
6. **Durable Workflows & Multi-Channel Alerts:** Pure-Rust PostgreSQL workflow state machine (`zenbeel-workflow`) driving bill payment reminders, ID/warranty expiry alerts, and resumable cloud imports across Push (APNs/FCM/UnifiedPush/VAPID), Email, Telegram, WhatsApp, and Slack.
7. **Triple Agent Interface & Native Clients:** Rust HARM Web (`axum 0.8` + `maud 0.27` + `htmx 4.0` + Vanilla JS Web Components + `document.modelContext` WebMCP), pure native SwiftUI (`apps/ios`), pure native Jetpack Compose (`apps/android`), `zenbeel` CLI, and `stdio`/HTTP MCP server.
8. **100% OpenTelemetry + RUM -> ClickStack:** Universal W3C `traceparent` + `rum.sessionId` instrumentation across every client, server, CLI, AI worker, and webhook.

---

## 2. Crate Dependency DAG (Strict Acyclic Domain Boundaries)

```text
Level 0 (Foundation):
  zenbeel-core          (IDs, ring enums, domain structs, XChaCha20-Poly1305 envelope crypto, errors)
  zenbeel-telemetry     (OTel OTLP init, W3C traceparent codecs, RUM session correlation, redaction)

Level 1 (Data & Storage Abstractions):
  zenbeel-db            (sqlx Postgres pool, RLS GUC transaction guard, migrations, repo impls)
  zenbeel-storage       (BLAKE3 CAS store, chunked upload staging, EXIF/GPS circle redaction stream)
  zenbeel-acl           (6-ring ReBAC evaluator, timed share validation, View-As & provenance trace)
  zenbeel-search        (Embedded pure-Rust Tantivy index + pgvector hybrid ranker + ACL bitmask filter)

Level 2 (Execution & Intelligence Engines):
  zenbeel-workflow      (Durable Postgres state machine, FOR UPDATE SKIP LOCKED leases, LISTEN/NOTIFY, signals)
  zenbeel-notify        (APNs, FCM/UnifiedPush, Web Push VAPID, SMTP, Telegram, WhatsApp, Slack)
  zenbeel-ai-router     (Rust EXIF/PDF/OCR pre-pass + headless agy/claude/codex/gemini pool + Magic Sort)
  zenbeel-ledger        (Home accounting receipt ledger, budgets, household splits, Fiscal Tax Pack)
  zenbeel-connectors    (Invoice/PO outbound HMAC-SHA256 webhooks & token-auth REST connectors)
  zenbeel-syndication   (External social OAuth connectors, media transcode/chunking, OpenGraph/oEmbed)
  zenbeel-importers     (Google Takeout JSON stitcher, Apple Photos/LivePhoto, Android & folder sagas)

Level 3 (Presentation & Protocol Adapters):
  zenbeel-web-ui        (Pure Maud 0.27 HTML views/partials + vendored HTMX 4.0 + Vanilla JS WC/CSS; NO sqlx)
  zenbeel-mcp           (stdio + Streamable HTTP /mcp server with circle-scoped capability tokens)

Level 4 (Binaries & Tooling):
  zenbeel-server        (Axum 0.8 HTTP/SSE/OpenAPI 3.1/WebMCP/Syndication server + optional embedded worker)
  zenbeel-cli           (Unified `zenbeel` terminal CLI)
  xtask                 (Design token compiler, OpenAPI 3.1 -> Swift/Kotlin generator, OTel schema validator)
```

---

## 3. Permissive Dependency Matrix (`cargo deny` Allowlist)

Only `MIT`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `Unicode-3.0`, and `Zlib` licenses are allowed:

| Capability | Selected Crate / Tool | License | Notes |
| :--- | :--- | :--- | :--- |
| Async & HTTP | `tokio 1`, `axum 0.8`, `tower`, `tower-http`, `reqwest` (`rustls-tls`) | `MIT` / `Apache-2.0` | Zero OpenSSL C dependency where avoidable |
| Server HTML | `maud 0.27` | `MIT OR Apache-2.0` | Compile-time type-checked HTML & HTMX 4.0 partials |
| Database & Vectors | `sqlx 0.8` (`postgres`), `pgvector` | `MIT OR Apache-2.0` | Compile-time checked SQL + offline `.sqlx` cache |
| Full-Text Search | `tantivy` | `MIT` | Pure-Rust BM25, fuzzy prefix, facets, CJK/RTL/Latin |
| Content Hashing | `blake3` | `CC0-1.0 OR Apache-2.0` | SIMD-accelerated Merkle tree content addressing |
| Envelope Crypto | `chacha20poly1305`, `argon2`, `hkdf`, `rand`, `zeroize` | `MIT OR Apache-2.0` | `XChaCha20-Poly1305` for `Personal` vault & tokens |
| Image / EXIF / PDF | `image`, `kamadak-exif`, `img_hash`, `lopdf` / `pdf-extract`, `ocrs` (`rten`) | `MIT OR Apache-2.0` | Pure-Rust OCR (`ocrs`), EXIF scrubbing, pHash |
| OpenAPI 3.1 | `utoipa`, `utoipa-axum` | `MIT OR Apache-2.0` | Generates `openapi.json` -> Swift & Kotlin clients |
| Telemetry | `tracing`, `opentelemetry 0.28+`, `tracing-opentelemetry`, `opentelemetry-otlp` | `MIT` / `Apache-2.0` | Direct OTLP gRPC/HTTP to ClickStack |

---

## 4. `cargo xtask` Build & Codegen Pipeline

Running `cargo xtask codegen` performs three deterministic steps:
1. **Token Compilation:** Reads `design/tokens.json` and emits:
   - `crates/zenbeel-web-ui/assets/css/tokens.generated.css` (`:root` and `[data-theme="dark"]` OKLCH variables)
   - `apps/ios/ZenbeelKit/Sources/DesignSystem/Tokens.generated.swift`
   - `apps/android/core/designsystem/src/main/kotlin/org/zenbeel/design/Tokens.generated.kt`
2. **OpenAPI 3.1 Contract & Native Client Sync:** Boots the `utoipa` schema builder in-memory, writes `docs/openapi/zenbeel-v1.openapi.json`, and validates/generates strongly typed Swift (`URLSession` async/await) and Kotlin (`OkHttp` + `kotlinx.serialization`) DTOs.
3. **Telemetry & License Audit:** Verifies every `axum` route handler carries `#[tracing::instrument]` or router trace layer coverage and checks `cargo deny`.
