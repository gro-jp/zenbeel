# AGENTS.md — Zenbeel Engineering Constitution

All autonomous and interactive AI coding agents (`claude`, `codex`, `gemini`, `agy`) operating in this repository MUST enforce every invariant in this file without exception.

---

## 1. Non-Negotiable Architecture & Stack Rules

1. **Dual Permissive Licensing Only (`MIT OR Apache-2.0`):**
   - Every workspace crate, script, mobile module, and asset in this repository is dual-licensed `MIT OR Apache-2.0`.
   - **Dependency Gate:** NEVER introduce any dependency licensed under `GPL`, `LGPL` (statically linked), `AGPL`, `SSPL`, `BUSL`/`BSL`, or proprietary SDK terms. Enforce via `cargo deny check licenses` in every CI/task run.
2. **Zero Node.js / Zero Heavy SPA Frameworks:**
   - Web UI is strictly **Rust HARM** (`htmx 4.0` + `axum 0.8` + `maud 0.27`) enhanced by framework-less **Vanilla JavaScript ES Modules & Web Components** + modern CSS (Container Queries, OKLCH, View Transitions).
   - NEVER add `package.json`, `node_modules`, Webpack, Vite, React, Vue, Tailwind Node PostCSS pipelines, or TypeScript build steps. Vendor static `htmx.min.js` (4.0.x) and write clean browser-native `.js` and `.css` served directly with content-hash immutable caching.
3. **100% Pure Native Mobile & Tablet Apps:**
   - `apps/ios`: Pure native **Swift 6 + SwiftUI** targeting iOS and iPadOS (`VisionKit`, `PhotoKit`, `FileProvider`, `UIActivityViewController`). Zero WebViews, zero React Native, zero Flutter.
   - `apps/android`: Pure native **Kotlin + Jetpack Compose** targeting Android phones and tablets (`CameraX`, pure open-source image quad/de-skew pipeline, `WorkManager`, `DocumentsProvider`, `Intent.ACTION_SEND`). Zero proprietary closed-source scanner SDKs.
4. **100% OpenTelemetry + End-to-End RUM -> ClickStack:**
   - Every HTTP request, HTMX partial swap, SSE stream event, SQL transaction, Tantivy query, durable workflow step/wakeup, headless AI CLI subprocess, outbound office webhook, SwiftUI user action, and Jetpack Compose screen transition MUST emit OpenTelemetry spans/logs/metrics propagating W3C `traceparent` and `rum.sessionId` to ClickStack (`OTLP` ports `4317`/`4318`).
   - An untested or untraced endpoint is considered incomplete and failing review.
5. **Defense-in-Depth Data Security:**
   - Every PostgreSQL tenant/user query MUST execute inside a scoped connection/transaction wrapper setting `SET LOCAL app.actor_id = ...` and `SET LOCAL app.verified_rings = ...` with PostgreSQL Row-Level Security (`FORCE ROW LEVEL SECURITY`) active on every domain table.
   - Timed shares MUST enforce `expires_at IS NULL OR expires_at > NOW()` inline in both `zenbeel-acl` and PostgreSQL RLS policies.
   - `Personal` ring blobs and outbound connector credentials/tokens MUST be envelope-encrypted at rest with `XChaCha20-Poly1305` using per-record DEKs wrapped by a master KEK.

---

## 2. HTMX 4.0 & WebMCP 2026 Specific Rules

- **HTMX 4.0 Breaking Differences (Do NOT Write Legacy HTMX 1.x/2.x Syntax):**
  - Attributes in `htmx 4.0` do **NOT** inherit automatically from parent to child. When inheritance is desired (e.g., `hx-target` or `hx-indicator` on a container), explicitly write `hx-target:inherited="#main"` or `hx-swap:inherited="morph"`.
  - Lifecycle events in `htmx 4.0` use colon-separated `htmx:phase:action` naming: always bind `htmx:before:request`, `htmx:after:request`, `htmx:after:swap` (NOT legacy `htmx:configRequest` or `htmx:beforeRequest`).
  - Use `htmx 4.0` `fetch()`-backed SSE streaming (`hx-sse`) and morphing swaps (`hx-swap="morph"`) to preserve Web Component focus and scroll state.
- **WebMCP (`document.modelContext`):**
  - Always feature-detect `if ('modelContext' in document && document.modelContext)` (NEVER use deprecated `navigator.modelContext`).
  - Pass an `AbortController` `signal` when calling `document.modelContext.registerTool(...)` so tools scoped to an HTMX partial view unregister cleanly on swap.
  - On declarative `<form toolname="..." tooldescription="...">` elements: omit `toolautosubmit` on consequential actions (e.g., making an item `Public`, deleting items, firing external webhooks) so a human confirms submission. Where `toolautosubmit` is enabled for safe actions, intercept `submit` when `event.agentInvoked === true`, call `event.preventDefault()`, and pass a JSON `fetch()` promise to `event.respondWith(...)`.

---

## 3. Strict Test-Driven Development (TDD) & Quality Gates

1. **Red -> Green -> Refactor:**
   - Write failing unit/integration tests BEFORE implementing domain, ACL, parser, or API handler logic.
   - Boundary & negative tests are mandatory for:
     - All 6 concentric rings (`Personal`, `Household`, `Close Family`, `Family Friends`, `Friends`, `Public`)
     - Millisecond boundary of `expires_at` (`NOW() - 1ms` vs `NOW() + 1ms`) and `max_views` exhaustion
     - EXIF/GPS byte-level stripping on outer rings (`Family Friends`, `Friends`, `Public`) and external social exports
     - Reversible Magic Sort undo ledger integrity
     - Idempotent retry & HMAC signature generation on invoice/PO webhooks
2. **Zero Warnings & Zero Ad-Hoc Band-Aids:**
   - `cargo clippy --workspace --all-targets -- -D warnings` must pass cleanly.
   - `cargo fmt --all -- --check` must pass cleanly.
   - Database migrations must be strictly forward-and-backward compatible (expand-contract pattern; never drop/rename live columns destructively without migration phase gates).
3. **Domain-Driven Design Crate Boundaries:**
   - Keep `zenbeel-web-ui` (`maud` templates) free of `sqlx` or `tantivy` dependencies so UI changes compile in `< 2s`.
   - Domain crates (`zenbeel-acl`, `zenbeel-ledger`, `zenbeel-workflow`) depend only on `zenbeel-core` and `zenbeel-telemetry`, exposing clean async traits implemented in `zenbeel-db`.

---

## 4. Community Workflow, CI, and Releases

1. **Protected `main`:** Every change, including maintainer and automation changes,
   MUST go through a pull request. No direct or force pushes to `main`, no branch
   deletion, and no release-bot bypass. The rule applies to administrators.
2. **Required CI:** Every PR starts CI automatically. The `Merge gate` must pass
   with an up-to-date branch before a squash merge. Source branches in this
   repository are deleted automatically after merge.
   `main` is the single source of truth. Use a short-lived GitHub branch and PR
   for one focused milestone; do not accumulate work on long-running feature,
   integration, or release branches. Merge and delete the source branch, then
   synchronize local `main` before creating the next milestone's branch.
3. **Monorepo test coverage:** Unit, integration, and e2e lanes cover Rust, HARM,
   Kotlin/Android, and Swift/iOS. Native mobile flows also run through Maestro
   and Appium on both platforms; browser flows run through Playwright.
   [docs/ci.md](docs/ci.md) defines the mandatory harnesses. Once a component has
   source code, missing tests or infrastructure MUST fail its lane.
4. **Scaffold phase:** Until application manifests/source exist, CI validates
   repository automation and documents application lanes as skipped. Do not
   claim unimplemented application tests passed. Cargo quality/license checks
   activate with the Rust workspace; actual builds and publication are deferred.
5. **Counter releases:** Use sequential base-100 tags from `v0.0.1` through
   `v99.99.99`: `v0.0.99` advances to `v0.1.0`, and `v0.99.99` to `v1.0.0`.
   Do not use SemVer bump rules or rewrite published tags. Follow
   [docs/releases.md](docs/releases.md).
6. **Account isolation:** This repository belongs to `gro-jp`. Configure author
   identity and authentication locally; never switch or edit the user's global
   work-account defaults while maintaining this repository.
