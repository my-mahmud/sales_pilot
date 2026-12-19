# CRM → Email Outreach Pipeline, Monitoring and Unified Inbox — Plan

How a lead moves from the CRM into a campaign, through sending, back in as a reply, bounce or unsubscribe, and how all of it is shown and monitored inside SalesPilot. This follows on from [email-sending-service-plan.md](email-sending-service-plan.md) (the sending engine) and [hostinger-domain-email-setup.md](hostinger-domain-email-setup.md) (DNS and inboxes). The mailbox is connected, so this is the next stage.

---

## 0. Summary

| Question | Answer |
|---|---|
| How does a lead get from the CRM into email? | Pick a **segment, list or lead filter** → a **pre-flight check** removes anyone unverified, suppressed or already being emailed → the rest are enrolled into a **campaign** with a sequence and a **pool of mailboxes** |
| How is it sent? | The existing scheduler creates each step's email. The send engine checks the safety gates (suppression, verification, daily cap, ramp-up, send window, pacing), then sends through the chosen mailbox |
| How do replies come back? | The existing IMAP poller (every 60 s) reads the mailbox and matches replies by `In-Reply-To`/`References`. It is **extended** to also recognise bounces, auto-replies and unsubscribe replies, and to read the Spam folder |
| How do I see everything? | A **Unified Inbox** with tabs: *Needs reply · All · Sent · Bounces & auto-replies · Unmatched*, filters by mailbox / campaign / classification, the merged thread view that already exists, and **reply from inside the app** |
| How is it monitored? | Three levels: **campaign** (funnel), **mailbox** (daily sends, bounces, health score, auto-pause) and **domain** (SPF/DKIM/DMARC checks, Postmaster reputation), with alerts |

---

## 1. The end-to-end flow

```
 CRM                                    CAMPAIGN                                   SENDING
┌──────────────────────┐   enroll   ┌───────────────────────────┐  scheduler  ┌──────────────────────────┐
│ Leads / Contacts      │──────────▶│ Campaign                   │───────────▶│ Send engine (gates)       │
│ Segments / Lists      │ pre-flight│  • sequence (3–4 steps)    │ creates     │  1 suppressed?            │
│ Verification status   │  check    │  • mailbox pool            │ Email rows  │  2 verified?              │
└──────────────────────┘           │  • schedule / send window  │             │  3 mailbox cap + ramp-up  │
          ▲                         │  • tracking toggles        │             │  4 send window + pacing   │
          │                         └───────────────────────────┘             │  5 build headers, send    │
          │                                                                    └────────────┬─────────────┘
          │ status, activity,                                                               │ SMTP / Gmail API
          │ notifications                                                                   ▼
┌──────────────────────┐  classify  ┌───────────────────────────┐    IMAP     ┌──────────────────────────┐
│ CRM write-back        │◀──────────│ Inbound pipeline           │◀───────────│ Mailbox (Gmail)           │
│  lead + campaign_lead │            │  reply / bounce /          │   poll 60s  │  INBOX + Spam             │
│  status, timeline,    │            │  auto-reply / unsubscribe  │             └──────────────────────────┘
│  meeting proposal     │            └─────────────┬─────────────┘                          ▲
└──────────────────────┘                          │                                         │
                                                  ▼                                         │ prospect replies
                                       ┌───────────────────────────┐                        │
                                       │ Unified Inbox (UI)         │── reply from app ──────┘
                                       └───────────────────────────┘
```

---

## 2. What exists today vs what's missing

| Area | Exists (keep) | Missing (build) |
|---|---|---|
| Enrollment | `POST /campaigns/{id}/enroll`, `/enroll/bulk`, `/enroll/by-filter` (lead filters), `EnrollmentService` | Enroll from a **segment or list**. A **pre-flight report** before enrolling. Skip leads already active in another campaign |
| Verification | Reacher / Hunter verification services | **Not enforced at send time.** `_suppression_reason` only checks lead status and a prior hard bounce |
| Mailboxes | Multiple mailboxes, default mailbox, per-mailbox daily limit, `mailboxes/activity` | **One mailbox per campaign** (`Campaign.sender_mailbox_id`). No rotation pool, no ramp-up, no health score |
| Sending | Scheduler, send window, suppression, threading headers, stored-vs-wire body | `List-Unsubscribe` headers, random pacing between sends, verification gate |
| Replies | IMAP poller, reply matching, AI classification, meeting automation, `Conversation`/`Message`, merged thread view, `/inbox/conversations` | Reads **INBOX only**. Bounces (`mailer-daemon`), auto-replies and unsubscribe replies are not recognised as such. Replies that Gmail files in Spam are missed |
| Inbox UI | Conversation list + thread (`features/inbox`), classification badge, mark read | **Reply from the app**, Sent tab, mailbox/campaign filters, Bounces tab, Unmatched tab, live updates |
| Sent view | Outbox page (`/outreach/outbox`, `GET /emails/outbox`), email timeline | Not linked to the inbox. Emails sent by hand from Gmail aren't visible |
| Monitoring | Campaign dashboard and activity monitor, mailbox daily activity panel | Mailbox health score and auto-pause, domain DNS checks, Postmaster data, alerts |

---

## 3. Stage by stage

### Stage 1 — Audience: from CRM to "ready to email"

**Sources a user can enroll from**

1. A **segment** (dynamic: the rule is evaluated at enroll time, so the member list is frozen at that moment).
2. A **list** (static).
3. The existing **lead filter** or a manual selection in the Leads table.

**Pre-flight check** — runs before anything is enrolled, and shows a report like this:

```
Selected: 412 contacts
  ✅ 318 ready
  ⛔  41 not verified / invalid          → [Verify now]  (runs verification, then re-checks)
  ⛔  12 catch-all / risky                → excluded by default  [include anyway]
  ⛔   9 suppressed (unsubscribed, bounced, complained)
  ⛔  22 already active in another campaign
  ⛔  10 contacted in the last 30 days
[Enroll 318]
```

Rules (each a setting with a safe default):

| Rule | Default |
|---|---|
| Only `valid` verification result | On. `catch_all` off, `risky`/`unknown`/`invalid` never |
| Verification older than 30 days counts as unverified | On |
| Skip suppressed addresses and domains | Always (not a setting) |
| Skip leads active in another campaign | On |
| Skip leads emailed in the last N days | 30 days |
| Skip role addresses (`info@`, `support@` …) | On |

**Backend**

- `POST /campaigns/{id}/enroll/preflight` with `{source: "segment"|"list"|"filter"|"ids", source_id?, filters?, lead_ids?, rules?}` → counts plus a reason for each excluded lead, and the lead ids that verification could make ready. Read-only.
- `POST /campaigns/{id}/enroll/audience` (same body plus `sequence_id?`) → runs the same pre-flight, saves the rules on the campaign, then enrolls only the ready leads through `EnrollmentService.enroll_bulk`. One endpoint covers segments, lists, filters and picked leads.
- Send-time gate: before each campaign email the scheduler re-checks the verification rule. A lead that fails is **held** (enrollment `paused`, `last_error` starts with `Held:`), never sent to. `POST /campaigns/{id}/leads/resume-held` re-checks held leads after verification; `POST /campaign-leads/{id}/resume` resumes one paused lead (held, or paused by an inbox reply).
- New campaigns store the safe rules at creation. A campaign created before this change has no stored rules and keeps its old behaviour (no verification gate) until rules are saved on it.
- The pre-flight logic lives in one function that both endpoints and the send-time gate call, so the rules can't drift apart.

### Stage 2 — Campaign setup

What a campaign holds, with new parts in **bold**:

- Sequence: 3–4 steps, delays in business days, "stop on reply / bounce / unsubscribe" (exists).
- **Mailbox pool**: several mailboxes instead of one `sender_mailbox_id`. Each lead is **sticky** to the mailbox that sent its first email, so every follow-up and reply stays in the same thread and inbox.
- Schedule: send window, days, time zone (exists). **Daily new-lead limit** for the campaign.
- **Tracking**: open tracking off by default, click tracking off on step 1.
- **Launch checklist**: Activate stays disabled until it passes. It checks that every mailbox has SPF, DKIM and DMARC passing, that each mailbox has warmed for at least 14 days (or the user confirms it has), that the sequence has an opt-out line, and that there's at least one enrolled lead.

**Data model**

- New table `campaign_mailboxes(campaign_id, mailbox_id, weight)`. Keep `sender_mailbox_id` as a fallback for old campaigns.
- `campaign_leads.assigned_mailbox_id`: set on the first send and never changed afterwards.

### Stage 3 — Sending

The scheduler (exists) creates the email for each due step. The send engine then applies these gates **in this order**, and records a reason on the `campaign_step_run` whenever one blocks:

1. **Suppressed?** Lead status, prior hard bounce (exists), plus a new **global suppression list** of addresses and domains (plan §6.2).
2. **Verified?** Same rule as the pre-flight check, so a lead who went stale while queued is held back.
3. **Mailbox capacity**: `min(daily_limit, ramp_up_limit(age), health_limit)` minus what it has sent today. When it's full, the email waits for tomorrow; it is not failed.
4. **Mailbox status**: paused or unhealthy → hold.
5. **Send window and pacing**: within the window, and at least a random 2–8 minutes since that mailbox's last send.
6. **Build and send**: personalization, opt-out line, `List-Unsubscribe` + `List-Unsubscribe-Post` headers, threading headers (exist), then send. Store the body without tracking (exists).

Sending through Gmail SMTP automatically saves a copy in the mailbox's **Sent** folder, so what you see in Gmail and what SalesPilot shows stay consistent.

### Stage 4 — Inbound: everything that comes back

Extend the existing poller and the `InboundEmailService` so that **every** message from a prospect is sorted into one kind before AI classification runs:

| Kind | How it's detected | What happens |
|---|---|---|
| **Bounce** | From `mailer-daemon@` / `postmaster@`, `Content-Type: multipart/report; report-type=delivery-status`. Parse the DSN `Status: 5.x.x` (hard) or `4.x.x` (soft), and `Final-Recipient`. Match the original by the `Message-ID` inside the attached headers | Hard: `BOUNCED` event on the email, address added to the suppression list, campaign lead set to `bounced`, mailbox bounce counter increased. Soft: record it only, retry once later |
| **Auto-reply / out-of-office** | Headers `Auto-Submitted: auto-replied`, `X-Autoreply`, `X-Autorespond`, `Precedence: auto_reply`, or a subject such as "Out of office" / "Automatic reply" | **Doesn't** count as a reply and **doesn't** stop the sequence. Optionally postpone the next step until the return date if one is found |
| **Unsubscribe reply** | AI classification `unsubscribe` (exists) or keywords ("remove me", "unsubscribe", "stop") | Suppress the lead (exists), stop all of its campaigns |
| **Real reply** | Everything else matched to a sent email | Existing flow: `REPLIED` event, lead status, AI classification, notification, meeting automation |
| **Unmatched** | Can't be linked to any sent email or lead | Stored as unmatched and shown in the Unmatched tab, where the user can link it to a lead or ignore it. Never silently dropped |

**Folders**: poll `INBOX` **and** `[Gmail]/Spam`. A prospect reply found in Spam is a deliverability warning sign too, so flag it. Store a separate UID cursor per folder.

**Warmup mail** (from the warmup tool) must not appear in the inbox or the stats. Warmup tools mark their emails with an ID or a Gmail label. Skip anything that doesn't match a SalesPilot-sent email and has the warmup tool's marker.

**Later (Gmail API, plan Phase 1–2)**: switch from IMAP polling to Gmail push notifications for replies within seconds, and use Gmail's `threadId`. The kinds and the rules above stay the same, and only the transport changes.

### Stage 5 — CRM write-back

Each inbound kind updates the CRM in one place (exists for replies, extend for the rest):

| Event | Lead status | Campaign lead status | Timeline activity | Notification |
|---|---|---|---|---|
| Reply (interested) | `replied` → `interested` | `replied` (sequence stops) | "Replied: …" | Owner, right away |
| Reply (not interested) | `not_interested` | `replied` | yes | Optional |
| Meeting booked | `meeting_booked` | `meeting_booked` | yes | Owner |
| Hard bounce | `bounced` | `bounced` | yes | Daily summary |
| Unsubscribe | `unsubscribed` | `opted_out` | yes | Daily summary |
| Auto-reply | unchanged | unchanged (step maybe postponed) | yes, low priority | None |

---

## 4. Unified Inbox — what you see in the app

### 4.1 Layout

```
┌───────────────┬──────────────────────────────┬──────────────────────────────────────┐
│ TABS           │ CONVERSATION LIST             │ THREAD                                │
│ ● Needs reply 7│ [Mailbox ▾] [Campaign ▾]      │ Lead card: name, company, status,     │
│   All          │ [Classification ▾] [Unread]   │ campaign + step, mailbox used         │
│   Sent         │ 🔍 search                      │ ───────────────────────────────────── │
│   Bounces/auto │ ─────────────────────────────  │ → You (step 1)   Mon 10:02  ✓ sent   │
│   Unmatched 2  │ ● Jane Doe · Acme   interested │ → You (step 2)   Thu 09:41  ✓ sent   │
│   Spam folder  │   "Sounds good, can we…" 2m    │ ← Jane           Thu 11:15  interested│
│                │   John Roe · Beta  question    │ ───────────────────────────────────── │
│ MAILBOXES      │   "What does it cost…"  1h     │ AI suggestion: propose times           │
│  mahmud@…  ✓   │ ...                            │ [Reply box — sends from same mailbox] │
│  m.karim@… ⚠   │                                │ [Mark done] [Snooze] [Stop campaign]  │
└───────────────┴──────────────────────────────┴──────────────────────────────────────┘
```

| Tab | Shows | Source |
|---|---|---|
| **Needs reply** (default) | Real replies with no answer yet, newest first, positive classifications first | `messages` kind = reply, conversation not marked done |
| **All** | Every conversation that has at least one inbound message | `conversations` |
| **Sent** | Every outbound email with its status (sent, opened, replied, bounced) | `emails` (today's Outbox, moved here and linked to threads) |
| **Bounces & auto-replies** | Hard/soft bounces and OOO messages, collapsed | `messages` kind = bounce / auto_reply |
| **Unmatched** | Inbound mail that couldn't be linked | `messages` kind = unmatched |
| **Spam folder** | Prospect replies found in Gmail Spam | `messages.folder = spam` |

The **thread view already merges** outbound `Email` rows and inbound `Message` rows (`conversation-thread.tsx`). Keep it, and add the reply box and the per-message status.

### 4.2 Reply from the app

- `POST /inbox/conversations/{id}/reply` with `{body_html, body_text}`.
- Sends from the **same mailbox** that sent the thread, with `In-Reply-To` and `References` set to the last message in the thread and the subject `Re: <original>`.
- Creates an `Email` row (`campaign_lead_id` kept, `sent_by` = the user) so it appears in the thread, the Sent tab and the lead timeline. Gmail stores it in Sent automatically.
- A manual reply **stops the sequence** for that lead (no automated follow-up after a human has replied).
- Permission: `leads.write` (or a new `inbox.reply`).

### 4.3 Emails sent by hand from Gmail (optional, later)

If someone answers a prospect directly in Gmail rather than in SalesPilot, the app won't see it. Option: also poll `[Gmail]/Sent Mail` and import only messages whose `In-Reply-To` points to a known thread, stored as an `Email` with `source = "external"`. Do this after the core inbox works.

### 4.4 Live updates

The API already has a WebSocket channel (`ws_ai_jobs`). Add an `inbox` event, sent when a message is ingested or classified, so the list and unread counts update without a reload. Until then, refetch every 30 s.

### 4.5 Data model changes

| Table | Change |
|---|---|
| `messages` | `mailbox_id` (FK to the integration), `kind` (`reply` / `auto_reply` / `bounce` / `unsubscribe` / `unmatched`), `folder` (`inbox` / `spam`), `bounce_type` (`hard` / `soft`, nullable) |
| `conversations` | `mailbox_id`, `campaign_id` (for filters), `status` (`open` / `done` / `snoozed`), `snoozed_until`, `last_inbound_at`, `needs_reply` (bool, kept up to date) |
| `emails` | `source` (`campaign` / `manual_reply` / `external`) |
| Mailbox config | Per-folder UID cursors, e.g. `inbound_cursors: {"INBOX": {...}, "[Gmail]/Spam": {...}}` |

### 4.6 API

| Endpoint | Purpose |
|---|---|
| `GET /inbox/conversations?tab=&mailbox_id=&campaign_id=&classification=&unread=&q=` | Extend the existing endpoint with tabs and filters |
| `GET /inbox/counts` | Badge counts per tab and per mailbox |
| `POST /inbox/conversations/{id}/reply` | Reply from the app |
| `PATCH /inbox/conversations/{id}` | `status` done / snoozed, `snoozed_until` |
| `POST /inbox/conversations/{id}/link-lead` | Move an unmatched thread onto the right lead (built per conversation, not per message) |
| `GET /emails/outbox` | Exists. Reuse it for the Sent tab, with `mailbox_id` and `campaign_id` filters |

---

## 5. Monitoring

### 5.1 Campaign level (extend the existing campaign dashboard)

Funnel: enrolled → sent → (opened, only if tracking is on) → replied → interested → meeting booked. Also bounced and unsubscribed, by step and by mailbox.

| Metric | Healthy | Warn | Auto-action |
|---|---|---|---|
| Reply rate | > 3% | < 1% after 200 sends | Suggest copy/targeting review |
| Hard-bounce rate | < 1% | 1–2% | > 3%: pause the campaign and show its list source |
| Unsubscribe rate | < 1% | 1–2% | Review |

### 5.2 Mailbox level (new "Mailboxes" health page; extends the mailbox daily activity panel)

Per mailbox, per day: sent / cap, ramp-up stage, bounces, replies, replies found in Spam, last successful IMAP poll, last error.

**Health score (0–100)**, recalculated hourly from the last 7 days: bounce rate (heaviest weight), replies found in Spam, reply rate, SMTP errors, and connection failures.

| Score | State | Effect on sending |
|---|---|---|
| 80–100 | Healthy | Full cap |
| 50–79 | Warning | Cap halved, alert |
| < 50, or 3%+ bounces in 24 h, or SMTP auth failing | **Paused** | No cold sends until a person resumes it. Warmup continues |

### 5.3 Domain level

- Celery task every 6 h: check SPF (includes Google), DKIM (`google._domainkey`), DMARC (exists, and its policy) and MX with `dnspython`. Show a green/red row per domain (plan §9.1).
- Google Postmaster Tools API (later): domain reputation and spam rate per day.
- Optional weekly blacklist check.

### 5.4 Alerts

In-app notifications (the notifications service exists), plus email to the org owner, for: mailbox paused, domain DNS check failed, bounce spike, IMAP polling failing for more than 15 minutes, and interested reply received (instant).

---

## 6. Build order

Each milestone can be released on its own and is tested before the next one starts.

| # | Milestone | Main work | Done when |
|---|---|---|---|
| M1 | **Inbound classification** | Message `kind`, bounce DSN parser, auto-reply detection, Spam folder polling, per-folder cursors, CRM write-back for bounces | A test bounce (send to a fake address on a real domain) marks the email bounced, suppresses it and stops the sequence. An OOO doesn't stop the sequence |
| M2 | **Unified Inbox v1** | Tabs, filters, counts, reply from the app, done/snooze, Sent tab linked to threads | You can read a reply, answer it from SalesPilot, see the answer in the thread and in Gmail Sent, and the sequence stops |
| M3 | **Audience → campaign** | Pre-flight endpoint and UI, enroll by segment/list, verification gate at send time | Enrolling a segment shows the exclusion report. An unverified lead is never sent to |
| M4 | **Mailbox pool + safe sending** | `campaign_mailboxes`, sticky assignment, ramp-up cap, random pacing, `List-Unsubscribe` headers, launch checklist | A campaign with 2 mailboxes splits sends and keeps each lead's thread on one mailbox. Headers show in Gmail "Show original" |
| M5 | **Monitoring** | Mailbox health score + auto-pause, domain DNS checker, alerts, campaign funnel by mailbox | Forcing 3 bounces pauses the mailbox and raises an alert |
| M6 | **Later** | Gmail API push, Sent-folder import of manual Gmail replies, Postmaster API, WebSocket live updates | — |

M1 and M2 come first because without them you can't see or trust what happens after you send.

**Progress:** M1–M5 are built and tested (backend tests plus web type-check and lint).

M4 notes: the pool lives in `campaign_mailboxes` (Campaign → Overview → Sending mailboxes); a campaign without one still uses `sender_mailbox_id`, then the org default. Ramp-up is 10 → 20 → 35 → 50 a day by week (`MAILBOX_RAMP_UP_SCHEDULE`), switchable per mailbox (`ramp_up_enabled`) for one already warmed elsewhere. Pacing is a random 2–8 minutes per mailbox (`CAMPAIGN_PACING_MIN_SECONDS` / `_MAX_SECONDS`) and applies to autonomous sends only; approval-mode drafts go out when a person sends them. The launch checklist (mailboxes, opt-out line, enrolled leads) gates Activate and Resume (`CAMPAIGN_LAUNCH_CHECKLIST_ENABLED`); the SPF/DKIM/DMARC and warm-up-age items arrived with M5 (below).

M5 notes: mailbox health lives on each mailbox's `Integration.config` (`health_status`, `health_score`, `health_reason`, `health_metrics`); `metrics.evaluate_mailbox_health` rescores hourly and every hard bounce rescores its mailbox at once. 3 hard bounces in 24 h (or 3% of the day's sends if higher, `MAILBOX_PAUSE_BOUNCES_24H` / `_RATE_24H`) or failing SMTP login pause the mailbox. A pause is sticky until someone presses Resume in Settings → Organization → Mailbox Activity, which also restarts the counting window. A paused mailbox defers campaign sends by an hour; it does not fail them, and inbox replies still go out. Warning (score 50–79) halves the cap. The campaign bounce guard (`CAMPAIGN_PAUSE_BOUNCE_RATE`) pauses a campaign with 3+ hard bounces above 3% of its sends, counted from the last resume, and shows where those leads came from on its dashboard. Domains live in `sending_domains`; `metrics.check_sending_domains` runs every 6 h, and the UI can check a domain on demand or set its DKIM selector. Alerts are in-app notifications plus email to the org owner (`app/services/monitoring/alerts.py`): mailbox paused, health warning (in-app only), DNS failing, bounce spike, IMAP failing for more than 15 min (`metrics.check_inbound_polling`, every 5 min) and interested reply (to the lead owner). The launch checklist now also requires passing DNS (a warning is allowed) and warm-up (mailbox at least 14 days old, `MAILBOX_MIN_WARMUP_DAYS`, or "Already warmed up" ticked).

---

## 7. First real test, with the mailbox you connected

`mkmahmud.dev` is your **main** domain. Use it to test the pipeline at very low volume, but not for real cold outreach (see the Hostinger guide, Step 0).

1. Create a list with 3–5 **of your own** addresses (personal Gmail, a friend's Outlook, a Yahoo address) plus **one fake address on a real domain** (to trigger a bounce).
2. Make a 2-step sequence, tracking off, one mailbox, a short delay.
3. Activate the campaign and check that:
   - [ ] the emails arrive and Gmail "Show original" shows SPF/DKIM/DMARC PASS
   - [ ] each sent email appears in SalesPilot (Outbox / Sent tab) and in Gmail Sent
   - [ ] the fake address produces a bounce that SalesPilot marks as `bounced` (needs M1)
   - [ ] replying from one test address stops that lead's sequence and shows in the Inbox within about 1 minute
   - [ ] an out-of-office reply doesn't stop the sequence (needs M1)
   - [ ] replying from inside SalesPilot threads correctly in the recipient's mail client (needs M2)
4. Real outreach starts only after the sending domains are bought, set up and warmed up for 14–21 days.
