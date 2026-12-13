# Continuous integration and delivery

## Current status

The `CI` workflow runs automatically for every pull request, for every merge to
`main`, and on manual dispatch. There are no path filters that could leave a
required check pending. It validates the repository foundation now; application
builds and test execution activate as the corresponding implementations arrive.

The required **Merge gate** runs even after failures and cancellations. It
requires repository checks and every applicable test lane to succeed. A skipped
lane is allowed only while its application does not exist. Checks have read-only
repository permissions, use a pinned checkout action, and run on hosted runners.
PR workflows do not receive deployment credentials or publish artifacts/releases.

`main` requires a PR, the successful Merge gate, and an up-to-date branch. The rule
applies to administrators too. Force pushes and branch deletion are disabled.
Squash merges produce linear history. Source branches in this repository are
automatically deleted after merge. There is no direct-push release bot bypass.

## Implemented checks

- Required community files and complete license texts.
- JSON/TOML syntax and dual-license declarations for any workspace crates.
- Release-counter tests, malformed-version rejection, and numeric rollover limits.
- Compose configuration and committed whitespace.
- Rejection of Node application manifests and accidentally tracked local state.

With no `Cargo.toml`, there is no Rust dependency graph for `cargo deny` to check.
The Rust quality lane activates with the workspace and runs `cargo deny check
licenses`, formatting, warning-free Clippy, and generated-contract validation.
Commit `Cargo.lock` when introducing the workspace. The license allowlist in
`deny.toml` includes build and development dependencies.

## Test lane contract

The workflow detects source files and manifests, not just test directory
existence. Adding code makes the applicable lanes mandatory. Missing test
entrypoints fail with an explicit error rather than being treated as passing
tests. There are no placeholder passing application tests in this scaffold.

| Lane | Runner | Command or required harness |
| --- | --- | --- |
| Rust unit | Ubuntu | `cargo test --locked --workspace --lib --bins` |
| Rust integration | Ubuntu | `tests/integration/rust/run.sh` |
| Rust e2e | Ubuntu | `tests/e2e/rust/run.sh` |
| HARM unit | Ubuntu | `cargo test --locked -p zenbeel-web-ui --lib` |
| HARM integration | Ubuntu | `tests/integration/harm/run.sh` |
| HARM e2e | Ubuntu | `tests/e2e/harm/run.sh` |
| Android unit | Ubuntu / JDK 21 | `apps/android/gradlew --no-daemon testDebugUnitTest` |
| Android integration | Ubuntu / emulator | `tests/integration/android/run.sh` |
| Android e2e | Ubuntu / emulator | `tests/e2e/android/run.sh` |
| iOS unit | macOS / Xcode | `tests/unit/ios/run.sh` |
| iOS integration | macOS / simulator | `tests/integration/ios/run.sh` |
| iOS e2e | macOS / simulator | `tests/e2e/ios/run.sh` |
| Maestro / Android | Ubuntu / emulator | `tests/e2e/maestro/android/run.sh` |
| Maestro / iOS | macOS / simulator | `tests/e2e/maestro/ios/run.sh` |
| Appium / Android | Ubuntu / emulator | `tests/e2e/appium/android/run.sh` |
| Appium / iOS | macOS / simulator | `tests/e2e/appium/ios/run.sh` |
| Playwright browser e2e | Ubuntu | `tests/e2e/playwright/run.sh` |

Rust is detected by the root or crate manifests/source. HARM and Playwright
activate for `zenbeel-web-ui` or `zenbeel-server` source/assets. Android activates
for Kotlin, Gradle, or Android manifests under `apps/android`; iOS activates for
Swift or Xcode project files under `apps/ios`. Mobile tooling lanes activate with
their respective native application.

Application implementation PRs must provide these harnesses together with real
tests. Each harness must fail on test failure, missing tools, unavailable test
services, or zero discovered tests; it must not silently skip prerequisites.
It is responsible for provisioning and cleaning up its app, test services,
emulator/simulator, synthetic fixtures, and pinned automation tools.

Rust/HARM integration tests must exercise PostgreSQL RLS, scoped connections,
expiry boundaries, HTTP behavior, and correlated telemetry against the real
services. Use the workspace integration test targets (`cargo test --locked
--workspace --test '*'`) with PostgreSQL/ClickStack readiness checks. Browser
tests must cover HTMX swaps, native Web Components, keyboard access, and the
browser-to-backend trace path in Chromium, Firefox, and WebKit.

Android harnesses use Gradle unit/instrumentation tests and real emulator flows;
iOS harnesses select a shared Xcode scheme and simulator for XCTest/XCUITest.
Maestro and Appium suites must cover native scanning/import/share flows on both
platforms, including privacy and offline/retry boundaries.

Use Python Playwright and the Python Appium client for repository test code.
Appium's server and other automation tools may run in isolated runner tooling
directories; no `package.json`, `node_modules`, or Node-based application build
belongs in this monorepo. Pin tool versions, preserve dependency licenses, and
publish sanitized failure diagnostics when the real suites are introduced.

## Delivery

The separate manual `Release readiness` workflow validates a candidate counter
on `main` with read-only permissions. It does not build, tag, release, or deploy.
See [the release policy](releases.md) for the requirements that future publication
automation must meet, including the protected-main PR rule.
