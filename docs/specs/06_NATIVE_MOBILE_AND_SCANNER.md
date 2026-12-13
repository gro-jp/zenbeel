# 06 — Pure Native Mobile & Tablet Apps (`SwiftUI` & `Jetpack Compose`) + Hardware Scanners

## 1. Architectural Mandate

Both mobile apps are **100% pure native applications built from scratch** with zero WebViews, zero React Native, and zero Flutter, talking directly to `zenbeel-server` via OpenAPI 3.1 REST + SSE + chunked `BLAKE3` binary streaming and instrumented end-to-end with OpenTelemetry RUM into ClickStack.

---

## 2. iOS & iPadOS App (`apps/ios` — Swift 6 + SwiftUI)

### 2.1 Xcode Target & Swift Package Modularization
- **`ZenbeelApp` (Main iOS/iPadOS Target, `org.zenbeel.app`):**
  - Adaptive `NavigationSplitView` on iPadOS (3-column sidebar + pinch-zoomable 120fps `UICollectionView` compositional photo grid bridge + inspector) and `TabView` (`Timeline`, `Files`, `Scan`, `Accounting & Bills`, `Circles`) on iPhone.
- **`ZenbeelTelemetry` (`opentelemetry-swift` 3.x, `Apache-2.0`):**
  - Initializes `OTLPHTTPTraceExporter` / `OTLPHTTPLogExporter` pointing to `https://<instance>/api/v1/rum/v1/{traces,logs}` (authenticated RUM collector proxy forwarding to ClickStack).
  - Enables `URLSessionInstrumentation` (automatic W3C `traceparent` injection on every API call and chunk upload), `Sessions` (`session.id` / `rum.sessionId`), `KSCrash` crash event reporting, cold/warm app-launch spans, SwiftUI screen-view spans, and `UIApplication.didEnterBackgroundNotification` `forceFlush()`.
- **`ZenbeelScanner` (Dual-Mode Document & Multi-Photo Scanner):**
  1. **Document / Receipt / Invoice Mode:** Uses `VNDocumentCameraViewController` + `Vision` (`VNDetectDocumentSegmentationRequest`) for real-time quad tracking, perspective rectification, adaptive illumination/shadow normalization, multi-page PDF stitching, and instant on-device preview (`VNRecognizeTextRequest` previews total/date immediately while uploading original pages to `zenbeel-server` for full AI CLI ledger/connector routing).
  2. **Tabletop Multi-Photo Print Mode:** Uses `AVCaptureSession` + `Vision` (`VNDetectRectanglesRequest` configured for multiple simultaneous quads, `maximumObservations = 6`). Lay 3–4 old printed 1990s family photos on a table, snap once -> auto-segments, perspective-crops, de-skews, and glare-corrects each photo into separate dated upload assets!
- **`ZenbeelSyncEngine`:**
  - `PhotoKit` (`PHPhotoLibraryChangeObserver`) delta sync using persistent `PHPersistentChangeToken` + `BGProcessingTask` / `BGAppRefreshTask`.
  - Preserves **Apple Live Photos** (`PHAssetResourceType.photo` HEIC + `.pairedVideo` MOV) and `.adjustmentData` (`.AAE` non-destructive edits) as paired `BLAKE3` blobs.
- **`ZenbeelFileProvider` (Apple File Provider Extension, `org.zenbeel.app.fileprovider`):**
  - Implements `NSFileProviderReplicatedExtension` so the user's Zenbeel folders (`/Personal` when unlocked via FaceID/Passkey, `/Household`, `/Business/Invoices`, etc.) mount natively inside the iOS & iPadOS **Files** app for direct open/save from any third-party app.
- **`ZenbeelShareExtension` (`org.zenbeel.app.share`):**
  - System-wide **Inbound** Share-to-Zenbeel target (pick ring, optional timed expiry, or "Scan to Home Accounting / Office Connector") + **Outbound** `UIActivityViewController` social syndication handoff (scrubbing GPS/EXIF before passing media to Instagram, TikTok, YouTube, LinkedIn, Facebook, Reddit, or X).

---

## 3. Android Phone & Tablet App (`apps/android` — Kotlin + Jetpack Compose)

### 3.1 Gradle Module Graph (`org.zenbeel.app`)
- **`:app`:** Material 3 Adaptive Navigation (`NavigationSuiteScaffold` switching automatically between bottom bar on phones and navigation rail + list-detail panes on foldables and Android tablets).
- **`:core:telemetry` (`io.opentelemetry.android:android-agent`, `Apache-2.0`):**
  - Initializes `OpenTelemetryRum` with stable session IDs, OkHttp `traceparent` interceptor, ANR & crash instrumentation, network connectivity change attributes, and Jetpack Compose navigation destination spans exported to `/api/v1/rum/v1/{traces,logs}`.
- **`:feature:scanner` (100% Permissive Open-Source CameraX Scanner — Zero Proprietary Play Services Lock-In):**
  - Built on **AndroidX `CameraX`** (`Apache-2.0`) + pure open-source contour/homography pipeline (`OpenCV` 4.x `Apache-2.0` C++/JNI or pure-Kotlin image quad detector) so the APK builds cleanly for **both Google Play Store and F-Droid** without proprietary Google ML Kit Document Scanner closed binaries:
    1. **Receipt / Bill / Certificate Mode:** Live quad overlay, auto-shutter on stable sharpness metric, perspective warp, adaptive Sauvola/CLAHE contrast enhancement, multi-page PDF assembly, and 1-tap destination tag (`Auto AI`, `Home Accounting Receipt`, `Office Invoice Connector`).
    2. **Multi-Photo Print Mode:** Multi-contour rectangle segmentation splitting up to 6 printed photos from a single high-res capture into de-skewed individual images.
- **`:core:sync`:**
  - `MediaStore` `ContentObserver` + `WorkManager` expedited/periodic constraints (`NetworkType.UNMETERED` or cellular toggle, battery-safe chunked `BLAKE3` uploads).
  - Preserves **Android Motion Photos** (XMP `GCamera:MicroVideo` / `MotionPhoto` embedded MP4 stream) and arbitrary watched local folders (e.g., `/Documents`, `/Download`, WhatsApp media).
- **`:feature:documentsprovider`:**
  - Implements Android `DocumentsProvider` (`Storage Access Framework`), mounting Zenbeel natively inside the Android system file picker and Files app (with BiometricPrompt gate on `Personal` ring).
- **`:feature:share`:**
  - Inbound `ACTION_SEND` / `ACTION_SEND_MULTIPLE` sheet + outbound GPS-scrubbed social media `Intent` launcher targeting installed YouTube, Instagram, TikTok, LinkedIn, Facebook, Reddit, and X packages.

---

## 4. Shared Mobile-Backend Streaming & Sync Contract

- **Authentication:** OAuth2 / OIDC + PKCE with custom URL scheme `zenbeel://auth/callback` (works seamlessly against any self-hosted domain `https://zenbeel.myfamily.net`) + Passkey / WebAuthn + hardware-backed Keychain / Android Keystore token storage.
- **Delta Sync Cursor (`/api/v1/sync/changes?since_cursor=<ulid>&limit=500`):** Monotonic append-only change log table (`item_change_log`) returning tombstones, ring mutations, expired share revocations, and metadata diffs in one compact call for offline Room / SwiftData local caches.
- **Fast Hash Existence Pre-Check (`POST /api/v1/blobs/has`):** Client sends up to `1,000` `BLAKE3` hashes; server returns bitset of missing blobs so previously imported Google Photos/camera roll items sync in seconds without re-uploading bytes.
