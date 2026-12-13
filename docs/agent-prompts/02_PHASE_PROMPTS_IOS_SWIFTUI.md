# 02 — Copy-Paste Prompt: Pure Native iOS & iPadOS App (`apps/ios` — Swift 6 + SwiftUI)

Run this prompt on a macOS workstation with Xcode after running `cargo xtask codegen` (so `Tokens.generated.swift` and `docs/openapi/zenbeel-v1.openapi.json` exist).

```text
Read @AGENTS.md, @docs/specs/06_NATIVE_MOBILE_AND_SCANNER.md, @docs/specs/08_OTEL_RUM_CLICKSTACK_AND_BUILD_PLAN.md, and @docs/openapi/zenbeel-v1.openapi.json.

Build the 100% pure native iOS & iPadOS application from scratch in `apps/ios` using Swift 6, SwiftUI, and Swift Package modularization (`MIT OR Apache-2.0`, bundle ID prefix `org.zenbeel.app` — ZERO WebViews):

1. `ZenbeelTelemetry` (`opentelemetry-swift` 3.x):
   - Configure OTLP/HTTP trace and log export to `https://<server>/api/v1/rum/v1/{traces,logs}`.
   - Enable `URLSessionInstrumentation` (automatic W3C `traceparent` + `baggage: session.id=<id>` on every API and chunked upload call), `Sessions` RUM lifecycle, crash instrumentation, cold/warm launch spans, SwiftUI screen-transition spans, and background `forceFlush()`.
2. `ZenbeelAPI` & `ZenbeelSyncEngine`:
   - Implement OIDC/PKCE (`zenbeel://auth/callback`) + Passkey login + Keychain + FaceID/TouchID Vault unlock for the `Personal` ring.
   - Implement SwiftData local offline cache synced via `/api/v1/sync/changes?since_cursor=...` and live JSON SSE stream (`/api/v1/events/stream?format=json`).
   - Implement `PhotoKit` (`PHPersistentChangeToken`) background camera-roll sync (`BGProcessingTask`) with batch `POST /api/v1/blobs/has` pre-check, chunked `BLAKE3` resumable upload, and full **Apple Live Photo** (`HEIC` + paired `MOV`) + `.AAE` sidecar preservation.
3. `ZenbeelScanner` (Dual-Mode Hardware Scanner):
   - Mode A (Documents / Receipts / Bills / Invoices / Certificates): `VNDocumentCameraViewController` + `Vision` segmentation, perspective rectification, shadow cleanup, multi-page PDF builder, instant on-device `VNRecognizeTextRequest` preview, and 1-tap routing (`Auto Magic Sort`, `Home Accounting Receipt`, `Office Invoice Connector`).
   - Mode B (Tabletop Multi-Photo Print Scanner): `AVCaptureSession` + `VNDetectRectanglesRequest` (`maximumObservations = 6`) detecting multiple printed family photos in a single frame, perspective-warping, de-skewing, and cropping each into an independent asset.
4. Full Adaptive SwiftUI Product Screens (iPhone `TabView` & iPad `NavigationSplitView`):
   - 120fps pinch-to-zoom Timeline Grid + Lightbox (Live Photo playback, spatial coordinate comment pins, EXIF/OCR drawer).
   - Drive Files & Magic Sort Review Inbox (1-tap batch approve / undo).
   - 6-Ring Concentric Share Sheet (`Personal` .. `Public`), Timed Auto-Expiring link builder, "Who Can See What" provenance list, and "View-As" preview banner.
   - Home Accounting dashboard (monthly budgets, receipt ledger, household member splits), Upcoming Bills (`Mark Paid` + attach receipt, `Snooze`), and Office Connector delivery status/replay.
   - Circle Feeds & Circle/Album Lounge chat streams.
5. OS Extensions:
   - `ZenbeelFileProvider` (`NSFileProviderReplicatedExtension`) mounting Zenbeel natively in the iOS/iPadOS **Files** app (with biometric gate on `Personal`).
   - `ZenbeelShareExtension` for inbound system-wide Share-to-Zenbeel + outbound GPS-scrubbed `UIActivityViewController` social publishing handoff to YouTube, Instagram, TikTok, Facebook, LinkedIn, Reddit, and X.

Include XCTest / Swift Testing suites covering chunked upload resume, multi-quad photo cropping math, OTel `traceparent` header injection, and offline cursor delta sync.
```
