<!-- SPDX-License-Identifier: MIT OR Apache-2.0 -->
# Native mobile preview

Zenbeel includes Swift 6 / SwiftUI for iPhone and iPad, and Kotlin / Jetpack Compose for Android phones and tablets. The v0.0.12 apps include [read-only text previews](text-previews.md), with selectable UTF-8 originals up to 256 KiB and clear handling for unsupported files. Repeatable [upgrade verification](native-upgrades.md) remains required. Both apps support [multi-file imports](batch-import.md) with sequential review, backed by the bounded [transfer queue](upload-queue.md) and encrypted recovery, alongside upload review, Android scan editing and explicit Retry using the [server upload contract](upload-retries.md). Both apps talk to the same local Rust workspace API. There are no WebViews, cross-platform UI runtimes, or proprietary scanner libraries.

## Available operations

Browse and search filenames, create a single-level folder or text note, import one to five documents or a photo, rename, move, download/share a copy, move to Trash, and restore. Files are limited to 25 MiB. iOS uses the system document/photo pickers, VisionKit document scanning and the system share sheet. Android uses the system document/photo pickers, CameraX capture of up to five pages into one PDF, and the Android share chooser. Image copies shared outside the app are re-encoded without EXIF/GPS metadata; original files remain encrypted on the server.

Imports, photos and completed scans open **Review upload** before sending any file bytes. Edit the filename and choose **All files** or an existing folder, then choose **Save**. Invalid names leave the source available for correction. **Cancel** discards the local draft without uploading it. The draft and its destination choices belong to the workspace where the source was selected; changing workspaces stays disabled while reviewing.

**Import files** selects one to five documents for individual review. **Skip** leaves the current document out; **Cancel remaining** drops the unfinished selection without removing accepted transfers. **Review later** retains the current name, folder and remaining selection while the app stays open; the banner’s **Continue** returns to the same review. Read and capacity errors keep the selection available for an explicit decision. Unreviewed selections do not survive app closure. See the [import guide](batch-import.md).

After **Save**, each request is encrypted and durably stored before sending file bytes. The queue holds up to five pending files and 50 MiB total, with a 25 MiB limit per file. Save attempts a file immediately when the queue is empty; otherwise it adds a **Queued** file without retrying earlier requests. Notes can be queued offline. Imports still require review and explicit Save. Browsing the server requires a connection.

Open **Transfers** to see queued, uploading, unconfirmed and saved requests. **Resume transfers** sends one file at a time in queue order and stops at the first uncertain result or unresolved cleanup. Select a row to **Retry** or discard just that copy. Retry preserves its bytes, filename, folder and request ID, so an already saved request does not create a duplicate. Changing workspaces stays disabled until every pending copy is resolved. Adding files stays available while capacity remains, unless recovery, local saving or cleanup needs attention.

Reopening restores the original workspace and copies, then waits for explicit Retry or Resume. It never uploads automatically. If local saving fails, no upload is sent: keep the app open, correct storage access and retry. Corruption or an unavailable device key shows **Upload recovery unavailable** and preserves the record for **Retry recovery** or explicit discard. Unsaved drafts and unfinished scanner pages remain in memory.

**Discard local copy** asks for confirmation and removes only the retained request. It does not delete a server file. Once a receipt is confirmed, **Saved** remains visible even if refreshing the list or removing the local copy fails. **Remove local copy** retries cleanup without another upload. If cleanup has not finished when the app closes, reopening may ask Retry to verify the original receipt. A rename, move or Trash action performed elsewhere is not undone by Retry. See [storage, encryption and recovery limits](upload-recovery.md).

Uploads require server v0.0.4 or later with the advertised retry capability. Use the matching current server release for complete native action telemetry, including queue, persistence, recovery, review and scan editing. Older servers without retry support receive no file bytes from these clients; upgrade the server and choose Retry. Other mutations are not automatically retried after an uncertain result. Background sync, resumable uploads, offline caches, FileProvider/DocumentsProvider mounts, incoming share extensions, Android quad detection/de-skew, OCR and advanced scanner editing remain future work. VisionKit camera capture needs supported physical Apple hardware; simulator CI tests multi-page PDF assembly and image privacy, but cannot exercise the physical camera.

Android scans stay in memory. Tap a thumbnail to review it, rotate it clockwise by 90 degrees, move it earlier or later, or remove it. Thumbnails, the full preview and exported PDF follow the same rotation and order. **Save PDF** builds the document and opens **Review upload**; the file is sent only after the final **Save**. Cancelling or leaving the scanner discards the pending scan without uploading. Images are sampled to at most 1600 pixels on either edge, and the PDF must fit the existing 25 MiB upload limit. There is no draft recovery after the app closes.

## Run Android

Install the Android SDK platform tools and start the local Zenbeel server. Download `zenbeel-v0.0.12-android-debug.apk` from the release, verify it against `SHA256SUMS`, then run:

```sh
adb install -r zenbeel-v0.0.12-android-debug.apk
adb reverse tcp:7140 tcp:7140
adb shell am start -n org.zenbeel.app/.MainActivity
```

Select a device explicitly with `adb -s SERIAL` when more than one is attached. The default workspace is `http://127.0.0.1:7140`. USB debugging is required for a physical Android device. Starting with v0.0.8, Android previews use a stable repository certificate. Verify its fingerprint using the [signing guide](android-signing.md); subsequent previews can update in place with `adb install -r`. These remain development previews, not Play Store packages.

The v0.0.7 and earlier APKs used disposable CI keys. Android may reject their first update with a certificate mismatch. Finish pending uploads in the old app before choosing to uninstall it: uninstalling clears local app data and keys and can permanently lose an unsent file. Server files are unaffected. CI tests data-preserving v0.0.7 upgrades with a shared disposable test certificate; it does not claim the old published certificate matches the stable signer.

## Run iOS

The release contains `zenbeel-v0.0.12-ios-simulator.tar.gz`, built for both Intel and Apple Silicon simulators. Extract it and use a booted simulator in Xcode:

```sh
xcrun simctl install booted zenbeel-v0.0.12-ios-simulator/Zenbeel.app
xcrun simctl launch booted org.zenbeel.app --workspace http://127.0.0.1:7140
```

The simulator reaches the server on the same Mac through loopback. This archive cannot be installed on a physical iPhone/iPad. A device build requires your own Apple signing team in Xcode and a secure local tunnel; no Apple account or signing identity is configured by repository automation. App Store/TestFlight distribution is not part of this preview.

Authentication is deferred to external Keycloak. The clients accept only loopback HTTP endpoints and do not follow redirects, so an unauthenticated workspace is not accidentally sent to an arbitrary remote server. All users who can reach that workspace have access to its files.

## Build

Android requires JDK 17, Android SDK 35, and its platform/build tools. The checked-in Gradle wrapper pins Gradle and verifies its distribution checksum. Dependency versions are locked.

Central dependencies resolve through [Google's public Maven Central mirror](https://docs.cloud.google.com/docs/buildpacks/java#google_cloud_hosted_maven_central_mirror), with canonical repositories as fallbacks. Runtime licenses and bundled notice hashes are checked against the committed inventory. CI saves validated dependencies and automation tools before device acceptance runs.

API 35 is the preview's tested target, not a claim of current Play Store eligibility. Lint treats warnings as errors; only remote dependency freshness and the latest-target advisory are excluded. API compatibility, permissions, security and expired-target checks remain enabled. SDK and dependency upgrades go through reviewed compatibility runs.

```sh
cd apps/android
./gradlew --no-daemon :core:test :app:assembleDebug :app:assembleDebugAndroidTest :app:lintDebug :app:exportRuntimeDependencies
cd ../..
python3 scripts/mobile/licenses.py --check
```

For iOS use Xcode 26.1 and its simulator SDK. The generated Xcode project and shared scheme are committed. If `project.yml` changes, regenerate with XcodeGen 2.46.0 and commit the result.

```sh
swift test --package-path apps/ios/ZenbeelKit --skip LibraryIntegrationTests
python3 scripts/mobile/ios_licenses.py
xcodebuild -project apps/ios/Zenbeel.xcodeproj -scheme Zenbeel \
  -sdk iphonesimulator -destination 'generic/platform=iOS Simulator' \
  -derivedDataPath artifacts/ios CODE_SIGN_IDENTITY=- \
  ONLY_ACTIVE_ARCH=NO ARCHS="arm64 x86_64" build-for-testing
```

## Automated device acceptance

Every PR runs native unit tests, real-server integration tests, XCTest/Compose instrumentation, Maestro **and** Appium for **both** platforms. Missing infrastructure, skipped instrumentation cases, and zero discovered tests fail the gate. The GitHub workflow provisions its PostgreSQL database, Rust process, recording OTLP receiver and disposable devices, and cleans up only what it owns. Linux deployment/browser lanes independently verify real ClickStack ingestion.

The native clients propagate `traceparent` and `rum.sessionId`. The acceptance gate requires linked native/request spans, screen/action spans, logs and metrics in actual server OTLP exports, including Transfers navigation, queueing, selection, Resume, persistence, recovery, recovery failure, recovery retry, cleanup, upload review, destination selection, cancellation, start, failure, retry, save, discard and dismiss, plus Android scan rotation and reordering. Filenames, note contents, request IDs and document bytes are excluded from telemetry attributes.

Maestro and Appium exercise multi-file selection through the real Android and iOS document pickers, checking Save, Skip, Cancel remaining and exact downloaded originals. Appium also checks paused edits, workspace locking and oversized-source retry. Existing Appium coverage exercises the single-file Android picker and iOS Photos picker, proving Cancel and invalid metadata send no file, then checking the chosen filename, folder and exact downloaded bytes. Android Maestro and Appium exercise scanner editing and final confirmation. Native PDF tests render the actual output and check pixel colors, page order and rotations. VisionKit's physical camera is outside simulator coverage.

Both Maestro and Appium exercise a test-only HTTP proxy that allows the real server to save an upload, then withholds its successful response. Both harnesses terminate and reopen the app before Retry. Acceptance verifies an explicit Retry sends the identical request ID and multipart bytes, returns the same receipt and leaves exactly one downloadable file. Appium also checks corrupted-record recovery, unwritable storage before transmission, cleanup failure after a confirmed save, workspace locking, discard without server deletion, and a failed library refresh after success. Both harnesses also verify ordered multi-file Resume after restart. Appium fills the queue, checks capacity, cancels and confirms individual discard, stops Resume on a lost response, and upgrades pinned v0.0.7 binaries in place with a pending encrypted request. No fault-injection endpoint is included in the application.

Appium also upgrades two pending v0.0.9 records in place and reattaches a fresh
driver session before explicit Resume. Checks compare journal-relative identities
and exact ciphertext, then verify unchanged retry bytes and receipts, two original
downloads and an empty queue. [Published upgrade verification](native-upgrades.md)
runs the same scenario on disposable devices without re-signing the release APKs.

To reproduce a device lane locally, build the Rust server and native app first, create a Python virtual environment, and run the following. Choose `ios` or `android`, and use a temporary directory outside the repository for automation tools:

```sh
python3 -m venv .venv
.venv/bin/pip install -r tests/e2e/appium/requirements.txt
cargo build --locked -p zenbeel-server
python3 scripts/mobile/backend.py start --state .zenbeel/mobile-test
python3 scripts/mobile/device.py start --platform android --state .zenbeel/mobile-device
python3 scripts/mobile/tools.py android --root /tmp/zenbeel-mobile-tools
source .zenbeel/mobile-test/backend.env
source .zenbeel/mobile-device/device.env
source /tmp/zenbeel-mobile-tools/android.env
bash scripts/ci/run_suite.sh android-integration
bash scripts/ci/run_suite.sh android-e2e
bash scripts/ci/run_suite.sh maestro-android
bash scripts/ci/run_suite.sh appium-android
.venv/bin/python scripts/mobile/telemetry.py
python3 scripts/mobile/device.py stop --state .zenbeel/mobile-device
python3 scripts/mobile/backend.py stop --state .zenbeel/mobile-test
```

Use the corresponding `ios` commands on macOS. Local backend provisioning uses the development Docker Compose services by default. On macOS, set `ZENBEEL_NATIVE_POSTGRES=1` when starting the fixture to provision a separate Homebrew PostgreSQL 17 process; GitHub macOS runners use this isolation automatically. The fixture creates a new database and data directory. It never resets your normal workspace. Appium's Node runtime and its pinned drivers are test tools installed outside the repository; the applications have no Node dependency.

Original code is `MIT OR Apache-2.0`. Android runtime notices and their inventory are checked in under `apps/android/app/src/main/assets/third-party` and included in the APK. Swift-Sodium and libsodium use ISC licenses. Their pinned source and binary hashes are verified in CI, and their notices are included under `apps/ios/Zenbeel/ThirdParty` and in the app bundle. Original Zenbeel code remains dual licensed.
