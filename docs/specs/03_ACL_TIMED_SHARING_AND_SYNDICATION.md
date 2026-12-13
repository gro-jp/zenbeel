# 03 — 6-Ring Concentric ACL, Timed Auto-Expiring Shares, Privacy Redaction & External Social Syndication

## 1. Six Concentric Rings & Inheritance (`crates/zenbeel-acl`)

```text
+-----------------------------------------------------------------------+
| Ring 5: PUBLIC (World-readable URLs, OpenGraph cards, RSS/galleries)  |
|  +-----------------------------------------------------------------+  |
|  | Ring 4: FRIENDS (General friend circle)                         |  |
|  |  +-----------------------------------------------------------+  |  |
|  |  | Ring 3: FAMILY FRIENDS (Extended family & trusted circle) |  |  |
|  |  |  +-----------------------------------------------------+  |  |  |
|  |  |  | Ring 2: CLOSE FAMILY (Parents, siblings, children)  |  |  |  |
|  |  |  |  +-----------------------------------------------+  |  |  |  |
|  |  |  |  | Ring 1: HOUSEHOLD (Co-living spouse/partner)  |  |  |  |  |
|  |  |  |  |  +-----------------------------------------+  |  |  |  |  |
|  |  |  |  |  | Ring 0: PERSONAL (XChaCha20 Encrypted)  |  |  |  |  |  |
|  |  |  |  |  +-----------------------------------------+  |  |  |  |  |
|  |  |  |  +-----------------------------------------------+  |  |  |  |
|  |  |  +-----------------------------------------------------+  |  |  |
|  |  +-----------------------------------------------------------+  |  |
|  +-----------------------------------------------------------------+  |
+-----------------------------------------------------------------------+
```

### 1.1 Evaluation Precedence Rules (Deterministic & Auditable)
1. **Owner Supremacy:** `actor_id == item.owner_id` -> `ALLOW` (requires active Vault unlock session if `effective_ring == Personal`).
2. **Trash Gate:** `item.is_trashed == true` -> `DENY` for all non-owners.
3. **Explicit Active Deny:** Any non-revoked, non-expired `share_grants` row with `effect = 'deny'` matching `actor_id` -> `DENY`.
4. **Concentric Ring Inclusion:** If `item.effective_ring == Public`, -> `ALLOW`. Otherwise, if `item.effective_ring != Personal` and `actor` holds an active (non-expired) `ring_memberships` row where `member.ring <= item.effective_ring`, -> `ALLOW`.
5. **Active Share Grant (Principal or Capability Link):** If an active `share_grants` row with `effect = 'allow'` matches `actor_id` OR verified capability token hash, AND `(expires_at IS NULL OR expires_at > NOW())`, AND `(max_views IS NULL OR view_count < max_views)`, AND optional `password_argon2` session cookie is satisfied -> `ALLOW`.
6. **Default Fallback:** `DENY` (returns indistinguishable `404 Not Found` to prevent existence enumeration).

---

## 2. Timed Sharing with Millisecond-Exact Auto-Expiry

Users can share any item, folder, album, or search collection for a fixed duration (`15m`, `1h`, `24h`, `7d`, `30d`, or custom timestamp) and/or view limit (`max_views = 1` for burn-after-reading tax/ID handoffs):

1. **Zero-Drift Inline Enforcement:** Expiry is never dependent on cron lag. Both `zenbeel-acl::evaluate()` and PostgreSQL RLS policies check `expires_at > NOW()` on every byte read, thumbnail request, SSE event, and search query. At `expires_at + 1ms`, access drops immediately to `404`.
2. **Durable Cleanup Timer (`TimedShareExpiryWorkflow`):** When a timed share is created, `zenbeel-workflow` schedules a durable timer at `expires_at`:
   - Emits an active SSE close/revocation event (`event: share-expired`) to any open browser/mobile lightbox viewing that grant.
   - Evicts cached public derivatives / signed CDN headers (`Cache-Control: private, max-age=<remaining_seconds>`).
   - Updates `zenbeel-search` Tantivy ACL fast-fields.
   - Optionally notifies the owner via `zenbeel-notify` (*"Timed link for '2026 Tax Return.pdf' expired after 2/2 views"*).

---

## 3. Circle-Aware Metadata Redaction & "Who Can See What" Inspector

### 3.1 Automatic EXIF / GPS / Annotation Stripping Proxy

| Ring / Share Target | GPS Coordinates | Camera Make/Lens & Capture Date | Device Serial / Owner Name / Wi-Fi | Internal Circle Comments & Accounting Ledger |
| :--- | :--- | :--- | :--- | :--- |
| `Personal` & `Household` | Preserved | Preserved | Preserved | Visible (`Household` sees `Household` ledger) |
| `Close Family` | Preserved by default (toggleable) | Preserved | **Stripped** | Only comments scoped `<= Close Family` |
| `Family Friends` & `Friends` | **Stripped** (unless `keep_gps_exif=true`) | Preserved | **Stripped** | Only comments scoped `<= viewer_ring` |
| `Public` & External Social Media | **Mandatory Stripped** | Optional (stripped by default on `Public`) | **Mandatory Stripped** | **Hidden** (unless explicitly public caption) |

### 3.2 Explainable "Who Can See What" Matrix & "View-As" Simulator
- **`GET /api/v1/items/{id}/visibility-audit`:** Computes the exact set of principals and active capability links that can currently access the item, returning human-readable provenance for each:
  - `{"principal": "sara", "allowed": true, "via": "Ring: Close Family (inherited from Album '2026 Okinawa')", "redactions": ["device_serial"], "expires_at": null}`
  - `{"link_id": "01J...", "allowed": true, "via": "Timed Link (3/10 views)", "redactions": ["gps", "device_serial"], "expires_at": "2026-12-15T12:00:00Z"}`
- **"View-As" Session Banner:** Owners can activate `View-As: [Ring: Friends]` or `View-As: [Person: Kenji]` in Web and Native Mobile apps. The backend executes read-only requests with `app.actor_id` impersonating that target principal inside a read-only transaction so the owner verifies exact search, feed, and GPS redaction behavior directly.

---

## 4. External Social Media Syndication (`crates/zenbeel-syndication`)

Zenbeel enables sharing photos, albums, short videos, long-form videos, or articles to **YouTube, Facebook, Instagram, LinkedIn, TikTok, Reddit, and X** via a resilient **3-Path Architecture** (respecting 2026 upstream platform API audits and media constraints):

### Path 1: Zero-Audit Native Mobile OS Share Handoff (Instant Day-1 Support)
- **iOS (`apps/ios`)** & **Android (`apps/android`)** prepare an EXIF/GPS-scrubbed media payload + caption/hashtags copied or attached via native OS share sheets (`UIActivityViewController` / custom scheme intents on iOS; `Intent.ACTION_SEND` / `ACTION_SEND_MULTIPLE` `FileProvider` URIs on Android) directly into installed YouTube, Instagram (Feed/Reels/Stories), TikTok, Facebook, LinkedIn, Reddit, and X apps—requiring zero developer app review.

### Path 2: Rich OpenGraph / oEmbed Timed or Public Share Cards
- Sharing a Zenbeel `Public` or **Timed Auto-Expiring** URL to Reddit, LinkedIn, Facebook, Slack, Discord, or X serves clean SSR `<meta property="og:*">`, Twitter/X Summary Large Image / Player cards, and `/oembed` JSON discovery—using GPS-stripped derivative URLs that auto-expire when the share grant expires.

### Path 3: Server-Side Scheduled OAuth Connectors (BYO App Credentials)
Executed durably by `zenbeel-workflow` (`SocialPublishWorkflow`) using user-configured OAuth2 tokens stored envelope-encrypted in `social_accounts`:

| Platform | Target API (2026) | Format & Guardrail Handling in `zenbeel-syndication` |
| :--- | :--- | :--- |
| **YouTube** | YouTube Data API v3 (`videos.insert` resumable upload) | Streams large MP4/MOV chunks directly from CAS; sets title, description, tags, and privacy (`private` / `unlisted` / `public`). |
| **Instagram** | Meta Graph API (`/media` container -> `/media_publish`) | Supports single image, Reels video, and up to 10-item Carousel containers; serves temporary signed HTTPS media fetch URLs for Meta's crawler. |
| **Facebook** | Meta Graph API (Page `/photos` & `/videos`) | Resumable chunked video upload + multi-photo Page feed posts. |
| **LinkedIn** | LinkedIn Posts API (`/rest/posts` + `/rest/images` / `/rest/videos`) | Initializes upload URN, uploads binary stripped media, publishes commentary to member `urn:li:person` or organization URN. |
| **TikTok** | TikTok Content Posting API v2 (`/v2/post/publish/...`) | Queries `creator_info` first; supports both `DIRECT_POST` (audited apps) and **`MEDIA_UPLOAD` Inbox Draft fallback** (unaudited personal apps capped at `SELF_ONLY`); automatically converts PNG photos to JPEG/WebP and chunks videos in `5-64 MB` slices. |
| **Reddit** | Reddit OAuth2 API (`https://oauth.reddit.com/api/submit`) | Custom compliant `User-Agent`, subreddit flair discovery (`link_flair_v2`), native image/gallery/link submission with rate-limit header tracking. |
| **X (Twitter)** | X API v2 (`/2/media/upload` chunked INIT/APPEND/FINALIZE + `/2/tweets`) | Chunked media upload with alt-text accessibility metadata + thread support. |

Every external syndication job logs its published remote URL (`external_post_url`) and remote post ID in `item_syndications` so comments/status and audit history remain visible inside Zenbeel's item inspector.
