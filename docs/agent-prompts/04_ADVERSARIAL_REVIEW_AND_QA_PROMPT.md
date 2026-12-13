# 04 — Adversarial Security, RLS, Timed-Expiry, License & OTel RUM Audit Prompt

Run this prompt in a **fresh agent context** (ideally a different model family from the authoring agent) before merging any milestone or cutting a release.

```text
Act as an adversarial Principal Systems & Security Auditor reviewing the Zenbeel codebase against @AGENTS.md and @docs/specs/00_MASTER_ARCHITECTURE.md through @docs/specs/08_OTEL_RUM_CLICKSTACK_AND_BUILD_PLAN.md.

Do NOT trust comments or happy-path tests. Audit every crate and mobile module across these 8 mandatory gates and fail the review with exact `file:line` citations and reproduction tests if ANY violation exists:

1. License Purity (`MIT OR Apache-2.0`):
   - Inspect `Cargo.lock`, vendored JS/CSS, SwiftPM `Package.resolved`, and Android Gradle dependencies. Confirm ZERO `AGPL`, `GPL`, `SSPL`, `BUSL`/`BSL`, or proprietary scanner SDK dependencies exist.
2. Zero Node.js & HTMX 4.0 / WebMCP Correctness:
   - Confirm zero `package.json` or SPA framework artifacts exist.
   - Verify `htmx 4.0` syntax (no implicit parent inheritance bugs; colon-separated `htmx:before:request` / `htmx:after:swap` events).
   - Verify `document.modelContext.registerTool` (not deprecated `navigator.modelContext`), `AbortController` cleanup on swap, and absence of `toolautosubmit` on public-promotion or destructive forms.
3. 6-Ring ACL, PostgreSQL RLS & Timed Auto-Expiry Proof:
   - Check every `sqlx` query path to ensure none bypass `ScopedTx` (`app.actor_id` / `app.share_token_hash`).
   - Verify `Personal` ring blobs and connector/notification secrets are `XChaCha20-Poly1305` encrypted on disk—not merely gated by SQL flags.
   - Verify timed shares (`expires_at`) and `max_views` drop access to `404` at `expires_at + 1ms` across REST, Tantivy search, derivatives, OpenGraph cards, and active SSE streams.
4. Byte-Level EXIF / GPS Redaction:
   - Verify outer-ring (`Family Friends`, `Friends`, `Public`) and external social syndication downloads strip GPS IFDs, device serial numbers, and internal comments at the byte level.
5. AI CLI Subprocess & Outbound Connector Hardening:
   - Confirm `zenbeel-ai-router` never exposes live blob directories, DB URLs, or connector secrets to `agy`/`claude`/`codex`/`gemini` subprocesses, and never auto-promotes items to wider privacy rings.
   - Confirm `zenbeel-connectors` blocks SSRF to loopback/cloud-metadata/RFC1918 (unless explicitly opted in), signs payloads with `X-Zenbeel-Signature-256`, and uses integer minor currency units (zero `f32`/`f64` money math in `zenbeel-ledger`).
6. 100% OpenTelemetry + End-to-End RUM Continuity:
   - Trace a request from Web (`zenbeel-rum.js`), iOS (`opentelemetry-swift`), and Android (`opentelemetry-android`) through `axum`, `sqlx`, `tantivy`, `zenbeel-workflow` timer Span Links, `zenbeel-ai-router`, and `zenbeel-connectors`.
   - Confirm zero PII/OCR/secret leakage in span attributes.
7. Reversible Operations & Idempotency:
   - Verify Magic Sort `undo` restores exact paths and rings atomically, and workflow crash-replay never double-posts social media posts or double-charges ledger entries.
8. Test & Lint Execution:
   - Run `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets -- -D warnings`, and `cargo test --workspace`, reporting any gap in boundary test coverage.
```
