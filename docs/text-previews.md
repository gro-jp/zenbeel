# Read notes and text files

In the web library, open a file's action menu and choose **Read text**. In either
native app, tap a file and choose **Read text**. The reader shows its current
name, byte size and original text. Close it to return to the library; Escape
also closes the web reader.

Previews accept UTF-8 text up to **256 KiB (262,144 bytes)**, including empty
files. Unicode, tabs and line endings are preserved. The limit counts bytes,
not characters, and content is never truncated or repaired. Invalid UTF-8 and
control characters other than tab, carriage return and line feed are rejected.

This is a plain-text reader. HTML and Markdown remain literal text; PDF and
image rendering are not included. A file's extension does not decide whether
its bytes are valid text. Use **Download / Share** in a native app, or the file's
download link on the web, to open an unsupported or larger original elsewhere.

Readers keep their content in memory and clear it on Close. The web reader also
aborts its request when closed or replaced and ignores a late response. Opening
a preview does not create a plaintext cache, rewrite the encrypted file, change
metadata, or change an upload receipt. Original downloads remain unchanged.
Missing files and files in Trash cannot be previewed.

## API contract

Servers advertise `text-preview-v1` in `GET /api/v1/session`.
`GET /files/{id}/preview` returns JSON containing `id`, `name`, `byte_size` and
`text`. It uses the same actor-scoped database access and authenticated,
hash-verified vault read as original downloads. Responses use
`Cache-Control: no-store`, the normal local-host protections, and correlated
OpenTelemetry. Names and content are excluded from preview telemetry.

| Status | Meaning |
| --- | --- |
| 200 | Complete, verified text, including an empty string for an empty file |
| 400 | The identifier is invalid or identifies a folder |
| 404 | The item is absent, inaccessible or in Trash |
| 413 | The original exceeds 256 KiB |
| 415 | The bytes are not supported UTF-8 text |
| 500 | The original cannot be verified or the service cannot complete the read |

Native apps rediscover capabilities before reading. With an older server they
explain that v0.0.11 or later is required; other library operations continue to
use their existing protocol. Clients verify the returned identity, byte count
and text before displaying it. No database migration or upload-journal change
is introduced.

## Verification

Rust tests cover decoding boundaries, real PostgreSQL isolation, Trash, vault
integrity, unchanged downloads and the telemetry route. Swift and Kotlin test
the client contract, invalid replies, old servers and real-server behavior.
XCTest/Compose, Maestro and Appium exercise native readers; Playwright covers
literal rendering, empty/unsupported/oversized files, keyboard closing and
late responses in Chromium, Firefox and WebKit. Native CI requires the preview
actions and matching client/server route, parent trace and session.
