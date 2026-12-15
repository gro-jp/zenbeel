<!-- SPDX-License-Identifier: MIT OR Apache-2.0 -->
# Native transfer queue

The v0.0.8 native apps provide a bounded queue in both native previews: at most five
pending files, 50 MiB of original bytes in total, and the existing 25 MiB per-file
limit. Each reviewed file requires an explicit Save. If the queue is empty, Save
attempts that file immediately. If another file needs confirmation, Save adds a
new encrypted copy to the queue without retrying earlier files.

The Transfers screen lists queued, uploading, unconfirmed and saved requests.
Resume sends one file at a time in queue order and stops at the first uncertain
result or unresolved cleanup. Retry targets one request. Reopening the app only
recovers records; it never starts an upload automatically. Pending records bind
the app to their original workspace until completed or explicitly discarded.

Each record preserves its exact original bytes, filename, folder and request ID.
File bytes are loaded for one transfer at a time; the list keeps metadata only in
memory. Individual records use the existing XChaCha20-Poly1305 envelope and device
key protection. There is no plaintext metadata index. Drafts before Save remain
in memory. Scans and imported photos use the same review and queue contract.

The v0.0.7 journal is read in its original location and ordered first. It is not
rewritten or re-keyed during recovery. New records use separate private journal
directories. A process lock covers inspection, capacity checks and publication
across writers. Record and directory durability must complete before sending.

An unavailable key, corrupted record or inconsistent queue blocks new additions
and preserves stored copies. Discard requires explicit confirmation and removes
only the inspected local copy, never a server file. A confirmed server receipt
stays Saved if local cleanup fails; cleanup retry sends no file bytes.

Android previews use a [stable repository certificate](android-signing.md) starting with v0.0.8. The existing
v0.0.7 CI APK uses a disposable debug key, so its first transition may require
uninstalling. Complete pending uploads before that transition. Queue migration
is verified with an upgrade that preserves app data; it cannot recover files
after uninstalling the app or losing its device key. iOS distribution remains a
universal simulator preview.

Delivery requires unit and real-server integration tests, native device tests,
Maestro and Appium on both platforms, correlated telemetry, the existing full
monorepo and installer checks, and publication from successful protected-main
CI. Authentication and background transfers remain deferred.
