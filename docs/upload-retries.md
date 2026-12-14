# Upload retries

Zenbeel v0.0.4 adds an opt-in retry contract to `POST /api/v1/files`. Clients must
first check that `GET /api/v1/session` includes `upload-idempotency-v1` in its
`capabilities` array. Earlier servers do not implement this contract.

Generate one UUID for a logical upload and send it as the `Idempotency-Key`
header. Keep the same key, file bytes, normalized filename and destination folder
for every retry of that upload. The existing CSRF token and 25 MiB limit still
apply. Use a new key for a new upload, including an intentional second copy.

```http
POST /api/v1/files
Accept: application/json
X-Zenbeel-CSRF: <current session token>
Idempotency-Key: a51d1b53-64d0-4b28-8c1a-7509f065c399
Content-Type: multipart/form-data; boundary=<boundary>
```

## Results

- The initial upload and a matching retry return HTTP 200 and the same item
  receipt. A lost response does not require creating another file.
- Reusing a committed key with different bytes, a different normalized name or
  a different folder returns HTTP 409.
- Invalid or repeated `Idempotency-Key` headers return HTTP 400. The header
  accepts one UUID in the standard 36-character representation.
- Concurrent matching requests, including requests to separate server
  instances sharing the database and vault, create one item and encrypted blob.
- A receipt survives server restarts. Rename, move and Trash do not rewrite the
  receipt. A retry returns the original receipt without reversing later user
  actions; refresh the library for the file's current name, folder and state.
- Requests without the header remain supported. Each is an independent
  operation, so clients must not infer retry safety for those requests.

Receipts are scoped to the actor and Personal ring using forced PostgreSQL RLS.
The runtime role can insert and read receipts but cannot modify or delete them.
This release retains receipts, including those for trashed files.

## Interrupted writes

An upload's item and receipt commit in one transaction after its encrypted bytes
are durable. A transaction-scoped database lock serializes matching request IDs.
The blob identity is stable for the actor and request ID. If a process stops
after storing the blob but before committing metadata, a retry verifies, syncs
and reuses that blob. Failed durability barriers remain errors even when the
bytes can be read back. Existing ciphertext is never overwritten to make a retry pass.

A failed database commit acknowledgement has an uncertain outcome. The server
therefore keeps the encrypted blob; removing it could destroy an upload that
actually committed. Retrying the same request resolves that uncertainty.

Request keys, names, destinations and content are excluded from telemetry
attributes. Existing request, database and storage spans record the operation;
the completion event includes whether it replayed a receipt.

## Clients and installation

The v0.0.7 native previews use this contract for explicit **Retry**, retaining one encrypted request across app termination. The request keeps its original workspace, bytes, name, folder and UUID. Clients check the capability before every attempt, including a bounded CSRF-token refresh, and reject an invalid success receipt. Reopening never starts an upload automatically.

The local journal must become durable before any file is transmitted. A confirmed receipt produces **Saved** independently of later refresh or cleanup failures. **Remove local copy** retries cleanup without another file upload. **Discard local copy** removes the retained request only after confirmation; it never deletes a server file. Missing device keys and damaged records block replacement and require explicit recovery or discard. Background sync and recovery of unfinished review/scanner drafts remain future work. See [native upload recovery](upload-recovery.md) and the [mobile guide](mobile.md) for details and limits.

The additive migration creates `upload_receipts` without changing existing item
columns or data. Normal startup applies it automatically in native, Docker and
Kubernetes installations. Back up the database, encrypted library and master
key together before an upgrade, as described in the [installation guide](install.md).

Original code and documentation: **MIT OR Apache-2.0**.
