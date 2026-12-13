# Long-term roadmap

These are future design targets. See the root README and v0.0.1 plan for shipping functionality.

## Why "Zenbeel"?

In Persian, Urdu, Punjabi, and Arabic folklore (*Dastan-e-Amir Hamza*), **Umro Ayyar's Zenbeel** is a pocket-sized woven carry-all unbound by physical space: you can place an entire life's possessions inside it and pull out the exact item you need in an instant.

**Zenbeel** aims to bring file storage, photo libraries, document scanning, household accounting, and private sharing into one self-hosted, auditable platform under permissive open-source licensing.

---

## Planned Capabilities

1. **Unified Content-Addressable Vault & Timeline**
   - `BLAKE3` content-addressable storage (`CAS`) for zero-copy deduplication across photos, videos, Live/Motion Photos, multi-page PDFs, certificates, bills, and arbitrary Drive folders.
   - Sub-10ms typo-tolerant full-text + OCR search powered by embedded pure-Rust **Tantivy** (`zenbeel-search`) and semantic/visual similarity via PostgreSQL **`pgvector`**.
2. **Local AI CLI Multiplexer & Reversible "Magic Sort"**
   - Orchestrates headless local AI CLIs (`agy`, `claude`, `codex`, `gemini`) behind a quota-aware worker pool (`zenbeel-ai-router`) after an instant Rust pre-pass (EXIF, pHash, embedded PDF text, OCR).
   - Auto-classifies school certificates, passports/IDs, monthly utility bills, daily grocery receipts, B2B invoices/POs, and family photo events into a deterministic folder taxonomy with an append-only **1-click Undo move ledger** and **Magic Sort Staging Inbox**.
3. **Home Accounting Ledger & B2B Office Connectors**
   - **Home Accounting (`zenbeel-ledger`):** Receipt OCR auto-extracts merchant, line items, tax buckets, currency, and payment method into household budgets, category rollups, member splits, and 1-click **Fiscal Tax Packs**.
   - **Office Webhooks & API Connectors (`zenbeel-connectors`):** Invoice and Purchase Order OCR triggers durable HMAC-SHA256 webhooks or token-authenticated REST calls (`Bearer`, API Key, OAuth2, Basic) with JSON/multipart PDF payloads to external ERP/accounting systems.
4. **6-Ring Concentric Sharing, Timed Expiry & "Who Can See What"**
   - Six concentric tiers: `Personal` (envelope-encrypted `XChaCha20-Poly1305`) -> `Household` -> `Close Family` -> `Family Friends` -> `Friends` -> `Public`.
   - **Timed Auto-Expiring Shares:** Exact `expires_at`, optional `max_views`, and download locks enforced inline in Rust + PostgreSQL RLS (`expires_at > NOW()`) and cleaned up by durable timers.
   - **Explainable Visibility Inspector & "View-As" Mode:** Audit who can see any file (with automatic outer-ring GPS/EXIF stripping) or preview your entire instance as any specific person or ring.
5. **Private Social Layer & External Social Media Syndication**
   - Chronological circle feeds, threaded comments (with narrower-ring private notes), emoji reactions, spatial coordinate pins on photos/PDFs, and Circle/Album Lounge chat streams over `axum` SSE + `htmx 4.0`.
   - **External Syndication (`zenbeel-syndication`):** Publish to **YouTube, Facebook, Instagram, LinkedIn, TikTok, Reddit, and X** via scheduled OAuth server connectors, 1-tap native iOS/Android OS Share Handoff, or rich OpenGraph/oEmbed timed cards.
6. **Durable Workflows, Bill Reminders & Multi-Channel Notifications**
   - Pure-Rust PostgreSQL durable state machine (`zenbeel-workflow`) managing bill-payment lifecycles (`7d` / `48h` / `Due` / `Overdue`, `Mark Paid`, `Snooze`) and passport/warranty expiry radar.
   - Pluggable notifications (`zenbeel-notify`): iOS APNs, Android FCM/UnifiedPush, Web Push (VAPID), Email (SMTP), and optional **Telegram Bot**, **WhatsApp Cloud API**, and **Slack** connectors.
7. **Rust HARM Web + Pure Native SwiftUI & Jetpack Compose Apps**
   - **Web:** Rust `axum 0.8` + `maud 0.27` + `htmx 4.0` (`fetch()` SSE streaming & morphing swaps) + framework-less Vanilla JS Web Components (zero Node.js runtime).
   - **Mobile & Tablet:** 100% pure native **SwiftUI** (`apps/ios`) and **Kotlin / Jetpack Compose** (`apps/android`) built from scratch with hardware document & tabletop multi-photo scanners (`VisionKit` / `CameraX`), background camera-roll sync, and OS File Provider / `DocumentsProvider` mounts.
8. **First-Class Agent Surfaces (`CLI`, `MCP`, `WebMCP`) & Cloud Importers**
   - Unified `zenbeel` CLI, circle-scoped `stdio` + Streamable HTTP `/mcp` server, and progressive browser `document.modelContext` **WebMCP** tools.
   - Resumable importers for **Google Takeout** (Photos + Drive JSON sidecar stitcher), **Apple Photos / iCloud** (Live Photos + `.AAE`), and **Android / raw folder trees**.
9. **100% OpenTelemetry + End-to-End RUM on ClickStack**
   - Every browser HTMX swap, SwiftUI action, Jetpack Compose screen, CLI run, AI subprocess turn, durable workflow timer, and outbound webhook propagates W3C `traceparent` spans and `rum.sessionId` events into self-hosted **ClickStack** (ClickHouse + OTel Collector + RUM UI).

---

## Planned Architecture

```text
+--------------------+   +-----------------------+   +-----------------------+
| Web (HARM + WC)    |   | iOS / iPadOS Native   |   | Android Phone/Tablet  |
| htmx 4.0 + WebMCP  |   | SwiftUI + VisionKit   |   | Compose + CameraX     |
| Vanilla JS RUM     |   | opentelemetry-swift   |   | opentelemetry-android |
+---------+----------+   +-----------+-----------+   +-----------+-----------+
          | HTML/SSE + JSON          | OpenAPI 3.1 / Chunked     |
          +--------------------------+---------------------------+
                                     | (W3C traceparent)
                                     v
+----------------------------------------------------------------------------+
|                        zenbeel-server (Rust / Axum 0.8)                    |
|  +--------------+ +--------------+ +----------------+ +-----------------+  |
|  | zenbeel-acl  | | zenbeel-web  | | zenbeel-search | | zenbeel-mcp     |  |
|  | 6-Ring + RLS | | Maud + SSE   | | Embedded       | | stdio + /mcp    |  |
|  | Timed Shares | | WebMCP JSON  | | Tantivy        | | Capability Toks |  |
|  +--------------+ +--------------+ +----------------+ +-----------------+  |
|  +------------------+ +----------------+ +-------------------------------+ |
|  | zenbeel-ai-router| | zenbeel-ledger | | zenbeel-workflow & notify     | |
|  | agy/claude/codex | | Home Accounting| | Durable PG Sagas, Reminders   | |
|  | gemini CLI pool  | | & Tax Packs    | | Push/Email/TG/WA/Slack/Hooks  | |
|  +------------------+ +----------------+ +-------------------------------+ |
+---------------------+--------------------+---------------------------------+
                      |                    | OTLP (4317 / 4318)
                      v                    v
      +-------------------------------+  +-----------------------------------+
      | PostgreSQL 17 + RLS + pgvector|  | ClickStack (ClickHouse + OTel +   |
      | + BLAKE3 CAS Blob Store       |  | Browser/Mobile RUM + MCP Debug)   |
      +-------------------------------+  +-----------------------------------+
```

---

## Planned Monorepo Layout

`Cargo.toml`, `crates/`, and `apps/` below describe the intended implementation.
Only the crates listed in the root workspace currently exist; the remainder are future work.

```text
zenbeel/
├── AGENTS.md                        # Mandatory engineering constitution for all AI agents
├── CLAUDE.md                        # Claude Code orchestration & worktree instructions
├── TRADEMARK.md                     # Apache-2.0 Sec. 6 App Store / Play Store brand protection
├── LICENSE-MIT                      # MIT License
├── LICENSE-APACHE                   # Apache License 2.0
├── mise.toml                        # Toolchain pinning (Rust, JDK 21, sqlx) & task runner
├── Cargo.toml                       # Rust workspace manifest
├── design/
│   └── tokens.json                  # Canonical OKLCH + 6-ring design tokens -> CSS/Swift/Kotlin
├── deploy/
│   └── compose.yaml                 # Local dev stack: PostgreSQL 17 (pgvector) + ClickStack
├── crates/
│   ├── xtask/                       # Pure-Rust codegen: tokens, OpenAPI -> Swift/Kotlin, OTel check
│   ├── zenbeel-core/                # Domain value objects, ULIDs, errors, envelope crypto
│   ├── zenbeel-telemetry/           # OTLP spans, metrics, logs, W3C traceparent middleware
│   ├── zenbeel-db/                  # SQLx migrations, RLS session guards, repository traits
│   ├── zenbeel-storage/             # BLAKE3 CAS store, chunked upload, EXIF/GPS scrubbing proxy
│   ├── zenbeel-acl/                 # 6-ring concentric ReBAC, timed expiry, View-As & audit trace
│   ├── zenbeel-search/              # Embedded pure-Rust Tantivy + pgvector hybrid retrieval
│   ├── zenbeel-workflow/            # Durable PostgreSQL execution, timers, human signals
│   ├── zenbeel-ai-router/           # Rust OCR/EXIF pre-pass + agy/claude/codex/gemini CLI pool
│   ├── zenbeel-ledger/              # Home accounting receipts, budgets, splits, Fiscal Tax Packs
│   ├── zenbeel-connectors/          # Invoice/PO outbound HMAC webhooks & token REST connectors
│   ├── zenbeel-syndication/         # YouTube, FB, IG, LinkedIn, TikTok, Reddit, X publishing
│   ├── zenbeel-notify/              # APNs, FCM/UnifiedPush, VAPID, SMTP, Telegram, WhatsApp, Slack
│   ├── zenbeel-importers/           # Google Takeout, Apple Photos/iCloud, Android & folder sagas
│   ├── zenbeel-mcp/                 # Dual-transport MCP server (stdio + Streamable HTTP /mcp)
│   ├── zenbeel-web-ui/              # Fast-compile Maud 0.27 views, HTMX 4.0 partials, static WC/CSS
│   ├── zenbeel-server/              # Axum 0.8 HTTP/SSE/API binary
│   └── zenbeel-cli/                 # Unified `zenbeel` CLI binary
├── apps/
│   ├── ios/                         # Pure native SwiftUI (iPhone & iPad) + VisionKit + FileProvider
│   └── android/                     # Pure native Kotlin / Jetpack Compose + CameraX + DocumentsProvider
└── docs/
    ├── specs/                       # Complete 00-08 architectural & schema specification suite
    └── agent-prompts/               # Copy-paste execution prompts for Claude, Codex, Gemini & agy
```

---

## Getting Started Today

Clone the repository and validate the foundation with Git and Python 3.11+:

```sh
git clone https://github.com/gro-jp/zenbeel.git
cd zenbeel
python3 scripts/check_repository.py
python3 -m unittest discover -s tests -v
```

To inspect the optional local infrastructure configuration, install Docker with
Compose and run `docker compose -f deploy/compose.yaml config --quiet`. To start
it, run `docker compose -f deploy/compose.yaml up -d`; stop it with
`docker compose -f deploy/compose.yaml down`. Development ports bind to localhost,
and the bundled database credentials are for local development only.
