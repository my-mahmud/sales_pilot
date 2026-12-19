# Email Sending Service — Google Workspace Cold-Email Engine

Step-by-step plan for turning SalesPilot into a cold-email tool similar to Instantly, Smartlead or Lemlist. It sends from Google Workspace inboxes you own, receives replies, tracks opens and clicks, handles unsubscribes and bounces, and monitors each inbox's health.

> Prices are list prices as of mid-2026 in USD. Check each vendor's pricing page before you buy, because prices change.

---

## 0. TL;DR — the recommended setup

| Decision | Recommendation | Why |
|---|---|---|
| Where mail is sent from | **Google Workspace inboxes on secondary domains** (e.g. `getsalespilot.com`, `trysalespilot.com`), never your main domain | If a cold domain gets burned, your main domain's email keeps working |
| How SalesPilot connects to Gmail | **Gmail API with a service account + domain-wide delegation** (your own Workspace). Add **per-user OAuth** later when customers connect their own inboxes | No app passwords and no per-inbox login. One admin approval covers every inbox. Google is phasing out password-based access |
| How replies come in | **Gmail API push (Pub/Sub `watch`)**, with `history.list` polling as a fallback. Keep the existing IMAP poller for non-Google mailboxes | Replies arrive within seconds instead of 60s polling, and you get Gmail's own `threadId` |
| Warmup | **Buy it** (Instantly / Smartlead / a warmup-only tool). Don't build it | Warmup only works with a network of thousands of real inboxes. A pool of your own 10 inboxes looks fake to Gmail |
| Volume per inbox | **30–40 cold emails/day** (including follow-ups) after a 3–4 week ramp | This is the industry-safe ceiling. Gmail's hard limit (2,000/day) is not a target |
| Tracking | **Custom tracking domain per sending domain**, open tracking **off by default**, click tracking off for step 1 | Shared tracking domains and pixels are spam signals |
| Unsubscribe | `List-Unsubscribe` + `List-Unsubscribe-Post` (one-click, RFC 8058) headers **plus** the existing footer link | Gmail and Yahoo require this, and it shows a native "Unsubscribe" button instead of a "Report spam" click |

**Starting cost for a small setup (3 domains × 3 inboxes = 9 inboxes, about 300 cold emails/day): about $115–$130/month.** The full breakdown is in [§11](#11-costs).

---

## 1. What already exists in SalesPilot (don't rebuild it)

| Capability | Where | Status |
|---|---|---|
| SMTP sending per mailbox, with Message-ID / In-Reply-To / References threading | `apps/api/app/services/email/sender_client.py`, `email_sending_service.py` | ✅ Works |
| Multiple mailboxes per org (stored as `Integration` rows), default mailbox, per-mailbox daily limit | `services/email/email_sender_settings_service.py` | ✅ Works |
| Campaigns / sequences, send windows, stop on reply/unsubscribe/bounce | `services/campaigns/*` | ✅ Works. **One mailbox per campaign** (no rotation) |
| Open pixel + click redirect, bot/MPP open filtering, self-open guard | `services/email/email_tracking_service.py`, `api/v1/track.py` | ✅ Works. Uses the API domain for tracking (no custom tracking domain) |
| Unsubscribe page (link in footer) | `api/v1/unsubscribe.py` | ✅ Works. **No `List-Unsubscribe` header** |
| Lead suppression (unsubscribe / complaint / AI "unsubscribe" reply) | `services/lead_suppression.py` | ✅ Lead-level only. **No address/domain blocklist** that survives re-import |
| Hard-bounce suppression | `email_tracking_service._handle_bounce` | ⚠️ Fires only from an ESP webhook. Gmail sends no webhooks, so it **never fires today** |
| Reply ingestion (IMAP poll every 60s), threading, AI classification, meeting proposals | `services/communication/*`, see `docs/email-lifecycle.md` | ✅ Works |
| Email verification (Reacher, Hunter) | `services/verification/*` | ✅ Works. Reacher needs outbound port 25, which AWS blocks by default |
| Google OAuth (Calendar) | `services/calendar/google_oauth.py` | ✅ The same Google Cloud project can be reused |

**What's missing to match the cold-email tools:**

1. Gmail API connection (service account / OAuth) instead of SMTP + app password
2. Push-based reply detection for Gmail
3. One-click unsubscribe headers and a global suppression list
4. Bounce detection from Gmail's bounce messages (DSN parsing)
5. **Inbox rotation**: a campaign sends from a pool of inboxes
6. Ramp-up schedules, randomized send gaps, per-domain caps
7. Spintax / variants, and a plain-text mode
8. Custom tracking domains
9. Inbox and domain health monitoring (DNS checks, bounce/spam rates, auto-pause, Postmaster Tools)
10. Unified inbox ("Unibox") across all mailboxes
11. Warmup integration

The phases below add these in an order where each one is useful by itself.

---

## 2. How the big tools do it (the model to copy)

```
             ┌──────────────── SalesPilot ─────────────────┐
 Leads ─────►│ Campaign ─► Scheduler ─► Inbox pool picker  │
             │                 │            │ (rotation,    │
             │                 │            │  limits, ramp,│
             │                 │            │  health)      │
             │                 ▼            ▼               │
             │        Render (spintax, vars, footer,        │
             │        List-Unsubscribe, tracking domain)    │
             │                 │                            │
             └─────────────────┼────────────────────────────┘
                               ▼
                 Gmail API users.messages.send  (per inbox)
                               │
                               ▼
                       Prospect's inbox
                               │ reply / bounce / unsubscribe
                               ▼
  Gmail ──► Pub/Sub topic ──► /webhooks/gmail/push ──► history.list
                               │
                               ▼
     Inbound pipeline: reply │ bounce (DSN) │ auto-reply │ unsubscribe
                               │
                               ▼
     Lead status, sequence stop, suppression, Unibox, AI classification,
     inbox health metrics, auto-pause
```

Core rules every serious tool follows:

- **Many inboxes, low volume each.** 30–40/day/inbox × many inboxes, never 500/day from one.
- **2–3 inboxes per domain**, many domains. A domain's reputation is shared by its inboxes.
- **Humanlike sending:** random 2–10 minute gaps, business hours in the prospect's timezone, no bursts.
- **Follow-ups stay in the same thread** from the same inbox.
- **Stop sending at the first problem signal:** a bounce rate over 3%, spam complaints, or a blacklist listing.
- **Warmup runs all the time** in the background, even after ramp-up (lower volume).

---

## 3. Phase 0 — Domains, Workspace and DNS (manual, you do this)

### 3.1 Plan the capacity

```
inboxes_needed = ceil( emails_per_working_day / 35 )
domains_needed = ceil( inboxes_needed / 3 )
emails_per_working_day ≈ (new_prospects_per_month × steps_in_sequence) / 21
```

Example: 1,000 new prospects/month × 3 steps = 3,000 emails/month → about 143/day → **5 inboxes → 2 domains**. Add one spare domain so you can rotate if one burns, which gives **3 domains × 2–3 inboxes**.

### 3.2 Buy secondary domains

- Use variants of the brand: `getbrand.com`, `trybrand.com`, `brandhq.com`, `brand-mail.com`. Stick to **.com** and avoid cheap TLDs (`.xyz`, `.top`, `.click`), which start with poor reputation.
- Registrar: Cloudflare Registrar (at-cost, about $10.50/yr .com), Porkbun or Namecheap (about $10–14/yr).
- **Redirect each domain** (HTTP 301) to your main website, so anyone who types the domain lands on the real site.
- Wait. Domains younger than about 2 weeks have little reputation. Buy them early.

### 3.3 Google Workspace

1. Create **one** Workspace account. Add each secondary domain as a **secondary domain** (Admin → Account → Domains → Manage domains → Add a domain), not a "user alias domain". Each inbox needs its own user on its own domain.
2. Create users: 2–3 per domain, with **real-looking names** (`mahmud@getbrand.com`, `m.karim@getbrand.com`). Avoid `sales@`, `info@`, `outreach@`.
3. For each user: set a profile photo, a signature, and fill out the name. Send and receive a few normal emails by hand in week 1.
4. Plan: **Business Starter** is enough. Each user is a paid seat.

### 3.4 DNS records (per sending domain)

Copy-paste, replacing `getbrand.com` and the report address.

| Type | Host | Value | Notes |
|---|---|---|---|
| MX | `@` | `1 smtp.google.com` | Google's current single-MX record |
| TXT (SPF) | `@` | `v=spf1 include:_spf.google.com ~all` | Only **one** SPF record per domain. If you add another sender later, merge the includes into this one |
| TXT (DKIM) | `google._domainkey` | *(generated in Admin → Apps → Google Workspace → Gmail → Authenticate email → 2048-bit → Start authentication)* | Click **Start authentication** after the DNS record propagates |
| TXT (DMARC) | `_dmarc` | `v=DMARC1; p=none; rua=mailto:dmarc@yourmaindomain.com; adkim=r; aspf=r` | Start with `p=none`. Move to `p=quarantine` after 2–4 clean weeks |
| CNAME (tracking) | `track` | `track.salespilot-api-host.com` *(your API's tracking host; see Phase 6)* | Custom tracking domain, so links don't share one domain across every customer |
| URL redirect | `@` / `www` | 301 → `https://yourmaindomain.com` | Via the registrar or Cloudflare page rule |

Verify with `dig TXT getbrand.com`, `dig TXT google._domainkey.getbrand.com` and `dig TXT _dmarc.getbrand.com`, or with MXToolbox. Then send a test to [mail-tester.com](https://www.mail-tester.com) and aim for **10/10**.

### 3.5 Google Postmaster Tools

Add every sending domain at <https://postmaster.google.com> and verify with a TXT record. It shows domain reputation and spam rate once volume to Gmail users is high enough. Phase 8 reads this data through its API.

### 3.6 Warmup (start right away, before any cold sending)

Connect every inbox to the warmup tool you choose ([§10](#10-phase-9--warmup)) and let it run **14–21 days** before the first cold email. Keep it running afterwards.

### 3.7 Ramp-up schedule (enforced in code in Phase 4)

| Week | Cold emails / inbox / day |
|---|---|
| 1–2 | 0 (warmup only) |
| 3 | 10 |
| 4 | 20 |
| 5 | 30 |
| 6+ | 35–40 (max) |

---

## 4. Phase 1 — Connect Gmail through the Gmail API

### 4.1 Pick the auth model

| Option | Use for | Google review needed? | Notes |
|---|---|---|---|
| **A. Service account + domain-wide delegation (DWD)** | **Your own Workspace** (start here) | No | A Workspace admin approves the scopes once, and the app can then act as any user in that Workspace. Adding an inbox is just typing its address |
| **B. OAuth per user, app set to "Internal"** | Only users inside your Workspace | No | Each inbox owner clicks "Connect Google" once. Simpler than DWD, but a refresh token per inbox |
| **C. OAuth per user, app set to "External"** | Customers connecting **their** inboxes (SaaS) | **Yes.** `gmail.modify` / `gmail.readonly` are **restricted** scopes, which need Google verification **plus a CASA security assessment** (yearly) | `gmail.send` alone is only "sensitive", but you can't read replies with it. Budget weeks and money (see [§11](#11-costs)) |
| D. SMTP/IMAP + app password (current) | Fallback / non-Google hosts | No | Works while the Workspace admin allows app passwords. Fragile: a password reset silently breaks it. Keep it for Zoho, cPanel and others |

**Do A now. Add C when you sell inbox-connection to customers.** Until C is approved, customers can still use D, or connect through an Internal app in their own Google Cloud project (advanced).

### 4.2 Google Cloud setup (manual, one-time). Reuse the project used for Calendar.

1. Google Cloud Console → APIs & Services → **Enable APIs**: `Gmail API`, `Cloud Pub/Sub API`, and optionally `Gmail Postmaster Tools API`.
2. IAM & Admin → Service Accounts → **Create**: `salespilot-gmail`. No project roles are needed.
3. Open it → Keys → **Add key → JSON**. Download it. **This file is a master key to every inbox: never commit it.** Store it as a secret (AWS Secrets Manager / SSM, or an env var holding the base64 JSON).
4. Copy the service account's **Client ID** (numeric).
5. **Google Admin console** (admin.google.com) → Security → Access and data control → API controls → **Manage Domain Wide Delegation** → Add new:
   - Client ID: *(from step 4)*
   - Scopes (comma-separated):
     ```
     https://www.googleapis.com/auth/gmail.send,https://www.googleapis.com/auth/gmail.modify,https://www.googleapis.com/auth/gmail.settings.basic
     ```
     `gmail.modify` covers reading, labels and `watch`. `gmail.settings.basic` lets the app read and set signatures and send-as.

### 4.3 Env vars (add to `apps/api/.env` and to the prod secrets)

```env
# Gmail API (service account + domain-wide delegation)
GMAIL_SA_JSON_B64=            # base64 of the downloaded JSON key
GMAIL_PUBSUB_TOPIC=projects/<gcp-project-id>/topics/gmail-inbound
GMAIL_PUSH_AUDIENCE=https://api.yourdomain.com/api/v1/webhooks/gmail/push
GMAIL_PUSH_SA_EMAIL=gmail-push@<gcp-project-id>.iam.gserviceaccount.com
```

### 4.4 Code changes (outline)

Add to `pyproject.toml`: `google-api-python-client`, `google-auth` (already present if Calendar uses it).

**Mailbox model.** Mailboxes are `Integration` rows. Add fields to the mailbox config:

```
provider            smtp | gmail_api | microsoft_graph
auth_type           app_password | service_account | oauth
gmail_history_id    last processed history id (string)
watch_expires_at    datetime
status              active | warming | paused | error | disconnected
paused_reason       text (bounce_rate, auth_error, blacklist, manual …)
ramp_started_at     date  (drives the ramp-up schedule)
daily_limit         int   (existing per-mailbox limit; ramp caps it)
sending_domain_id   FK → sending_domains (new table, Phase 8)
```

**New sender client.** Implement the same interface as `SenderClient` in `sender_client.py`, so `EmailSendingService` doesn't change:

```python
# apps/api/app/services/email/gmail_api_client.py
import base64, json
from google.oauth2 import service_account
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.send",
          "https://www.googleapis.com/auth/gmail.modify"]

def _gmail_for(user_email: str, sa_info: dict):
    creds = service_account.Credentials.from_service_account_info(sa_info, scopes=SCOPES)
    creds = creds.with_subject(user_email)        # act as that inbox
    return build("gmail", "v1", credentials=creds, cache_discovery=False)

class GmailApiSenderClient:
    async def send(self, message: "EmailMessage", *, thread_id: str | None = None) -> dict:
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
        body = {"raw": raw}
        if thread_id:
            body["threadId"] = thread_id         # keeps follow-ups in the Gmail thread
        # googleapiclient is sync → run in a thread (asyncio.to_thread)
        return self._svc.users().messages().send(userId="me", body=body).execute()
        # returns {"id": ..., "threadId": ...} → store both on the Email row
```

- Keep building the MIME message with the existing `_build_message` (headers, threading, HTML+text).
- Store `gmail_message_id` and `gmail_thread_id` on `Email`. Follow-ups pass `threadId` **and** the existing `In-Reply-To`/`References`.
- `get_sender_client()` picks `GmailApiSenderClient` when `provider == "gmail_api"`.
- Handle errors: `401/403` → mailbox `status=error, paused_reason=auth_error`. `429 / rateLimitExceeded` → retry with backoff. `400 failedPrecondition` → don't retry.
- **Connect flow (UI):** Settings → Email Sender → "Add Google Workspace inbox" → enter the email → backend calls `users.getProfile` as that user to prove delegation works → saves the mailbox.

Sent mail now shows up in the inbox's **Sent** folder like a human's email, which is good for deliverability and for the inbox owner.

### 4.5 Gmail API limits to respect

| Limit | Value |
|---|---|
| Workspace sending limit per user | 2,000/day (hard). Recipients per message count. **Not a target** |
| Unique external recipients per user per day | 3,000 |
| Gmail API quota per user | 250 quota units/second (`messages.send` = 100 units) |
| Project quota | about 1.2M units/minute. Not a concern at this scale |

---

## 5. Phase 2 — Receiving: replies, bounces, auto-replies

### 5.1 Push notifications (Pub/Sub)

Manual setup:

1. Cloud Console → Pub/Sub → **Create topic** `gmail-inbound`.
2. Topic → Permissions → add principal `gmail-api-push@system.gserviceaccount.com` with role **Pub/Sub Publisher**. This is required: it's what lets Gmail publish to your topic.
3. Create a service account `gmail-push` (no roles) for signing the push requests.
4. **Create subscription** → type **Push** → endpoint `https://api.yourdomain.com/api/v1/webhooks/gmail/push` → enable **authentication** with service account `gmail-push` and audience = the same URL → ack deadline 30s → retry policy: exponential backoff.

Code:

```
POST /api/v1/webhooks/gmail/push
  1. Verify the Google-signed JWT in the Authorization header
     (google.oauth2.id_token.verify_oauth2_token, audience = GMAIL_PUSH_AUDIENCE,
      email == GMAIL_PUSH_SA_EMAIL). Reject otherwise.
  2. Decode message.data (base64 JSON) → {emailAddress, historyId}
  3. Enqueue celery task inbox.sync_gmail_mailbox(email_address) and return 204 at once
     (never do the work inside the webhook; Pub/Sub retries slow endpoints)

inbox.sync_gmail_mailbox(mailbox)          # with a Redis lock per mailbox
  history.list(startHistoryId=mailbox.gmail_history_id,
               historyTypes=["messageAdded"], labelId="INBOX")
  → for each new message id: messages.get(format="raw")
  → reuse parse_raw_message + InboundEmailService.ingest_parsed_reply
  → save the newest historyId
  → if 404 (historyId too old): re-baseline to the current historyId (same idea as the
    existing UIDVALIDITY handling) and do a 7-day messages.list catch-up search
```

Celery beat additions:

| Task | Schedule | Purpose |
|---|---|---|
| `inbox.renew_gmail_watches` | daily | Call `users.watch(topicName=..., labelIds=["INBOX"])` for every Gmail mailbox. **A watch expires after 7 days.** Renew daily and store `watch_expires_at` |
| `inbox.poll_gmail_fallback` | every 5 min | `history.list` for every mailbox, in case a push was lost. Cheap and idempotent |

The existing `Message.external_message_id` unique index keeps everything deduplicated.

### 5.2 What to do with each inbound message

| Detected as | How to detect | Action |
|---|---|---|
| **Real reply** | Matches by `threadId` / In-Reply-To / References / address (existing logic) | Existing pipeline: stop the sequence, mark the lead `replied`, AI classification, Unibox |
| **Hard bounce** | From `mailer-daemon@googlemail.com` / `postmaster@`, `Content-Type: multipart/report; report-type=delivery-status`, `Status: 5.x.x` in the `message/delivery-status` part | Write a `bounced` EmailEvent on the original email (match by `X-Failed-Recipients` / the original Message-ID in the attached headers) → `_handle_bounce(type="hard")` → suppress the address. **Today these get classified as `not_interested`. Route them here instead** |
| **Soft bounce** | `Status: 4.x.x` (mailbox full, greylisting) | Record the event. Retry once after 24h. After 3 soft bounces, treat it as hard |
| **Auto-reply / OOO** | Existing RFC 3834 checks | Existing behavior. Optionally pause the lead's sequence until the return date the AI extracts |
| **Unsubscribe by reply** | AI class `unsubscribe_request` (exists) | Existing `suppress_lead` + global suppression (Phase 3) |
| **Spam complaint** | Gmail sends no complaint reports (no feedback loop). Watch Postmaster Tools spam rate instead | See Phase 8 |

Also: when the Gmail API send call itself fails for one recipient (`invalidArgument` on the address), mark the email `failed` right away.

---

## 6. Phase 3 — Unsubscribe & suppression (compliance)

### 6.1 Headers (add in `_build_message`)

```python
unsubscribe_url = f"{API_PUBLIC_URL}/api/v1/unsubscribe/{token}"   # existing token
message["List-Unsubscribe"] = f"<{unsubscribe_url}>, <mailto:unsubscribe@{sending_domain}?subject=unsubscribe-{token}>"
message["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
```

- Add `POST /api/v1/unsubscribe/{token}` that unsubscribes **with no confirmation page** (RFC 8058: the mailbox provider POSTs `List-Unsubscribe=One-Click`). Keep the existing GET page for humans.
- The `mailto:` variant: replies to `unsubscribe@` land in an inbox you control. Either route that address to one monitored mailbox, or drop the mailto and keep only the URL.
- Keep the plain footer line in the body ("Not interested? Reply 'unsubscribe' or [click here]"). Many cold senders use a soft text opt-out in step 1. The header still has to be present.

### 6.2 Global suppression list (new table)

Lead-level suppression isn't enough. When the same person is re-imported as a new lead, or appears in another list, they would get emailed again.

```
suppressions
  id, organization_id
  type            email | domain
  value           lowercased email or domain
  reason          unsubscribed | hard_bounce | complaint | manual | do_not_contact
  source_email_id nullable
  created_at
  UNIQUE (organization_id, type, value)
```

- `suppress_lead` also inserts `(email, reason)`.
- `EmailSendingService` suppression check: refuse if the address **or** its domain is in `suppressions`. Do the check at **send time**, not only at enrollment.
- CSV import marks suppressed rows as "skipped – suppressed".
- UI: Settings → Suppression list (search, add an email or domain, bulk upload, export).

### 6.3 Legal checklist

- **CAN-SPAM (US):** a real physical postal address in the footer, an honest From and Subject, opt-out honored within 10 business days (do it instantly).
- **GDPR / UK PECR (EU/UK B2B):** legitimate-interest basis, an opt-out in every email, a privacy notice link, data source disclosed on request, delete on request. See `docs/crm/privacy-retention.md`.
- **CASL (Canada):** stricter, with implied consent only in narrow cases. Consider excluding Canadian leads by default.
- **Google & Yahoo bulk-sender rules** (and Microsoft's for Outlook.com): SPF + DKIM + DMARC, one-click unsubscribe, spam rate **< 0.3%** (aim for < 0.1%). They formally apply at 5,000+/day to their users, but follow them at any volume.

---

## 7. Phase 4 — Sending engine: rotation, ramp-up, humanlike pacing

### 7.1 Inbox pool per campaign

```
campaign_mailboxes
  campaign_id, mailbox_id, weight (default 1), active
```

- Campaign settings: choose several inboxes (or "all healthy inboxes with tag X").
- **Step 1:** the picker chooses the inbox with the **most remaining capacity today** among healthy ones (ties are broken randomly). Store it on the campaign-lead.
- **Steps 2+:** always the **same inbox** as step 1, in the same thread (`threadId`). If that inbox is paused, wait (up to N days), then optionally fail over to another inbox as a **new thread**.

### 7.2 Capacity per inbox per day

```
cap_today = min(
    mailbox.daily_limit,                                  # user setting, e.g. 40
    ramp_cap(days_since(mailbox.ramp_started_at)),        # §3.7 table
    plan_entitlement_remaining,                           # existing billing check
)
if mailbox.status != "active": cap_today = 0
```

Optional: a per-domain cap (sum across its inboxes) of about 120/day.

### 7.3 Pacing

- Replace "send everything due at window start" with a **per-inbox token schedule**. Spread `cap_today` across that inbox's send window with **random gaps** (e.g. `uniform(min_gap, max_gap)`, defaulting to 3–9 minutes).
- Send window in the **prospect's timezone** (already supported through `send_window.py`), plus weekdays only by default.
- Never send two emails from different inboxes on the same domain to the same company within an hour (spreading out the same recipient domain).
- Implement it as a Celery beat task `sending.dispatch_tick` every minute: for each active inbox whose `next_send_at <= now`, pop one due email → send → set `next_send_at = now + random_gap`. Use a Redis lock per inbox, so two workers never double-send.

### 7.4 Content features

| Feature | Notes |
|---|---|
| **Spintax** | `{Hi|Hello|Hey} {{first_name}}`. Expand per lead, deterministically (seeded by lead id), so a re-render gives the same text |
| **A/B variants per step** | 2–4 variants. Assign evenly and report reply rate per variant |
| **Plain-text mode** (recommended default for cold) | No HTML or images. Send `text/plain` only, or minimal HTML. Better inbox placement |
| **Link limits** | Warn at more than 1 link in step 1, and on URL shorteners (bit.ly) and attachments |
| **Spam-word linter** | Warn on "free", "guarantee", "$$$", all caps, too many exclamation marks |
| **Signature** | Pulled from Gmail (`users.settings.sendAs.get`), so it matches the inbox |

---

## 8. Phase 5 — Tracking (opens, clicks), done safely

Already built: pixel, click redirect, bot/MPP filtering, self-open guard. Changes:

1. **Custom tracking domain per sending domain.** `track.getbrand.com` CNAMEs to your API host. The API must serve TLS for that host:
   - Simplest: put the API behind **Cloudflare** (proxied CNAME, free SSL), or use **Caddy** with on-demand TLS for customer domains.
   - Store `tracking_domain` on `sending_domains`. Rewrite pixel and link URLs to `https://track.getbrand.com/api/v1/track/...`.
   - Verify: the backend resolves the CNAME and fetches `https://track.getbrand.com/api/v1/health` before enabling it.
2. **Per-campaign toggles:** `track_opens` (default **off**), `track_clicks` (default **off for step 1**).
3. **Metrics to show:** sent, delivered (= sent − bounced), **reply rate (main KPI)**, positive reply rate, bounce rate, unsubscribe rate, open rate (with a note that it's an estimate because of Apple MPP and image proxies).

Open tracking adds a remote image, and that is a spam signal. Reply rate is the metric that matters, and you can measure it exactly.

---

## 9. Phase 6–8 — Health monitoring, auto-pause, Unibox

### 9.1 `sending_domains` table + DNS checker

```
sending_domains
  id, organization_id, domain, tracking_domain
  spf_ok, dkim_ok, dmarc_ok, dmarc_policy, mx_ok
  blacklisted (bool), blacklist_details jsonb
  postmaster_reputation (HIGH | MEDIUM | LOW | BAD | null), postmaster_spam_rate
  last_checked_at
```

- Celery `deliverability.check_domains` runs every 6h and uses `dnspython` to check SPF includes Google, that `google._domainkey` exists, the DMARC record, and MX.
- Blacklist check: query DNSBLs (e.g. Spamhaus DBL for the domain, Spamcop). Spamhaus requires a free **DQS key** for non-public-resolver use. Or use the MXToolbox API (paid) to keep it simple.
- **Postmaster Tools API** (`gmailpostmastertools.googleapis.com`): read daily `domainReputation` and `userReportedSpamRatio`. It only has data once you send enough to Gmail users, so treat `null` as "no data".

### 9.2 Inbox health score and auto-pause

Compute per inbox over a rolling 7 days:

| Signal | Threshold → action |
|---|---|
| Hard bounce rate | > 3% → **pause inbox**, alert |
| Spam rate (Postmaster, domain) | > 0.1% → alert. > 0.3% → **pause all inboxes on the domain** |
| Domain on blacklist | **pause domain**, alert |
| Auth/API errors | 3 in a row → `status=error`, alert "reconnect" |
| Reply rate | < 0.5% over 200+ sends → warning: "copy or targeting problem, or landing in spam" |
| DNS record missing | Block sending on that domain until fixed |

Show this on a **Deliverability** page: inboxes (status, today sent/cap, ramp day, warmup status, 7-day bounce/reply), domains (DNS ticks, reputation, blacklist), alerts. Use the existing notifications module for alerts.

### 9.3 Placement testing (optional, later)

A seed test: send to a list of seed inboxes (Gmail, Outlook, Yahoo) and check which folder each landed in. Either buy it (GlockApps, about $59+/mo, or the warmup tool's built-in test) or build a small version with 5–10 seed accounts you own.

### 9.4 Unified inbox (Unibox)

The existing Inbox module already stores the conversations. Extend it:

- A filter by mailbox, campaign and AI classification (interested / meeting / not interested / OOO).
- **Reply from the UI** → send through the **same mailbox** with `threadId` + In-Reply-To, so the prospect sees one continuous thread.
- Mark a lead as interested/won from the thread, and assign it to a teammate.
- Show warmup emails? **No.** Warmup tools label and archive them. Make sure the sync skips their label (e.g. ignore messages with the warmup tool's label or filter tag).

---

## 10. Phase 9 — Warmup

### Why buy, not build

Warmup works by having **thousands of real inboxes across many providers** exchange emails with yours: they open them, reply, and move them out of spam. Gmail learns that people engage with your inbox. Ten inboxes sending to each other in one Workspace give a closed, easily detected pattern, so building it yourself isn't worth it.

### Options

| Tool | Price (approx.) | Notes |
|---|---|---|
| **Instantly** (Growth plan) | about $37/mo (annual) to $47/mo (monthly) | **Unlimited inboxes + unlimited warmup** included. You can use it **only for warmup** while SalesPilot does the sending. Cheapest at 5+ inboxes |
| **Smartlead** (Basic) | about $39/mo | Unlimited warmup, unlimited inboxes |
| Warmup Inbox | about $15/inbox/mo | Warmup-only |
| Lemwarm (Lemlist) | about $29/inbox/mo | Warmup-only |
| MailReach | about $25/inbox/mo | Warmup + spam tests |

**Recommendation:** Instantly or Smartlead lowest plan, used as a warmup engine only. Connect the same Google inboxes to it (OAuth / app password). Settings: 20–40 warmup emails/day per inbox, reply rate 30–40%, and keep it on permanently.

### Integration in SalesPilot

- MVP: a manual field on the mailbox, `warmup_provider` + `warmup_started_at`. Ramp-up won't start until warmup has run for 14+ days.
- Later: read warmup health through the provider's API (Instantly and Smartlead have public APIs with an API key) and show it on the Deliverability page.
- The inbox sync must **ignore warmup emails** (by label or the provider's tag header), so they never appear in the Unibox or the reply metrics.

---

## 11. Costs

### 11.1 Recurring (your own outbound)

Scenario sizes: **S** = 3 domains × 3 inboxes = 9 inboxes (about 300 cold/day). **M** = 8 domains × 3 = 24 inboxes (about 800/day).

| Item | Unit price | S (9 inboxes) | M (24 inboxes) |
|---|---|---|---|
| Google Workspace Business Starter | $7/user/mo (annual) · $8.40 flexible | $63–76/mo | $168–202/mo |
| Domains (.com) | about $10–14/yr each | about $3/mo | about $8/mo |
| Warmup (Instantly or Smartlead lowest plan) | about $37–47/mo flat | $37–47/mo | $37–47/mo |
| Email verification (if not self-hosting Reacher) | about $0.003–0.008/email (ZeroBounce, NeverBounce, MillionVerifier is cheapest) | 1k leads/mo ≈ $3–8 | 4k ≈ $12–30 |
| Google Cloud (Gmail API, Pub/Sub) | Gmail API free. Pub/Sub free tier 10 GB/mo | $0 | $0 |
| Postmaster Tools | free | $0 | $0 |
| Cloudflare (DNS, SSL for tracking domains) | free plan | $0 | $0 |
| Blacklist API (optional: MXToolbox) | about $0–129/mo | $0 | optional |
| Placement tests (optional: GlockApps) | about $59+/mo | optional | optional |
| **Total** | | **≈ $105–135/mo** | **≈ $225–290/mo** |

Your existing infra (API, worker, Postgres, Redis on AWS) absorbs this load. The sending engine is light. No new servers are needed at these volumes.

### 11.2 One-time

| Item | Cost |
|---|---|
| Domain registration (first year) | about $10–14 each |
| Dev time (phases 1–9) | see §12 |
| Google OAuth verification for **External** Gmail (customers connecting their own inboxes): CASA Tier 2 security assessment through an authorized lab | **about $500–$4,500/year**, depending on the assessor, plus 2–8 weeks. Only needed for option C in §4.1 |

### 11.3 Compare: just paying for a tool

| | Build in SalesPilot | Instantly/Smartlead for sending |
|---|---|---|
| Monthly | infra + about $105–135 (S) | about $37–97/mo + Workspace + domains (same) |
| Data | All in your CRM, with AI classification and meetings | Synced back over API/webhooks |
| Product value | It's a feature you can **sell** | None |

Workspace and domain costs are the same either way. Building only replaces the sending-tool fee while still paying for warmup, which makes sense because the sending engine is a feature of the SalesPilot product.

### 11.4 If you resell this to customers (SaaS)

- Customers pay for **their own** Workspace seats and domains (standard in this market).
- Your cost per customer is mostly warmup. Use the Instantly/Smartlead **API / white-label / agency plans**, or tell customers to bring their own warmup.
- You need option C verification (CASA) before you can let external Google accounts connect through Gmail API OAuth.

---

## 12. Build order & effort estimate

| # | Phase | Deliverable | Est. effort* |
|---|---|---|---|
| 0 | Domains, Workspace, DNS, warmup start | Inboxes warming (manual) | 1 day of setup + **2–3 weeks of waiting** (do it first, in parallel with coding) |
| 1 | Gmail API sending (service account + DWD) | Send through Gmail API, Sent folder, threadId stored | 3–4 days |
| 2 | Gmail push receiving + DSN bounce parsing | Real-time replies, bounces suppress | 4–5 days |
| 3 | One-click unsubscribe headers + global suppression table/UI | Compliant | 2–3 days |
| 4 | Inbox pool rotation, ramp-up, randomized pacing, per-domain caps | Instantly-style sending engine | 5–7 days |
| 5 | Spintax, A/B variants, plain-text mode, content linter | Better copy, better deliverability | 3–4 days |
| 6 | Custom tracking domains, tracking toggles | Safe tracking | 2–3 days |
| 7 | Sending domains + DNS/blacklist checker + Postmaster API | Health data | 3–4 days |
| 8 | Health score, auto-pause, Deliverability page, alerts | Self-protecting system | 3–4 days |
| 9 | Unibox improvements (reply from UI, filters, skip warmup mail) | Unified inbox | 3–4 days |
| 10 | Warmup provider integration (API read) | Warmup status in UI | 1–2 days |
| 11 | OAuth External + CASA (only for SaaS customers) | Customers connect Gmail | 1 week of dev + 2–8 weeks of review |

\*Rough single-developer estimates with AI assistance. Phases 1–4 make the minimum usable product (about 3 weeks). Start Phase 0 **today**, because the inboxes need their warmup weeks anyway.

---

## 13. Launch checklist (before the first real cold email)

- [ ] Each sending domain is 2+ weeks old and redirects to the main website
- [ ] SPF, DKIM (2048, "authenticating"), DMARC (`p=none` or stricter) and MX pass. mail-tester score 10/10
- [ ] Every inbox has a name, photo and signature, and has been warmed up for 14–21+ days, with warmup still running
- [ ] Domains added to Postmaster Tools
- [ ] `List-Unsubscribe` + `List-Unsubscribe-Post` headers present (check "Show original" in Gmail)
- [ ] One-click POST unsubscribe tested. Footer has an opt-out and your postal address
- [ ] Global suppression list checked at send time. Hard bounces auto-suppress (tested with a fake address at a real domain)
- [ ] Leads verified. Catch-all / unknown addresses are excluded or limited to 10% of a send
- [ ] Ramp-up active: week-1 cap is 10/inbox/day
- [ ] Open tracking off. Click tracking off for step 1. Custom tracking domain live if tracking is used
- [ ] Plain text, at most 1 link, no attachments, no images in step 1
- [ ] Auto-pause thresholds active and an alert reaches you (test it)
- [ ] Reply from Unibox lands in the same thread on the prospect's side
- [ ] Sequence stops on reply, unsubscribe and bounce (send a test sequence to your own test addresses)

---

## 14. Day-to-day operating rules

- Check the Deliverability page daily. **Reply rate is the main health signal.** A sudden drop usually means the inbox is going to spam.
- Bounce rate above 2% means the list is bad. Stop and re-verify it.
- If a domain's reputation drops: pause its inboxes, keep warmup running for 2 weeks, then ramp back up from 10/day. If it doesn't recover, retire the domain (that's why it's a secondary one).
- Add new inbox capacity 3–4 weeks **before** you need it, because of warmup lead time.
- Never send cold email from the main domain or from a domain that receives customer or transactional email.
- Keep sequences short: 3–4 steps over about 2 weeks. More steps add spam complaints without many extra replies.

---

## 15. References

- Gmail API sending: <https://developers.google.com/gmail/api/guides/sending>
- Gmail push notifications: <https://developers.google.com/gmail/api/guides/push>
- Domain-wide delegation: <https://support.google.com/a/answer/162106>
- Restricted scope verification / CASA: <https://support.google.com/cloud/answer/13464321>
- Email sender guidelines (Google): <https://support.google.com/a/answer/81126>
- Workspace sending limits: <https://support.google.com/a/answer/166852>
- RFC 8058 one-click unsubscribe: <https://www.rfc-editor.org/rfc/rfc8058>
- Postmaster Tools API: <https://developers.google.com/gmail/postmaster>
- Existing internals: `docs/email-lifecycle.md`, `docs/crm/privacy-retention.md`
