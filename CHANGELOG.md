# Changelog

User-visible changes are recorded here. Versions follow the sequential counter
described in [the release policy](docs/releases.md); they do not promise semantic
version compatibility.

## Unreleased

## v0.0.1 — 2026-12-13

### Added

- Local Rust/HARM file library: folders, uploads up to 25 MiB, filename search, rename/move, download, trash/restore and persistence.
- Envelope-encrypted originals, BLAKE3 verification, forced PostgreSQL RLS, CSRF and local-only request protections.
- Browser/HTTP/database/storage OpenTelemetry, logs and request metrics in ClickStack.
- Native macOS Intel/Apple Silicon and Linux x64/ARM64 packages with generated configuration and launchd/systemd services.
- Docker and Kubernetes IaC, verified release container archives, persistent volumes and generated secrets.
- Unit/integration/browser/installer/release tests, required GitHub build gates, and automatic publication from tested main.

### Scope

- One local workspace, without authentication. External Keycloak and native mobile clients are deferred.
- Single-level folders and one file per upload. No permanent purge, sharing, OCR, accounting or AI features yet.

### Repository foundation


### Added

- Public monorepo foundation for Zenbeel, including architecture specifications,
  native mobile plans, design tokens, and local infrastructure configuration.
- Complete MIT and Apache-2.0 license texts with an explicit dual-license grant.
- Contribution, conduct, security, support, and trademark guidance.
- Issue forms, a pull request template, code ownership, and repository defaults.
- Automatic PR CI with a required merge gate and test lanes for Rust, HARM,
  Android, iOS, Maestro, Appium, and Playwright.
- Manual release-readiness validation and tested base-100 release sequencing.

### Changed

- Standardized the project name as Zenbeel across documentation and configuration.
- Clarified that application implementation, builds, and release publication are pending.
