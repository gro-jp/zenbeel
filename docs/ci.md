# Continuous integration and delivery

## Current status

The `CI` workflow runs automatically for every pull request, for every merge to
`main`, and on manual dispatch. There are no path filters that could leave a
required check pending. It builds and tests the implemented Rust/HARM application, all four native release targets, and Docker/Kubernetes deployments. Both native mobile applications run mandatory unit/integration/device suites, including Maestro and Appium.

The required **Merge gate** runs even after failures and cancellations. It
requires repository checks and every applicable test lane to succeed. A skipped
lane is allowed only while its application does not exist. Checks have read-only
repository permissions, use a pinned checkout action, and run on hosted runners.
PR workflows do not receive deployment credentials or publish artifacts/releases.

The complete iOS lane runs on `macos-15-intel` with pinned Xcode 26.1, supported by
the [hosted image](https://github.com/actions/runner-images/blob/main/images/macos/macos-15-Readme.md).
It builds the simulator bundle for both `arm64` and `x86_64` and runs every native,
Maestro and Appium check. The Apple Silicon server package still builds and tests
on an ARM macOS runner. This keeps all platforms mandatory while reducing demand
on the capacity-constrained hosted ARM pool.

Before boot, CI explicitly prepares the selected iOS 18.5 runtime's dyld cache.
It then requires complete simulator boot readiness before any native suite starts.
This separates first-use runtime preparation from the device boot deadline; see
[Apple's simulator cache guidance](https://developer.apple.com/documentation/xcode-release-notes/xcode-26_4-release-notes).

The iOS database fixture uses a checksum-pinned PostgreSQL 17.12 source build,
cached by runner architecture and provisioning script. It preserves the upstream
license and installs into the runner's temporary directory. The loopback-only
fixture uses libc locales and trust authentication, with optional ICU, Readline,
SSL and compression dependencies disabled. This avoids Homebrew's dependency
source builds on Intel runners. Linux deployment gates continue to exercise the
shipped database/container configuration.
The tool cache is saved after real API integration passes, so a later device
failure does not require rebuilding the validated database tools.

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

Android compile/lint warnings are errors. Dependency version freshness is handled through weekly Dependabot PRs instead of a remote latest-version lookup during lint; committed lockfiles and the runtime license gate remain required.

Android SDK provisioning retries only the SDK manager's recognized corrupt ZIP
download error, at most three times within the original 15-minute install budget.
Each attempt retains its output. Other errors fail immediately, and exhaustion
still fails the lane before any emulator tests run. This handles the
[reported intermittent archive failure](https://github.com/ReactiveCircus/android-emulator-runner/issues/496)
without retrying application tests or deleting shared SDK state.

The Rust quality lane runs the mandatory dependency license gate, formatting, warning-free Clippy and generated design-token checks. Unit/integration tests are written before implementation; acceptance tests exercise real browsers, services and encrypted files. No line-coverage percentage is claimed.

## Test lane contract

The workflow detects source files and manifests, not just test directory
existence. Adding code makes the applicable lanes mandatory. Missing test
entrypoints fail with an explicit error rather than being treated as passing
tests. There are no placeholder passing application tests in the pipeline.

| Lane | Runner | Command or required harness |
| --- | --- | --- |
| Rust unit | Ubuntu | `cargo test --locked --workspace --lib --bins` |
| Rust integration | Ubuntu | `tests/integration/rust/run.sh` |
| Rust e2e | Ubuntu | `tests/e2e/rust/run.sh` |
| HARM unit | Ubuntu | `cargo test --locked -p zenbeel-web-ui --lib` |
| HARM integration | Ubuntu | `tests/integration/harm/run.sh` |
| HARM e2e | Ubuntu | `tests/e2e/harm/run.sh` |
| Android unit | Ubuntu / JDK 17 | `apps/android/gradlew --no-daemon :core:test` |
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
XCTest waits for controls to be enabled and hittable before tapping, and for
the keyboard before typing into a field. Every entered filename, note and
workspace address is read back exactly within the same 30-second UI deadline
before the next action. Hosted XCTest snapshots can still contain a partial value
after the full value is visible, so a fresh read must fit within the deadline.
These waits preserve single Save, Retry and Resume actions; missing editors,
missing keyboards and incomplete text still fail the lane.
Maestro and Appium exercise the native library and system picker/share surfaces on both
platforms. Both also run a lost-upload-response flow through an isolated HTTP proxy,
terminate and reopen the app, then verify explicit unchanged retries, the original
receipt, one server file and exact downloaded bytes. Appium also verifies encrypted
record corruption, unwritable storage before transmission, cleanup failure after
a confirmed save, discard without server deletion, workspace locking and failed
refreshes. Persistence, recovery and cleanup actions must reach the recording OTLP
receiver. Native key-store tests verify that recovery never replaces a missing key.
Queue acceptance also exercises capacity, individual discard, ordered Resume and an in-place upgrade from pinned v0.0.7 binaries. Android upgrade tests re-sign the old payload with the disposable CI debug key; PR jobs never receive the release signer. Queue actions must reach OTLP.
An additional pinned v0.0.9 baseline retains two encrypted uploads before an
upgrade. A new Appium session must preserve both records without transmitting;
explicit Resume must retry the first request unchanged, save each original once
and empty the queue. Record comparisons use journal-relative identities because
iOS can relocate its container during installation. Both drivers explicitly set
`noReset: true` and `fullReset: false`. Each native lane retains an
`appium-<platform>-upgrade-v009.json` report with ciphertext fingerprints,
synthetic receipts and original-file digests. Published APK signatures are checked
separately by the [release verification command](native-upgrades.md).
Both Maestro and Appium select several documents through each platform's real
system picker, then Save, Skip and Cancel remaining and verify the exact saved
bytes. Appium additionally verifies paused edits, workspace locking and oversized
source retry. Fixture files live only in the selected disposable device's local
provider. All import actions must reach OTLP; missing events fail the native lane.
All four Maestro flows share a 120-second initial launch wait for the enabled
workspace tab. A hosted iOS startup query exceeded the former 30-second deadline
and returned after 50 seconds; its failure snapshot already contained the enabled
tab. Routine control waits use a 30-second deadline; transfer and recovery phases
use the shared deadline described below. Appium uses its 35-second UI wait.
Visible status text alone does not
mean the following action is enabled. Each iOS system-picker presentation has a
300-second readiness deadline: hosted simulator logs recorded Apple's document
service starting 154 seconds after the first tap, and a later local presentation's
first query returned after 54 seconds with Browse enabled. The library flow
requires the enabled Cancel button; import requires enabled Browse before
navigation. A blank picker still fails the lane.
Transfer completion and the enabled controls that follow it share a 120-second
deadline for the native 90-second resource timeout, telemetry and rendering.
The same budget covers status and enabled controls after recovery relaunches.
[Maestro 2.13 measures these deadlines from the last interaction](https://github.com/mobile-dev-inc/Maestro/blob/cli-2.13.0/maestro-orchestra/src/main/java/maestro/orchestra/Orchestra.kt),
deducting time spent in earlier assertions. A hosted recovery status check took
27.6 seconds, leaving only 2.4 seconds for the former 30-second control check.
Consecutive checks therefore use the same deadline; each remains required.
The fault proxy preserves request/response timings and synthetic receipts on
both success and failure, excluding request headers and original bodies.
Maestro reads back each note fixture before Save. Bounded retries apply only to
text entry; Save and transfer assertions each run once. Download mismatches
include the received byte count and a bounded preview of the synthetic fixture.
The iOS job has a 150-minute budget for the serial universal build, XCTest,
four Maestro flows and Appium, including both released upgrade baselines and a
second driver session. The v0.0.9 main lane took approximately 114 minutes before
this additional coverage. Individual network deadlines and test assertions still
apply; a larger job budget does not retry or omit failed cases.
Appium retains diagnostics per test, including setup failures. Picker failures
capture the screen and accessibility tree before their fixture files are removed.
Import-progress text is read inside the bounded wait so a SwiftUI label replaced
after source loading is looked up again before its expected value is asserted.
The iOS Appium entrypoint builds the installed WebDriverAgent before creating a
session, then uses its prebuilt runner. Cold compilation has exhausted the
600-second session request window on hosted simulators. The separate build has
a 20-minute deadline and requires both the runner and test metadata; build errors
and missing products fail acceptance. Its build log is retained with native results.
Android automation APK installation has a 180-second bound, matching preview APK
installation. A fresh-emulator release check exhausted the driver's default
20-second installation deadline before any test could start. Driver launch retains
its separate 180-second bound; a failed installation still fails the lane.
After an in-place iOS installation, activation waits within the existing UI
deadline for SpringBoard's explicit installing/uninstalling or preflight Busy
response for `org.zenbeel.app`. Other launch failures still fail immediately.
The Swift license gate checks pinned source, crypto binary hashes and notices in
the built app; packaging checks dependency notices in both native artifacts.
Native tests verify image privacy and generated scan PDFs. Physical iOS
camera capture requires supported hardware; simulator CI does not claim that coverage.
Read-only text previews are exercised by native unit/integration tests, XCTest/Compose,
Maestro and Appium on both platforms, and Playwright in all three browser engines.
Acceptance includes exact Unicode, empty files, unsupported binary data, the 256 KiB
limit, literal rendering and closing. Native OTLP evidence must include preview
open/close/failure actions and a preview screen, plus a preview request linked to
its server span with the same route and session. Server tests additionally cover
RLS isolation, Trash, damaged originals and unchanged downloads.

See [mobile setup and scope](mobile.md).

Use Python Playwright and the Python Appium client for repository test code.
Appium's server and other automation tools may run in isolated runner tooling
directories; no `package.json`, `node_modules`, or Node-based application build
belongs in this monorepo. Pin tool versions, preserve dependency licenses, and
publish sanitized failure diagnostics when the real suites are introduced.

## Delivery

The `Package` matrix builds macOS Intel/Apple Silicon and Linux x64/ARM64 archives. Linux jobs build and test container images; the x64 job creates a kind cluster and runs browser acceptance against the shipped Kubernetes IaC. These jobs are required by **Merge gate**. PR jobs only upload temporary CI artifacts.

A successful CI run for a push to `main` triggers `Release`. That workflow checks out the exact tested SHA, verifies each bundle's provenance and the complete platform set, signs the tested Android APK with the pinned preview certificate while proving every ZIP payload unchanged, creates checksums and an annotated sequential tag, uploads a draft release, then publishes it. Published tags/assets are never overwritten. No release job writes to `main`. See [release policy](releases.md).

GitHub settings are declared in `deploy/github/repository.json`. Run `python3 scripts/github_settings.py` using the authenticated `gro-jp` account to apply them. The script selects that token for its child process without switching the active GitHub account or changing global Git configuration.
## Native failure diagnostics

Appium runs write server and suite logs plus JSON phase reports under
`artifacts/mobile`. Reports distinguish passed, failed, timed out and cancelled
phases, record elapsed time and cleanup status, and omit command arguments and
environment values. WebDriverAgent builds have a 20-minute deadline, Appium
startup one minute, and acceptance suites 60 minutes. Long phases print a
heartbeat every 30 seconds. A best-effort screenshot targets only the selected
simulator or emulator and has a 15-second deadline.

The supervisor creates a separate process group for each command. On success,
failure, timeout or SIGINT/SIGTERM it stops that group, allows five seconds for
termination, then kills remaining group members and reaps its child. It never
uses global process or simulator resets. Services that daemonize into a new
session are handled by their owned fixture cleanup, not by the command group.

Both native CI jobs upload `native-test-results-android` / `native-test-results-ios`
before stopping their fixtures, even on failure. Device cleanup has a 150-second
outer deadline and backend cleanup a separate 90-second deadline; the backend is
attempted even when the device fails. The outer device command gets 15 seconds
to finish its nested command cleanup before forced termination. Simulator shutdown/deletion and emulator
shutdown each have a 60-second command deadline. A failed cleanup retains its
device ownership record and fails the job. `native-cleanup-android` /
`native-cleanup-ios` hold cleanup phase reports and device command logs. These
artifacts are retained for seven days; they do not include backend environment
files or credentials.

Release upgrade jobs retain current-run Appium evidence and inner cleanup
diagnostics in `release-upgrade-<platform>`, then a separate
`upgrade-cleanup-<platform>` artifact after final fixture cleanup, for 30 days.
Publication still requires both native upgrade checks. Read the phase report and
matching log to distinguish a failed assertion, timeout and cleanup failure;
rerunning a failed lane is not evidence that the original failure was diagnosed.
Force-killing a runner or losing the runner can prevent final reports or uploads.
