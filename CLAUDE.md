# CLAUDE.md — Claude Code & Multi-Agent Execution Guide

Read `@AGENTS.md` first. It defines mandatory architectural, licensing, security, HTMX 4.0, WebMCP, and OpenTelemetry RUM invariants.

## Specification Lookup Map

Before modifying or creating any crate or mobile module, read its authoritative specification:
- Workspace, DDD boundaries, licensing & xtask: `@docs/specs/00_MASTER_ARCHITECTURE.md`
- PostgreSQL + RLS DDL, BLAKE3 CAS, Tantivy & pgvector: `@docs/specs/01_DATA_STORAGE_AND_SEARCH.md`
- Headless AI CLI router (`agy`/`claude`/`codex`/`gemini`), OCR, Home Accounting & Office Webhooks/APIs: `@docs/specs/02_AI_OCR_ACCOUNTING_AND_CONNECTORS.md`
- 6-Ring ACL, Timed Auto-Expiry, GPS Redaction & Social Syndication (YT/FB/IG/LI/TikTok/Reddit/X): `@docs/specs/03_ACL_TIMED_SHARING_AND_SYNDICATION.md`
- Durable Postgres Workflows, Bill/Expiry Reminders & Multi-Channel Notify (Push/Email/TG/WA/Slack): `@docs/specs/04_WORKFLOWS_REMINDERS_AND_NOTIFY.md`
- Rust HARM (`axum 0.8` + `maud 0.27` + `htmx 4.0`), Vanilla JS Web Components, Social UI & WebMCP: `@docs/specs/05_HARM_WEB_SOCIAL_AND_WEBMCP.md`
- Native iOS SwiftUI (`apps/ios`) & Android Jetpack Compose (`apps/android`) + Scanners: `@docs/specs/06_NATIVE_MOBILE_AND_SCANNER.md`
- Unified `zenbeel` CLI, `stdio`/HTTP MCP Server, Google/Apple/Android Importers & Backups: `@docs/specs/07_MCP_CLI_AND_IMPORTERS.md`
- End-to-End OTel + RUM -> ClickStack & 7-Milestone Build Plan: `@docs/specs/08_OTEL_RUM_CLICKSTACK_AND_BUILD_PLAN.md`

## Mandatory Pre-Commit Verification Checklist

During the documentation/scaffold phase, run `python3 scripts/check_repository.py`,
`python3 -m unittest discover -s tests -v`, and the checks in `CONTRIBUTING.md`.
Application suites are not runnable until their source and manifests exist.

Once the Rust workspace exists, run before marking any task complete:
1. `cargo fmt --all -- --check`
2. `cargo clippy --workspace --all-targets -- -D warnings`
3. `cargo test --workspace`
4. `cargo xtask codegen --check` (verifies `design/tokens.json` and OpenAPI 3.1 Swift/Kotlin client sync)
5. Verify OTLP span export against local ClickStack (`http://localhost:8080`) for any new route, UI action, or background workflow.
6. `cargo deny check licenses`

All changes go through a PR into protected `main` with the required `Merge gate`
passing. Delete the source branch after merge. Follow `docs/ci.md` for the native,
browser, and mobile automation lanes and `docs/releases.md` for counter versioning.
