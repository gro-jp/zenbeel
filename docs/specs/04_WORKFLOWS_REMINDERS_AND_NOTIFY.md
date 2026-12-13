# 04 — Pure-Rust Durable Workflows, Reminders & Multi-Channel Notification Router

## 1. Pure-Rust Durable Execution Engine (`crates/zenbeel-workflow`)

To keep Zenbeel 100% `MIT OR Apache-2.0` with zero external workflow containers (no BUSL runtimes, no mandatory Temporal server overhead), `zenbeel-workflow` implements event-journaled durable state machines directly on PostgreSQL 17.

### 1.1 PostgreSQL Durable Workflow Tables

```sql
CREATE TYPE workflow_status AS ENUM (
    'running', 'sleeping', 'waiting_signal', 'completed', 'failed', 'cancelled'
);

CREATE TABLE workflow_instances (
    id                  UUID PRIMARY KEY,
    workflow_type       TEXT NOT NULL, -- e.g. 'bill_payment_saga', 'doc_expiry_radar', 'connector_delivery', 'takeout_import'
    dedupe_key          TEXT UNIQUE,   -- Prevents duplicate active sagas per item/event
    owner_id            UUID NOT NULL REFERENCES principals(id),
    subject_item_id     UUID REFERENCES items(id) ON DELETE CASCADE,
    status              workflow_status NOT NULL DEFAULT 'running',
    current_step        TEXT NOT NULL,
    state_json          JSONB NOT NULL,
    wake_at             TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    lease_worker_id     TEXT,
    lease_expires_at    TIMESTAMPTZ,
    attempt             INT NOT NULL DEFAULT 0,
    max_attempts        INT NOT NULL DEFAULT 8,
    origin_trace_id     CHAR(32) NOT NULL, -- Links future timer spans back to original mobile scan!
    origin_span_id      CHAR(16) NOT NULL,
    last_error          TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_wf_runnable ON workflow_instances (wake_at)
    WHERE status IN ('running', 'sleeping');

-- Memoized deterministic step journal + incoming human/webhook signals
CREATE TABLE workflow_journal (
    id              BIGSERIAL PRIMARY KEY,
    workflow_id     UUID NOT NULL REFERENCES workflow_instances(id) ON DELETE CASCADE,
    entry_kind      TEXT NOT NULL CHECK (entry_kind IN ('step_completed', 'timer_set', 'signal_received', 'error_retry')),
    step_or_signal  TEXT NOT NULL,
    payload_json    JSONB NOT NULL DEFAULT '{}'::jsonb,
    trace_id        CHAR(32) NOT NULL,
    recorded_at     TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
```

### 1.2 Execution Mechanics
- **Sub-Millisecond Dispatch + Poll Fallback:** Enqueuing or signaling a workflow executes `NOTIFY zenbeel_wf_wakeup, '<workflow_id>'` inside the same `sqlx` transaction that saves the item or signal. Workers listen via `PgListener` and acquire leases using:
  ```sql
  SELECT * FROM workflow_instances
  WHERE status IN ('running', 'sleeping')
    AND wake_at <= NOW()
    AND (lease_expires_at IS NULL OR lease_expires_at < NOW())
  ORDER BY wake_at ASC
  FOR UPDATE SKIP LOCKED
  LIMIT $1;
  ```
- **Heartbeat & Crash Recovery:** Active steps renew `lease_expires_at` every `15s`. If a node loses power mid-import or mid-OCR, another worker reclaims the expired lease and replays completed memoized steps from `workflow_journal` without duplicating side effects.
- **OpenTelemetry Span Linking:** Whenever a sleeping timer wakes days or months later, `zenbeel-workflow` starts a new root trace span with an explicit **OTel Span Link** pointing to `(origin_trace_id, origin_span_id)` so ClickStack displays the causal chain from the original camera scan to the payment notification.

---

## 2. Core Life Sagas & Reminder Schedules

1. **`BillPaymentLifecycle` (Utility Bills, Property Tax, Tuition, Credit Statements):**
   - Triggered automatically when AI extracts a `due_date` on an unpaid bill (`utility_bill` / `invoice`).
   - Computes IANA-timezone-aware reminder milestones (`9:00 AM` local user time at `due_date - 7d`, `due_date - 2d`, `due_date`, and `due_date + 1d Overdue`).
   - Waits concurrently on timers and external human signals:
     - `signal::mark_paid { paid_at, payment_receipt_item_id?, amount_minor }` -> links optional payment confirmation receipt, writes/reconciles the `zenbeel-ledger` entry, and completes workflow.
     - `signal::snooze { duration }` -> shifts `wake_at` cleanly.
   - Supports recurring `RRULE` schedules (e.g., monthly rent or quarterly tax installments).

2. **`DocumentExpiryRadar` (Passports, Visas, Driver's Licenses, Certifications, Warranties):**
   - Triggered when AI detects `expiry_date` on `identity_doc`, `certificate`, or `warranty`.
   - Default lead-time cascade:
     - Passports / Visas: `180 days`, `90 days`, `30 days` before expiry.
     - Driver's Licenses / Certificates / Insurance: `60 days`, `30 days`, `7 days`.
     - Hardware / Appliance Warranties: `30 days` before warranty expiration (*"Check hardware health before coverage ends"*).

3. **`TimedShareExpiryWorkflow` / `TakeoutImportSaga` / `ConnectorDeliverySaga` / `SocialPublishWorkflow`:**
   - All run on the exact same `zenbeel-workflow` engine for unified observability and zero operational sprawl.

---

## 3. Pluggable Multi-Channel Notification Router (`crates/zenbeel-notify`)

Users configure per-category routing preferences (e.g., *Bills -> Push + Telegram + Email; Circle Comments -> Push only; Failed Office Webhooks -> Slack + Push*):

```rust
#[async_trait::async_trait]
pub trait NotificationChannel: Send + Sync {
    fn channel_kind(&self) -> ChannelKind;
    async fn send(&self, msg: &RenderedNotification, creds: &DecryptedChannelConfig) -> Result<DeliveryReceipt, NotifyError>;
}
```

### Supported Channels & Actionable Callbacks
1. **Native Mobile Push (`APNs` & `FCM` / `UnifiedPush`):**
   - Self-hosted servers either use direct APNs/FCM credentials OR forward an end-to-end encrypted wakeup payload (`item_id` omitted or encrypted with device public key) through a stateless open-source `zenbeel-push-relay` for official App Store / Play Store builds, plus **UnifiedPush** support for de-Googled Android devices.
   - Interactive push actions on iOS & Android: `Mark Paid`, `Snooze 24h`, `Approve Invoice Webhook`.
2. **Web Push (`RFC 8030` + `VAPID` ECDSA P-256):** Works directly in Desktop/Mobile browsers without third-party relays.
3. **Email (`SMTP` / `lettre` pure Rust, `MIT OR Apache-2.0`):** Multipart HTML + plain-text emails with signed one-click action links and optional `.ics` calendar attachments for bill due dates.
4. **Telegram Bot Connector (Optional):**
   - Calls `POST https://api.telegram.org/bot<token>/sendMessage` with inline keyboard buttons (`callback_data` signed with HMAC) so tapping **[Mark TEPCO Bill Paid]** inside Telegram directly dispatches `signal::mark_paid` into `zenbeel-workflow`!
5. **WhatsApp Cloud API Connector (Optional):**
   - Sends approved utility template messages via Meta Graph API (`/<phone_number_id>/messages`) and verifies incoming delivery/quick-reply webhooks via `X-Hub-Signature-256` HMAC-SHA256.
6. **Slack Connector (Optional):**
   - Supports both **Incoming Webhooks** (Block Kit rich cards for scanned invoices, budget alerts, and failed deliveries) and **Slack Bot Token (`chat.postMessage` + Interactivity)** with built-in token-bucket rate limiting (`1 msg/sec/channel`) and HTTP `429 Retry-After` respect.
