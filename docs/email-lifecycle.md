# Email lifecycle: sending, tracking, replies, and meeting automation

How an email travels from SalesPilot to a prospect and back again, what each
status actually means, and what has to be configured for each leg to work.

---

## 1. The lifecycle

```
draft → scheduled → sending → sent → delivered → opened → clicked → replied
                                  ↘ bounced / failed / spam (terminal)
```

`Email.current_status` is a cached projection. The authority is the
append-only `email_events` table, and **every** transition goes through
`app/services/email/email_status_resolver.py::next_status`, which enforces
one rule: status never moves backwards, and terminal states are sticky.

| Status | Written by | Requires |
|---|---|---|
| `sent` | `EmailSendingService` after SMTP accepts the message | — |
| `delivered` | Provider delivery webhook | An ESP posting to `/api/v1/webhooks/email/{provider}` |
| `opened` | Tracking pixel fetched by the recipient's mail client | Publicly reachable `API_BASE_URL` |
| `clicked` | Recipient follows a tracked link | Same |
| `replied` | Inbound pipeline matches a real reply to this email | IMAP polling (or an inbound webhook) |
| `bounced` / `spam` / `failed` | Provider webhook, or SMTP rejection | — |

**Plain SMTP produces no `delivered` event.** SMTP accepting a message is not
delivery confirmation, and inventing one would be a fabricated event. A row
therefore goes `sent → opened` unless an ESP with delivery webhooks is wired
up. That gap is honest, not a bug.

### Why "opened" used to fire immediately

The send path persisted the *instrumented* body — the one containing
`<img src=".../api/v1/track/open/{pixel}.png">` — back onto the `Email` row.
The CRM renders stored bodies (lead timeline, inbox thread) through
`sanitizeEmailHtml`, which allows `img`/`src`. So the first teammate to open
the lead fetched the pixel from their own browser, and the endpoint correctly
recorded a real open for a request the recipient never made.

Three independent guards now exist:

1. `EmailSendingService._attempt_send` keeps two bodies apart — `stored_*`
   (content + compliance footer) is persisted; `wire_*` (adds pixel and
   rewritten links) goes to SMTP only.
2. `/api/v1/track/open/...` ignores requests whose `Referer` is our own
   frontend or API origin.
3. `sanitizeEmailHtml` strips any surviving tracking-pixel `<img>` before
   handing HTML to `dangerouslySetInnerHTML`.

Bot/prefetch opens (Apple Mail Privacy Protection, corporate scanners, Gmail's
image proxy) are still recorded as events but flagged `likely_bot` and
excluded from status and metrics — see `_is_likely_bot_open`.

---

## 2. Inbound replies

Outgoing mail leaves over plain SMTP from the organization's own mailbox, so
replies land back in **that same mailbox**. There is no ESP in the path to
call a webhook, which is why the pre-existing
`/api/v1/webhooks/email/inbound/{provider}` route never fired — nothing was
configured to call it.

The working mechanism is IMAP polling of the mailbox already configured for
sending.

```
Prospect replies
   ↓
Lands in the sender mailbox (Gmail / Outlook / custom host)
   ↓
Celery beat: inbox.poll_inbound_mailboxes    (every 60s, all tenants)
   ↓
inbox.poll_inbound_mailbox                   (one task per mailbox)
   ↓  IMAP: UID SEARCH UID <last+1>:*  ·  BODY.PEEK[]  ·  readonly
InboundPollingService
   ↓
parse_raw_message  (RFC 5322: headers, MIME parts, quote stripping)
   ↓
InboundEmailService.ingest_parsed_reply
   ↓
Message row + REPLIED EmailEvent + lead status
   ↓
AI classification  →  interested-reply automation
```

### Configuring a mailbox to receive

Settings → Email Sender → mailbox, or `POST /api/v1/settings/email-sender/mailboxes`:

```json
{
  "name": "Outreach",
  "email_address": "sales@yourdomain.com",
  "host": "smtp.gmail.com", "port": 587,
  "username": "sales@yourdomain.com",
  "password": "<app password>",
  "encryption_type": "starttls",

  "inbound_enabled": true,
  "imap_host": "imap.gmail.com",
  "imap_port": 993,
  "imap_encryption": "ssl",
  "imap_folder": "INBOX"
}
```

`imap_username` / `imap_password` are optional — the SMTP credential is
reused when they are omitted, which is correct for every common provider.
The connection is **verified before the mailbox is saved**; a mailbox that
cannot actually be read is rejected rather than silently receiving nothing.

Common hosts:

| Provider | IMAP host | Port | Encryption | Notes |
|---|---|---|---|---|
| Gmail / Google Workspace | `imap.gmail.com` | 993 | `ssl` | Needs 2FA + an App Password. IMAP must be enabled in Gmail settings. |
| Outlook / Microsoft 365 | `outlook.office365.com` | 993 | `ssl` | Basic auth may be disabled by tenant policy; use an app password or OAuth-enabled relay. |
| Zoho | `imap.zoho.com` | 993 | `ssl` | App-specific password required. |
| Custom / cPanel | `mail.yourdomain.com` | 993 | `ssl` | 143 + `starttls` also supported. |

### Guarantees

- **Never replays your inbox.** The first poll of a newly-connected mailbox
  records the current high-water UID and ingests nothing. Replies are
  observed from the moment you switch inbound on.
- **Never marks your mail as read.** `SELECT` is `readonly=True` and fetches
  use `BODY.PEEK[]`; nothing is moved, flagged or deleted.
- **At-least-once, de-duplicated.** The UID cursor advances only past
  messages that were handled, and ingestion is idempotent on
  `Message.external_message_id` (partial unique index `uq_message_external_id`).
- **Survives mailbox renumbering.** A changed `UIDVALIDITY` re-baselines
  instead of replaying or silently stalling.
- **One tenant cannot block another.** A failing mailbox records
  `inbound_last_error` on its own row and the sweep continues.

### Thread attribution

A reply is matched to the exact email it answers, in this order:

1. `In-Reply-To` → `emails.external_message_id`
2. `References` (newest first) → same
3. Address correspondence — most recent email sent *from* the address the
   reply arrived *at*, *to* the address it arrived *from*
4. Recipient domain → `Organization.domain`, then lead lookup by sender

(1) and (2) are exact, because those Message-IDs were minted by this system
at send time. They work even when the prospect replies from a different
address, and they keep two concurrent campaigns to the same person apart.

For this to work outbound mail must carry the headers — `sender_client`
now sets `Message-ID`, `In-Reply-To` and `References` on every send, and
`EmailSendingService._resolve_thread_headers` builds the chain from prior
emails in the conversation.

A reply attaches to the *original email's* conversation. It never creates a
parallel conversation for a lead that already has one.

### What is not treated as a prospect reply

Out-of-office autoresponders (RFC 3834 `Auto-Submitted`, `X-Autoreply`,
`Precedence: auto_reply`) and bounce notifications (null `Return-Path`) are
stored and shown, but classified at ingest as `out_of_office` /
`not_interested` without consuming an LLM call and without triggering
automation.

---

## 3. AI classification

Every matched reply goes through `AIJobService.run_job` with the
`classify_reply` prompt (no keyword matching), producing:

`interested`, `not_interested`, `meeting_requested`, `needs_follow_up`,
`referral`, `out_of_office`, `spam`, `unsubscribe_request`, `unknown`

Stored on the `Message`: `reply_classification`, `ai_confidence`,
`ai_suggested_action`, `ai_classified_at`, alongside `lead_id`,
`conversation_id`, `organization_id` and `in_reply_to_email_id` (the original
email; the campaign is reachable through its `campaign_lead_id`).

A classification outside the enum is coerced to `unknown` and logged — never
silently guessed at. A failed job leaves the field null, surfacing as
"unclassified".

---

## 4. Interested → meeting proposal

Runs in `inbox.process_interested_reply`, so it works with SalesPilot closed.

```
classification ∈ {interested, meeting_requested}
   ↓  campaign.autonomous_replies?     no → draft only, awaits approval
   ↓  owner's Google Calendar connected?   no → stop, record why
   ↓  REAL free/busy read from that calendar
   ↓  Meeting created (status PROPOSED — never CONFIRMED here)
   ↓  AI writes the reply from the prospect's own words + those slots
   ↓  sent via EmailSendingService (same suppression, limits, threading)
   ↓  CRM activity recorded
```

`autonomous_replies` is **per campaign and defaults to `false`**. With it off
the proposal is still generated, but as a DRAFT in the outbox for a human to
approve. Unattended outbound mail is opt-in.

Two deliberate refusals:

- **Availability is never synthesized.** No connected calendar ⇒ the
  automation stops and records `meeting_proposal_blocked` with the reason,
  so the timeline explains the absence.
- **A meeting is never auto-confirmed.** It becomes `CONFIRMED` (and creates
  the Google Calendar event) only when the prospect picks a slot on the
  public booking page — the only point a human actually agreed to a time.

---

## 5. Google Calendar

### Google Cloud setup

1. Enable the **Google Calendar API** on the project.
2. OAuth consent screen: add scopes
   `calendar.events`, `calendar.freebusy`, `userinfo.email`, `openid`.
   While the app is in *Testing*, every connecting account must be listed as
   a Test User or consent fails.
3. Credentials → **OAuth client ID** → *Web application*.
4. Authorized redirect URI must match `GOOGLE_CALENDAR_REDIRECT_URI`
   **exactly** — scheme, host, port, path, no trailing slash:
   `https://<api-domain>/api/v1/integrations/google-calendar/callback`

### Why connecting used to fail

Two independent causes, both fixed:

1. **`include_granted_scopes="true"`.** With incremental authorization Google
   returns every scope the account previously granted this client. `oauthlib`
   treats any difference between requested and returned scopes as fatal
   (`Warning: Scope has changed from ... to ...`), which the callback caught
   and flattened into a generic `connection_failed`. The flow now requests
   exactly its own scopes, and `OAUTHLIB_RELAX_TOKEN_SCOPE=1` is set as a
   belt-and-braces guard against Google's `openid` expansion.
2. **The callback required a session cookie.** Google's redirect is a
   cross-site top-level navigation, so whether the cookie is attached is at
   the mercy of browser SameSite/ITP behaviour — and when dropped,
   `get_current_user` rejected the request before any handler ran. Identity
   now travels in the signed, short-lived `state` token
   (`create_oauth_state_token`), which is server-issued and HMAC-verified,
   and is a stronger assertion than the cookie was. The state nonce is still
   cross-checked against its cookie whenever the browser does send it.

Failures now redirect with a specific reason — `not_configured`,
`invalid_state`, `access_denied`, `connection_failed` — and the underlying
provider error is logged at `google_calendar_token_exchange_failed`.

Tokens are encrypted at rest (`access_token_encrypted` /
`refresh_token_encrypted`) on a user-level `Integration` row and never leave
the backend; refresh happens inside `googleapiclient` and the rotated access
token is persisted by `calendar_client`.

---

## 6. Configuration reference

New and inbound-relevant settings:

| Variable | Default | Purpose |
|---|---|---|
| `API_BASE_URL` | `http://localhost:8000` | Origin embedded in tracking pixel + click URLs. **Must be publicly reachable** or opens/clicks are never recorded. |
| `FRONTEND_URL` | `http://localhost:3000` | Unsubscribe/booking links; also treated as first-party for pixel-referer filtering. |
| `EMAIL_OPEN_BOT_WINDOW_SECONDS` | `5` | Fast-after-send window used with a scanner-like UA to flag bot opens. |
| `EMAIL_OPEN_DEDUPE_WINDOW_SECONDS` | `300` | Repeated pixel fires inside this window count as one open. |
| `EMAIL_WEBHOOK_SIGNING_SECRET` | derived from JWT key | HMAC secret for the `generic` delivery-webhook scheme. Set explicitly in production. |
| `INBOUND_EMAIL_BASIC_AUTH_PASSWORD` | unset | Password for the Postmark inbound webhook. Unset ⇒ that provider is rejected outright. |
| `GOOGLE_CALENDAR_CLIENT_ID` | unset | OAuth client id. Unset ⇒ "Connect" shows `not_configured`. |
| `GOOGLE_CALENDAR_CLIENT_SECRET` | unset | OAuth client secret. |
| `GOOGLE_CALENDAR_REDIRECT_URI` | `http://localhost:8000/api/v1/integrations/google-calendar/callback` | Must match Google Console exactly. |
| `MEETING_PROPOSAL_WINDOW_DAYS` | `10` | Days scanned for open slots. |
| `MEETING_BUSINESS_HOURS_START` / `_END` | `9` / `17` | Business-hours window for proposals. |

Per-mailbox IMAP settings live on the mailbox row, not in env — see §2.

### Production requirements

- **`worker` and `beat` must both be running.** Inbound polling, AI
  classification and the reply automation are Celery tasks; with only the API
  deployed, no reply is ever fetched. The `inbox` queue must be in the
  worker's `-Q` list:
  `-Q ai,research,email,sending,metrics,inbox,meetings,campaigns,analytics,billing,verification,enrichment,crm,celery`
- **`API_BASE_URL` must be public** for open/click tracking to function.
- **Outbound port 993 (or 143) must be open** from the worker to the mail
  host; managed platforms occasionally restrict egress.
- **Run `alembic upgrade head`** — revision `d5b1f7e3c9a2` adds
  `campaigns.autonomous_replies` and the threading indexes.
- Poll cadence is 60s; expect a reply to surface within about a minute.
