# 05 — Rust HARM Web (`Axum 0.8` + `Maud 0.27` + `HTMX 4.0`), Vanilla JS Web Components, Social Layer & WebMCP

## 1. HARM Architecture & Sub-Second UI Compilation (`crates/zenbeel-web-ui`)

- **Zero Node.js Build Pipeline:** `crates/zenbeel-web-ui` depends ONLY on `zenbeel-core`, `maud 0.27`, `serde`, and `http`. It contains zero `sqlx` or `tantivy` dependencies so editing layouts, social cards, or accounting tables recompiles in `< 1.5s`.
- **Dual Full-Page / Partial Rendering:** Every navigation route checks the `HX-Request` header:
  - Missing `HX-Request`: returns complete `<!DOCTYPE html>` shell (`AppShell` + sidebar/bottom nav + `<main id="zb-stage">`).
  - `HX-Request: true`: returns only the target `maud::Markup` fragment (plus optional out-of-band swaps for toast alerts, badge counters, and breadcrumb bars).
- **HTMX 4.0 Idioms Enforced Everywhere:**
  - Uses `htmx 4.0` (`fetch()` core + `hx-sse` streaming HTML extension + morphing swaps `hx-swap="morph"`).
  - Explicit attribute inheritance ONLY where intended (`hx-target:inherited="#zb-stage"`, `hx-indicator:inherited="#zb-global-spinner"`).
  - Standardized colon-delimited event hooks: `htmx:before:request`, `htmx:after:swap`, `htmx:response:error`.

---

## 2. Multi-Form-Factor Shell & Dual Visual Modes

Responsive across **Desktop** (3-pane: Navigation Rail + Primary Stage + Collapsible Inspector/ACL/Comments Drawer), **Tablet** (Collapsible Rail + Split Stage/Sheet), and **Mobile Web** (Top context header + Bottom 5-tab bar, essential for guests opening `Public` or Timed links):

1. **Editorial Gallery Mode (Photos, Albums & Circle Feeds):**
   - Justified aspect-ratio masonry rows + pinned Year/Month scrubber rail, Edge-to-Edge Lightbox with Live Photo hover/long-press playback, keyboard shortcuts (`J`/`K`, `F` favorite, `I` inspector, `S` share ring picker), and View Transition morphs.
2. **High-Density Operational Ledger Mode (Drive Files, Home Accounting, Invoices, Connectors):**
   - Crisp keyboard-navigable tables (`font-variant-numeric: tabular-nums`), inline status pills, bulk multi-select action bar, split-screen PDF/Receipt viewer alongside editable OCR fields (`Merchant`, `Tax Buckets`, `Due Date`, `Connector Trigger`), and instant facet chips.

---

## 3. Surgical Framework-less Vanilla JS Web Components

Located in `crates/zenbeel-web-ui/assets/js/components/` as standard browser ES Modules:
- `<zb-timeline-scrubber>`: Virtualized 60/120fps year-month scrub bar synced via `IntersectionObserver` and sparse density buckets so 250,000+ photo libraries never bloat DOM node count.
- `<zb-lightbox>`: Touch/pinch zoomable media & PDF viewer supporting Live Photo synced `<video>` overlay and keyboard navigation.
- `<zb-pin-canvas>`: SVG/PointerEvents spatial coordinate overlay (`x_norm: 0.0..1.0, y_norm: 0.0..1.0, page_num`) on photos and multi-page PDFs—click a person's face in a scanned family print to ask *"Who is this?"* or pin a line item on an invoice.
- `<zb-ring-picker>`: Interactive 6-ring concentric dial (`Personal` .. `Public`) + **Timed Expiry pill** (`1h`, `24h`, `7d`, `Custom`, `Max Views`) + real-time diff preview (*"+14 Friends gain access; GPS will be stripped"*).
- `<zb-upload-dropzone>`: Folder & multi-file drag-and-drop calculating client-side `BLAKE3` (via lightweight WebAssembly or chunked stream) for resumable parallel uploads directly into Magic Sort.

---

## 4. Three-Layer Private Social Architecture + Unified SSE Hub

```sql
CREATE TABLE social_comments (
    id              UUID PRIMARY KEY,
    item_id         UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    parent_id       UUID REFERENCES social_comments(id) ON DELETE CASCADE,
    author_id       UUID NOT NULL REFERENCES principals(id),
    visibility_ring privacy_ring NOT NULL, -- Must be <= item.effective_ring (allows private Household note on Friends album!)
    pin_page        INT,
    pin_x_norm      REAL CHECK (pin_x_norm BETWEEN 0.0 AND 1.0),
    pin_y_norm      REAL CHECK (pin_y_norm BETWEEN 0.0 AND 1.0),
    body_markdown   TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    edited_at       TIMESTAMPTZ
);

CREATE TABLE social_reactions (
    item_id         UUID NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    comment_id      UUID REFERENCES social_comments(id) ON DELETE CASCADE,
    author_id       UUID NOT NULL REFERENCES principals(id),
    emoji           TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE NULLS NOT DISTINCT (item_id, comment_id, author_id, emoji)
);

CREATE TABLE lounge_messages (
    id              UUID PRIMARY KEY,
    owner_id        UUID NOT NULL REFERENCES principals(id),
    scope_ring      privacy_ring, -- Circle Lounge (e.g. 'household' or 'close_family')
    album_item_id   UUID REFERENCES items(id) ON DELETE CASCADE, -- Or Event Album Lounge
    author_id       UUID NOT NULL REFERENCES principals(id),
    attached_item   UUID REFERENCES items(id) ON DELETE SET NULL, -- Inline photo, receipt, or bill card
    body_text       TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

- **Unified Real-Time Event Hub (`/api/v1/events/stream`):**
  - One `axum::response::Sse` multiplexer per connected session filters domain events through `zenbeel-acl` in real time.
  - When `Accept: text/event-stream` comes from `htmx 4.0` `hx-sse`, it streams pre-rendered `maud` HTML fragments (`event: comment-added`, `event: magic-sort-progress`, `event: lounge-msg`, `event: share-expired`).
  - When connected from native SwiftUI or Jetpack Compose (`?format=json`), the exact same hub streams typed JSON envelopes carrying `traceparent`.

---

## 5. Progressive WebMCP Integration (`document.modelContext`, Late-2026 Spec)

Zenbeel exposes in-tab capabilities to browser-resident AI agents using the W3C Community Group `document.modelContext` specification as progressive enhancement (`crates/zenbeel-web-ui/assets/js/zenbeel-webmcp.js`):

1. **Imperative API Registration (`document.modelContext.registerTool`):**
   - Feature-detects `if (!('modelContext' in document) || !document.modelContext) return;` (degrades cleanly to a no-op in Safari/Firefox).
   - Scopes view-specific tools to an `AbortController` that aborts on `htmx:before:swap` and re-registers tools matching the newly swapped view.
   - Core registered WebMCP tools:
     - `zenbeel_search_view` (`annotations: { readOnlyHint: true }`) — Queries `GET /api/v1/search` using the user's active browser cookie and updates `#zb-stage`.
     - `zenbeel_inspect_visibility` (`annotations: { readOnlyHint: true }`) — Calls `GET /api/v1/items/{id}/visibility-audit` and opens the inspector drawer.
     - `zenbeel_ledger_summary` (`annotations: { readOnlyHint: true }`) — Fetches current month's Home Accounting category totals and budget status.
     - `zenbeel_stage_magic_sort` (`annotations: { readOnlyHint: false, consequentialHint: false }`) — Stages reversible folder organization proposals into the Review Inbox.
     - `zenbeel_propose_share_change` (`annotations: { readOnlyHint: false, consequentialHint: true }`) — Populates `<zb-ring-picker>` with target ring and `expires_at` **without auto-committing** if promoting to `Public`, keeping human confirmation in the loop.

2. **Declarative HTML Forms (`toolname` / `tooldescription`):**
   - Safe filter/search and draft-creation `<form>` tags rendered by `maud` include `toolname`, `tooldescription`, and per-field `toolparamdescription`.
   - Because SSR full-page POST navigations return `null` to WebMCP agents, Zenbeel attaches a lightweight global `submit` listener:
     ```javascript
     document.addEventListener('submit', (event) => {
       const form = event.target;
       if (!event.agentInvoked || !form.hasAttribute('toolname')) return;
       event.preventDefault();
       const endpoint = form.dataset.webmcpJsonAction || form.action;
       event.respondWith(
         fetch(endpoint, {
           method: form.method || 'POST',
           headers: { 'Accept': 'application/json', ...window.ZenbeelRum.traceHeaders() },
           body: new FormData(form),
         }).then((r) => r.json())
       );
     });
     ```
   - Destructive or public-exposure forms omit `toolautosubmit` so browser agents fill the form fields while requiring the human user to click the final confirm button.
