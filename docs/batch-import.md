<!-- SPDX-License-Identifier: MIT OR Apache-2.0 -->
# Import several documents

In the v0.0.9 native previews, choose **Import files** and select between one and
five documents in the system picker. Selection order comes from the provider;
check the name shown on each review. Photos and scans keep their existing capture
flows.

Each document opens **Review upload** with a position such as **File 2 of 3**.
Edit its name, choose **All files** or an existing folder, and explicitly **Save**.
Only Save hands that original to the encrypted [transfer queue](upload-queue.md).
**Skip** leaves the current document out; **Cancel remaining** discards the
unreviewed selection without deleting previously accepted transfers or server
files. Selection, editing, Skip and Cancel send no document bytes.

**Review later** closes the review while retaining the current name, folder and
remaining selection in memory. Use **Continue** from the banner to return. This
also lets you open Transfers to resolve a full queue. The selection stays bound
to its original workspace until it is finished or cancelled.

Only one source is read at a time. Files must be at most 25 MiB; pending transfers
remain limited to five files and 50 MiB total. A read error keeps the same file
selected for **Retry reading**, Skip or Cancel remaining. A capacity error keeps
the review available; free capacity before trying Save again. Provider access
can expire, particularly for documents supplied by another app.

Selections and edits before Save are temporary and are lost when the app closes.
They are not an offline import queue. Accepted copies follow the existing
encrypted recovery contract and wait for explicit Retry or Resume after a
restart. If local storage fails before persistence, keep the app open and resolve
the error before closing it. There is no automatic background upload.

Unit tests cover selection limits, immutable bytes, read failures, byte and file
capacity, concurrent actions, edit preservation and recovery of accepted copies.
Maestro and Appium use the real document pickers on both platforms and verify
the resulting server file and original bytes. Appium also checks workspace
locking, paused edits and oversized-source retry. Import actions propagate the
native session and trace context to the recording OTLP receiver in CI.
