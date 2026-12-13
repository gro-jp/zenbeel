# 03 — Copy-Paste Prompt: Pure Native Android Phone & Tablet App (`apps/android` — Kotlin + Jetpack Compose)

Run this prompt after `cargo xtask codegen` so `Tokens.generated.kt` and `docs/openapi/zenbeel-v1.openapi.json` are ready.

```text
Read @AGENTS.md, @docs/specs/06_NATIVE_MOBILE_AND_SCANNER.md, @docs/specs/08_OTEL_RUM_CLICKSTACK_AND_BUILD_PLAN.md, and @docs/openapi/zenbeel-v1.openapi.json.

Build the 100% pure native Android phone, foldable, and tablet application from scratch in `apps/android` using Kotlin, Coroutines/Flow, Jetpack Compose Material 3 Adaptive, and Room (`MIT OR Apache-2.0`, `applicationId = "org.zenbeel.app"` — ZERO WebViews, ZERO proprietary closed-source scanner SDKs so the app is both Google Play and F-Droid compliant):

1. `:core:telemetry` (`io.opentelemetry.android:android-agent`):
   - Configure `OpenTelemetryRum` exporting OTLP/HTTP traces and logs to `https://<server>/api/v1/rum/v1/{traces,logs}` with disk-buffered offline retries.
   - Wire OkHttp interceptor injecting W3C `traceparent` and `baggage: session.id=<id>` into every REST, SSE, and chunked upload call; enable ANR, crash, network-change, and Compose screen navigation spans.
2. `:core:network` & `:core:sync`:
   - OIDC/PKCE (`zenbeel://auth/callback`) + Passkey (`CredentialManager`) + Android Keystore + `BiometricPrompt` gate for the `Personal` ring.
   - Room offline database synced via `/api/v1/sync/changes` cursor + live JSON SSE (`/api/v1/events/stream?format=json`).
   - `MediaStore` + arbitrary watched-folder `WorkManager` sync engine with `POST /api/v1/blobs/has` dedupe pre-check, chunked `BLAKE3` resumable uploads, and full **Android Motion Photo** preservation.
3. `:feature:scanner` (100% Open-Source CameraX Dual-Mode Scanner):
   - Built strictly on AndroidX `CameraX` + permissive `Apache-2.0` contour/homography quad detection & perspective rectification:
     a) Document / Receipt / Utility Bill / Invoice / Certificate Mode: live quad tracking, auto-shutter on stability, perspective warp, adaptive shadow/glare removal, multi-page PDF assembly, and 1-tap routing (`Auto Magic Sort`, `Home Accounting Receipt`, `Office Invoice Connector`).
     b) Tabletop Multi-Photo Print Mode: multi-quad segmentation cropping and de-skewing up to 6 printed photos from a single camera shot into separate uploads.
4. Adaptive Jetpack Compose Screens (`NavigationSuiteScaffold` for Phones, Foldables & Tablets):
   - Fast pinch-zoomable virtualized Photo Timeline + Lightbox (Motion Photo playback, spatial coordinate comment pins, OCR/metadata sheet).
   - Drive Files & Magic Sort Review Inbox (batch approve / 1-click undo).
   - 6-Ring Concentric Share Picker (`Personal` .. `Public`), Timed Auto-Expiring link generator, "Who Can See What" audit inspector, and "View-As" mode.
   - Home Accounting ledger (monthly category budgets, receipt line items, household splits), Upcoming Bills (`Mark Paid` / `Snooze`), and Office Connector status/replay.
   - Circle Activity Feeds & Circle/Album Lounge streams, plus Firebase Cloud Messaging + UnifiedPush action buttons.
5. OS Integrations:
   - `:feature:documentsprovider` (`DocumentsProvider` Storage Access Framework) mounting Zenbeel inside the Android system Files app & file picker.
   - `:feature:share` inbound `ACTION_SEND` / `ACTION_SEND_MULTIPLE` target + outbound GPS/EXIF-scrubbed social media `Intent` handoff to installed YouTube, Instagram, TikTok, LinkedIn, Facebook, Reddit, and X apps.

Include JUnit + Robolectric + Compose UI test suites covering `BLAKE3` chunk resume, multi-quad perspective crop math, OTel `traceparent` OkHttp propagation, and `DocumentsProvider` cursor contracts.
```
