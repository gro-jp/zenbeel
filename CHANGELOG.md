# Changelog

User-visible changes are recorded here. Versions follow the sequential counter
described in [the release policy](docs/releases.md); they do not promise semantic
version compatibility.

## Unreleased

## v0.0.12 — 2026-12-18

### Fixed

- Appium acceptance has a 60-minute suite deadline, bounded startup and WebDriverAgent builds, heartbeat output, and separate phase reports for failures, timeouts and cancellation.
- Owned test subprocess groups are terminated and reaped on exit; simulator/emulator cleanup is bounded and backend cleanup still runs if device cleanup fails.
- PR and main CI retain native test logs, screenshots and results before device cleanup. Cleanup diagnostics are uploaded separately, including retained ownership records when cleanup cannot finish.
- Release artifact upgrade verification uses the same bounded cleanup and retains current-run Appium and cleanup evidence before publication.

### Validation and scope

- Real-process regression tests cover failed and stalled suites, SIGTERM cancellation, stubborn descendants, server shutdown and preservation of unrelated processes. Device and fixture tests cover shutdown/delete failures and diagnostic capture failures.
- Existing Rust, HARM, native unit/integration/e2e, Maestro, Appium, Playwright, licensing, installation and signed-artifact upgrade gates remain mandatory.
- No application operation, database schema, encrypted vault or upload-journal format changes. iOS remains a simulator preview.

## v0.0.11 — 2026-12-18

### Added

- Read-only text previews in the HARM web UI, native SwiftUI app and Kotlin/Compose app, with selectable text, current file metadata and explicit Close.
- A capability-advertised preview API for complete UTF-8 originals up to 256 KiB, preserving Unicode and line endings and reporting empty, unsupported, oversized, inaccessible and damaged files.
- Native response validation and older-server guidance, literal browser rendering, and request cancellation with late-response protection when a reader closes.
- Test-first decoding, API, privacy and client contracts; real native integration and reader flows in XCTest/Compose, Maestro, Appium and all three Playwright engines.
- Required preview actions and native-to-server trace correlation with matching route, parent and session.

### Fixed

- Android review and confirmed upload requests share one immutable original, reducing peak memory for two 25 MiB imports while preserving encrypted queue records and retry bytes.

### Scope

- No database schema or encrypted upload-journal change. Preview content stays in memory; encrypted originals, metadata and upload receipts remain unchanged.
- PDF/image rendering, editing and OCR are not included. iOS distribution remains a simulator preview.

## v0.0.10 — 2026-12-18

### Added

- Native upgrade acceptance from pinned v0.0.9 binaries with two encrypted pending uploads, a fresh Appium session, explicit Resume, identical retry requests and receipts, and exact downloaded originals. The v0.0.7 journal migration test remains required.
- A repository command for verifying published Android and iOS simulator upgrades with disposable devices and an isolated server, checksummed artifacts, source provenance, unchanged published Android signatures and retained diagnostic reports.
- GitHub Release now tests both signed mobile artifacts before publication. The publisher rejects missing upgrade evidence or reports for different artifact bytes or source commits before creating a tag.
- Unit regression tests for container relocation, record identity and byte changes, unsafe journal paths, destructive session options, occupied fixture ports, artifact validation and incomplete evidence.

### Fixed

- The standalone installer defaults to the current release instead of v0.0.2. CI checks installer and iOS version alignment with the release counter.
- The isolated upgrade server selects both pinned Cargo and its matching compiler without changing the user's global toolchain settings.
- Native acceptance explicitly preserves app data when attaching Appium. Upgrade comparisons use journal-relative paths so iOS data-container relocation does not falsely report changed ciphertext.
- Appium startup rejects occupied ports before building or attaching to a server; failed acceptance stops only its own server.

### Scope

- Application operations and encrypted queue limits are unchanged. The iOS distribution remains a simulator preview; physical-device distribution requires Apple signing.

## v0.0.9 — 2026-12-16

### Added

- Native multi-file document selection with sequential review, editable names and folders, explicit Save, Skip and Cancel remaining.
- Review later and Continue preserve current edits and the remaining selection while the app stays open, with workspace binding and existing queue limits.
- One-at-a-time bounded reads, explicit read-error retry, capacity handling and preservation of accepted encrypted copies.
- Test-first native batch coverage, real system document-picker flows in Maestro and Appium on both platforms, exact-byte verification and required import telemetry.

### Fixed

- iPhone upload review offers a Done keyboard action and dismisses the keyboard when choosing a folder, keeping review controls accessible.

### Scope

- Select one to five documents; unreviewed selections are temporary and do not survive app closure. Accepted copies retain the existing encrypted recovery and explicit Resume behavior.

## v0.0.8 — 2026-12-15

### Added

- Native Transfers screens with a five-file, 50 MiB encrypted queue, explicit serial Resume, per-file Retry and confirmed Discard; reopening never uploads automatically.
- Immutable originals, workspace binding, capacity and concurrency checks, fail-closed recovery, and in-place reading of the v0.0.7 journal.
- Stable Android preview signing with a pinned repository certificate, private key bootstrap/backup, and verification that signing preserves every tested APK entry.
- Queue TDD, device memory-bound tests, Maestro/Appium batch and restart coverage, and upgrades from pinned v0.0.7 app binaries.
- Required queue telemetry and authenticated metadata inspection without repeated Android file decryption.

### Fixed

- iPhone search dismisses the keyboard so file actions remain accessible below the transfer status.

## v0.0.7 — 2026-12-14

### Added

- One encrypted pending upload per native app, persisted before transmission and recovered after process termination with its original bytes, filename, folder, workspace and UUID.
- Explicit recovery and discard for unavailable keys or damaged records, plus local cleanup retry after a confirmed server save.
- XChaCha20-Poly1305 envelope encryption with Android Keystore and iOS Keychain protection, private atomic file storage, durability barriers and backup exclusion.
- Test-first recovery and encrypted-storage coverage, real device key-store tests, restart flows in Maestro and Appium, and Appium storage/corruption/cleanup failure checks on both platforms.
- Required persistence and recovery telemetry, pinned permissive mobile crypto dependencies, and checks that dependency notices are present in distributed apps.

### Fixed

- Android dependency inventories refresh when runtime dependencies change; Swift unit discovery includes new suites automatically.
- Appium loads the selected platform's driver, and macOS acceptance can provision a separate local PostgreSQL instance.

## v0.0.6 — 2026-12-14

### Added

- Native upload review for imports, photos and completed scans: edit the filename, choose an existing folder and explicitly Save or Cancel.
- Immutable in-memory draft bytes and workspace-bound destinations, with invalid metadata corrected before creating an upload request.
- Android scan rotation in 90-degree steps and page reordering, preserving page identity through preview, removal and PDF export.
- Test-first draft and scan editing coverage, rendered PDF pixel checks, real-picker Appium acceptance and scanner editing through Maestro and Appium.
- Required OpenTelemetry events for upload review and Android scan editing.

### Fixed

- Native fault-injection acceptance confirms the app has loaded the library through the intended proxy before uploading, verifies workspace URL entry, and retains fault evidence for CI diagnosis.

## v0.0.5 — 2026-12-14

### Added

- Native upload states and explicit Retry with immutable in-memory bytes, request IDs and original workspace/folder binding.
- Confirmation before discarding a pending local copy, duplicate-upload guards and a saved receipt independent of library refresh failures.
- Server-capability checks before sending files, receipt validation, and test-first native unit/integration coverage.
- Maestro and Appium fault-injection acceptance on both platforms, verifying one server file after a lost successful response and unchanged retry bytes.
- Required OpenTelemetry upload lifecycle events with no content, names or request IDs in attributes.

### Fixed

- Added an accessible iOS name-clearing control and made rename acceptance verify the complete entered name before saving.
- Native acceptance rejects empty or skipped Appium runs and failed, errored or skipped Maestro reports.

### Scope

- Retained uploads require the app to remain open; no persistent offline queue or background synchronization is included.

## v0.0.4 — 2026-12-14

### Added

- Opt-in upload request IDs and immutable receipts for safe replay after a lost response, concurrent requests or a server restart.
- Actor/ring-scoped receipt storage with forced RLS, an additive automatic migration and non-destructive recovery of interrupted encrypted writes.
- Session capability discovery and test-first coverage of replay conflicts, receipt isolation, ciphertext reuse and subsequent file changes.

### Changed

- Codified short-lived GitHub branches and PRs per milestone, with `main` as the single source of truth and source-branch deletion after merge.

### Scope

- Server retry support is available to API clients that opt in. Native retry controls follow in the next milestone; current native operations remain unchanged.

## v0.0.3 — 2026-12-13

### Added

- Android document scans of up to five pages, thumbnail review, page removal and explicit Save PDF.
- Bounded in-memory scan sessions, sampled camera images, PDF output limits and cancellation cleanup.
- Test-first scan lifecycle and PDF validation, plus real multi-page Maestro and Appium acceptance.

## v0.0.2 — 2026-12-13

### Added

- Native Swift 6 / SwiftUI and Kotlin / Jetpack Compose library clients: folders, notes, file/photo import, filename search, rename/move, download/share, trash and restore.
- VisionKit multi-page PDF capture on supported Apple devices and CameraX one-page PDF capture on Android.
- Metadata-free image export, byte-preserving document export, bounded uploads, local endpoint validation, bounded CSRF refresh and explicit connection errors.
- Native request/action/screen telemetry with W3C parent tracing, session propagation, logs and metrics.
- Required native unit/integration/instrumentation, Maestro and Appium CI on both platforms; isolated devices, databases and OTLP acceptance fixtures.
- Android development APK and universal Intel/Apple Silicon iOS simulator release bundle, runtime license inventory and preserved notices.

### Fixed

- Updated OpenTelemetry to reject oversized incoming baggage before allocating its entries, with a regression test for the request boundary.

### Scope

- Local connected workspace only; Keycloak, offline/background sync, provider mounts, share extensions, OCR and advanced scanner editing remain deferred.
- Development distribution only. No Play Store/TestFlight credentials or production signing are configured. Simulator CI cannot test a physical VisionKit camera.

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
