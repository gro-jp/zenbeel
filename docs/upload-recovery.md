<!-- SPDX-License-Identifier: MIT OR Apache-2.0 -->
# Native upload recovery

The v0.0.8 native apps retain up to five uploads across app termination using the [bounded transfer queue](upload-queue.md). Reopening restores the original workspace and waits for **Retry** or **Resume transfers**. It never uploads automatically. The v0.0.7 journal remains readable in place.

## Retained data

After **Save**, the app stores the exact file bytes, filename, folder ID, destination label, workspace URL and original upload UUID before attempting transmission. The existing 25 MiB limit applies. Imports awaiting review, unfinished notes and unconfirmed scanner pages still live only in memory. There is no background uploader or offline library cache.

Changing workspaces stays disabled until all pending requests are confirmed and removed locally, or individually discarded. New uploads remain available within the five-file/50 MiB bound unless recovery, local saving or cleanup needs attention. Browsing and refreshing remain available. Discard never deletes a server file.

## Encryption and durability

Android stores encrypted records below `noBackupFilesDir/pending-upload-v1`. The legacy `pending.enc` stays in place; new requests use ordered `queue-<sequence>-<UUID>` directories containing `pending.enc`. Each record gets a fresh XChaCha20-Poly1305 data key; Android Keystore wraps it with an AES-256-GCM key. iOS stores the record in `Application Support/pending-upload-v1`, excluded from backups and protected with complete file protection. Swift-Sodium encrypts each record with a fresh XChaCha20-Poly1305 data key, wrapped with an independent XChaCha20-Poly1305 master key held in Keychain with `WhenUnlockedThisDeviceOnly` accessibility.

Metadata and file bytes are encrypted together. No filename, workspace URL or document body is written as plaintext journal metadata. New directories use mode `0700`; records and lock files use `0600`. Keys and ciphertext formats are specific to each platform. Copying app data between devices is not a recovery mechanism.

Publication writes encrypted bytes to a private temporary file, syncs it, renames it atomically and syncs the directory and its parent. Any failed durability step prevents transmission. Recovery authenticates and validates the record, then repeats the durability barriers before enabling Retry. Saving the same record does not replace its ciphertext; another request cannot overwrite an occupied slot. Process and file locks serialize access.

The bounded plaintext format is `ZBUP0001`, a four-byte big-endian metadata length, at most 4096 bytes of UTF-8 JSON metadata, and the original file bytes. Decoding verifies the byte limit, UUIDs, filename, destination, loopback workspace, declared size and absence of trailing content. Envelopes authenticate a separate `ZBUE0001` marker and the wrapped key as associated data for the payload. The wrapped key occupies 60 bytes on Android (AES-GCM nonce, key, tag) and 72 bytes on iOS (XChaCha20-Poly1305 nonce, key, tag). Unsupported versions, corruption, unavailable keys and oversized records fail closed.

Android selects Tink's public Java XChaCha20-Poly1305 AEAD explicitly to bound working buffers at the 25 MiB limit on a 192 MiB app heap. Tink generates nonces and authenticates the payload; Android Keystore wraps each freshly generated 32-byte data key with a distinct purpose context. The app reads the bounded record into one buffer. After authentication, an in-memory SHA-256 fingerprint lets queue inspection and cleanup verify unchanged ciphertext without decrypting the entire file again. Metadata is reused only while the ciphertext fingerprint matches and a small wrapped-key probe confirms device-key access; the listing retains no file bodies or plaintext keys. A changed record is retained for recovery.

## Failure handling

| State | Action | Result |
| --- | --- | --- |
| Local saving failed | Keep the app open, correct storage access, Retry | Persist the same request before sending a file |
| Upload result uncertain | Retry now or reopen later | Send the same bytes and UUID to the original workspace |
| Recovery unavailable | Unlock the device or correct storage access, Retry recovery | Authenticate the retained record without uploading |
| Saved; local cleanup failed | Remove local copy | Retry local removal without another file upload |
| Unconfirmed or unreadable copy | Confirm Discard local copy | Remove the inspected record without changing the server |

An unreadable record is never silently removed, and decryption never creates a replacement master key. Discard requires its ciphertext to match the record inspected during recovery. A concurrently replaced record is preserved for another recovery attempt.

If removal or directory sync fails after a verified server receipt, the current screen remains **Saved** and blocks new uploads until cleanup succeeds. Closing before cleanup finishes can make the retained request reappear as unconfirmed: Retry verifies its original receipt without creating a second file. Server-side renames, moves and Trash actions are not undone; see the [upload retry contract](upload-retries.md).

Uninstalling the app, clearing its data or losing its device key can make a local-only request unrecoverable. Complete or discard pending requests before replacing a development APK that requires uninstalling the previous preview. Server files remain independent of local copies.

## Verification

Core tests cover serialization, maximum-size and malformed records, real authenticated encryption, wrong keys, tampering, private permissions, concurrent writers, interrupted publication, deletion failures and immutable retry identity. Native instrumentation exercises Android Keystore and iOS Keychain, including missing keys without key recreation.

Maestro and Appium reopen the app after the real server commits a file but its response is lost. They verify explicit Retry preserves the ID and multipart bytes and leaves one downloadable file. Appium also corrupts the owned app's journal, prevents saving through directory permissions, and holds a successful response while making cleanup unwritable. No fault-injection API is included in the application.

The telemetry gate requires persistence, recovery, recovery failure, recovery retry and cleanup events in actual OTLP exports. Events exclude filenames, file contents, workspace URLs and upload UUIDs. CI checks Android runtime licenses and the pinned Swift crypto source, binary hashes and preserved ISC notices.
