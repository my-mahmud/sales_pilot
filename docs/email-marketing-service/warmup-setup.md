# Email Warmup: How It Works in SalesPilot

This doc covers how mailbox warmup fits into SalesPilot. It has two parts:

- **Part A — Set it up today.** Manual steps using an outside warmup tool and the settings SalesPilot already has.
- **Part B — The "Warmup" option in the product.** A design for a built-in warmup integration: data model, provider interface, jobs, gates, UI and milestones.

Related docs: [email-sending-service-plan.md §10](email-sending-service-plan.md#10-phase-9--warmup), [hostinger-domain-email-setup.md Step 12](hostinger-domain-email-setup.md), [crm-to-email-pipeline-plan.md](crm-to-email-pipeline-plan.md) (M4/M5 notes).

---

## 1. What warmup is, and the decision

A new mailbox has no sending history. If it suddenly sends cold email to strangers, Gmail and Outlook treat it as a spammer. **Warmup** fixes this: a network of thousands of real inboxes trades emails with yours. They open them, reply, mark them important and move them out of spam, so providers learn that people engage with your mailbox.

**Decision (unchanged from the sending plan): buy warmup, don't build it.** It only works with a large network of inboxes across many providers. Ten SalesPilot mailboxes sending to each other form a closed loop that is easy to detect, and they can hurt your reputation instead of building it. SalesPilot's job is to **connect to the warmup tool, respect its state and hide its traffic**, not to run the network.

| Term | Meaning | Who does it |
|---|---|---|
| **Warmup** | Automated mail exchanged with a warmup network, running always | Outside tool (Instantly, Smartlead, …) |
| **Ramp-up** | A week-by-week cap on *cold* emails per mailbox | SalesPilot (`mailbox_ramp_up.py`) |
| **Health** | 0–100 score from bounces, spam replies and errors | SalesPilot (`mailbox_health.py`) |

Warmup and ramp-up are separate. Warmup runs first on its own for 14–21 days, then ramp-up starts the cold volume while warmup keeps running.

### Timeline for one new mailbox

```
Day 0        Buy domain, set DNS, create inbox, connect it to the warmup tool
Day 0–14     Warmup only. Zero cold email.            (warmup ~10 → 30/day)
Day 14–21    Warmup done. Connect / enable in SalesPilot, ramp-up starts.
Week 1 ramp  10 cold/day   + warmup keeps running
Week 2 ramp  20 cold/day
Week 3 ramp  35 cold/day
Week 4+ ramp 35–50 cold/day (own daily limit)   — warmup stays on, forever
```

---

## 2. What SalesPilot already has

| Piece | Where | What it does |
|---|---|---|
| Ramp-up caps | [mailbox_ramp_up.py](../../apps/api/app/services/email/mailbox_ramp_up.py), `MAILBOX_RAMP_UP_SCHEDULE` (default `[10, 20, 35, 50]`) | Caps cold sends per week, counted from `config.ramp_up_started_at`, or else from when the mailbox was connected |
| Ramp-up on/off | `config.ramp_up_enabled` (mailbox form → **Ramp-up**) | Off only for a mailbox already warmed elsewhere. Turning it back on restarts the climb from today |
| "Already warmed up" | `config.warmup_confirmed` (mailbox form → **Already warmed up**) | Passes the launch checklist's warmup item without the 14-day wait |
| Launch checklist gate | [launch_checklist.py](../../apps/api/app/services/campaigns/launch_checklist.py), `MAILBOX_MIN_WARMUP_DAYS=14` | A campaign can't be activated until every pool mailbox is 14+ days old, confirmed or has ramp-up off |
| Warmup mail filter | [inbound_polling_service.py](../../apps/api/app/services/communication/inbound_polling_service.py), `config.warmup_filter_keywords` | Inbound mail whose subject or body contains a keyword is skipped: no inbox entry, no lead, no stats |
| Health score | [mailbox_health.py](../../apps/api/app/services/monitoring/mailbox_health.py) | Warning halves the cap, paused stops cold sends. Warmup is outside SalesPilot, so it keeps running |

### Gaps today

1. **Ramp-up starts at connect time, not when warmup ends.** If you connect a mailbox on day 0 while it is warming, the ramp clock is already running. By the time the 14-day checklist passes, the mailbox is in ramp week 3 (35/day) and skips the 10 and 20 weeks. **Workaround:** connect the mailbox to SalesPilot only after warmup is done (or turn ramp-up off and back on when warmup ends, which restarts it).
2. **`warmup_filter_keywords` has no field in the UI.** The API accepts it (`PATCH /settings/email-sender/mailboxes/{id}`), but the mailbox form doesn't show it.
3. **The warmup age is a guess.** "14 days old" means 14 days since the mailbox was added to SalesPilot, not 14 days of actual warmup.
4. **No warmup status anywhere.** SalesPilot can't tell whether warmup is running, paused or failing, or what the tool's inbox-placement score is.

Part B fixes all four.

---

## Part A — Set it up today (manual)

Do this for **every sending mailbox**. It assumes DNS (SPF, DKIM, DMARC, MX) is already done per the Hostinger guide.

### A1. Pick a warmup tool

| Tool | Price (approx.) | Good for |
|---|---|---|
| **Instantly** (Growth) | ~$37–47/mo, unlimited inboxes and warmup | Best value at 5+ inboxes. Use it only for warmup |
| **Smartlead** (Basic) | ~$39/mo, unlimited warmup | Same idea |
| Warmup Inbox / MailReach / Lemwarm | ~$15–29 per inbox/mo | 1–3 inboxes, or if you want spam tests |

Recommendation: **Instantly or Smartlead, lowest plan, warmup only.** SalesPilot still does all cold sending. Don't create campaigns in the warmup tool.

### A2. Connect the inbox to the warmup tool

1. In Google Workspace, make sure 2-Step Verification is on for the inbox and create an **app password** (Google Account → Security → App passwords), or use the tool's Google OAuth button if it has one.
2. In the warmup tool: **Add account / Email accounts → Google**. Sign in or enter `smtp.gmail.com:587` and `imap.gmail.com:993` with the app password.
3. Turn warmup **on** for that inbox.

### A3. Warmup settings

| Setting | Value |
|---|---|
| Start volume | 5–10 emails/day |
| Daily increase | +1 to +2 per day |
| Max warmup emails/day | 30–40 |
| Reply rate | 30–40% |
| Weekdays only | Off (warm every day) |
| **Custom warmup tag / filter tag** | Set your own, e.g. `spw-7k3q`. Write it down for A5 |
| Auto-archive / label warmup mail | On |

Most tools put a short tag in the subject or body of every warmup email so they can recognise their own mail. If your tool lets you choose it, choose a unique string that would never appear in a real reply. Check your tool's docs for where the setting lives.

### A4. Wait 14–21 days

- No cold email from this inbox.
- Check the tool's dashboard every few days. You want warmup **health / inbox placement ≥ 90%**. If it drops, keep waiting.

### A5. Add the mailbox to SalesPilot (after warmup)

1. **Settings → Organization → Email sender → Add mailbox.** SMTP `smtp.gmail.com`, port `587` (STARTTLS), full email as username, the app password.
2. Turn on **Inbound (IMAP)** so replies come in.
3. **Ramp-up: leave ON.** Because you are adding it now, ramp-up starts today at 10/day.
4. **Already warmed up: turn ON.** The mailbox is new to SalesPilot but warmed in the tool, so this lets the launch checklist pass right away.
5. Set the **warmup filter keyword**. There is no UI field yet, so use the API with the same login session as the web app:

   ```bash
   curl -X PATCH "https://<your-api-host>/api/v1/settings/email-sender/mailboxes/<mailbox_id>" \
     -H "Authorization: Bearer <access_token>" \
     -H "Content-Type: application/json" \
     -d '{"warmup_filter_keywords": ["spw-7k3q"]}'
   ```

   You can get `<mailbox_id>` from `GET /api/v1/settings/email-sender/mailboxes`. Check that the API prefix matches your deployment.

> **If the mailbox is already in SalesPilot** and you start warmup now: turn **Ramp-up OFF** for the warmup weeks so campaigns treat it as untouchable. Don't put it in any campaign pool. When warmup is done, turn **Ramp-up ON** again (this restarts the climb from that day) and tick **Already warmed up**.

### A6. Keep warmup on forever

Once cold sending starts, lower warmup to about 15–20/day but **never turn it off**. If a mailbox gets paused for health in SalesPilot, keep warmup running in the tool while you fix the cause.

### A7. Check it works

- [ ] Send a warmup-like test to the mailbox containing the tag → it does **not** appear in SalesPilot's Inbox.
- [ ] A normal reply without the tag → it **does** appear.
- [ ] Settings → Mailbox Activity shows `Ramp-up: 10/day` on day 1.
- [ ] The campaign launch checklist shows **Mailboxes warmed up ✓**.

---

## Part B — The "Warmup" option in the product (design)

Goal: a user connects their warmup tool once, and each mailbox then shows its warmup state. SalesPilot gates ramp-up and campaigns on **real warmup progress** instead of mailbox age, and hides warmup mail without any copy-pasting of tags.

### B1. User flow

```
Settings → Integrations → Warmup provider
  [ Instantly ▾ ]  API key [••••••••]  [Test & save]
        │
        ▼
Settings → Email sender → mailbox row → "Warmup" tab
  Mode:  ( ) Off   ( ) Managed by provider   ( ) Manual (I warm it elsewhere)
  Status: Warming — day 9 of 14 · health 94% · 28 sent today
  [Start warmup] [Pause warmup]
        │
        ▼ (day 14 + health ≥ 90%)
Status: Ready → ramp-up starts automatically → campaigns can use it
```

Three warmup **modes** per mailbox:

| Mode | Who runs warmup | How SalesPilot knows it's ready |
|---|---|---|
| `off` | Nobody (or the user doesn't care) | Today's rules: age ≥ 14 days or "Already warmed up" |
| `manual` | User, in any tool, by hand | User sets the start date. Ready after `MAILBOX_MIN_WARMUP_DAYS` |
| `provider` | Connected provider via API | Provider says enabled, days ≥ minimum and health ≥ threshold |

### B2. State machine (per mailbox)

```
           start                 min days + health ok
 not_started ──► warming ─────────────────────────► ready ──► (stays on, ongoing)
                  │  ▲                                │
          pause   │  │ resume                         │ provider health < floor
                  ▼  │                                ▼
                 paused                            degraded ──► (cap halved, alert)
                  │
                  └─ provider error / account removed ──► error
```

- **ready** is the only state where ramp-up runs and the mailbox may join campaign pools.
- **degraded** means warmup health dropped after ready. Treat it like the existing health **warning** (cap halved, alert).
- Ramp-up's `ramp_up_started_at` is set **once**, on the first move to `ready`. This fixes gap 1.

### B3. Data model

There's no migration for the mailbox itself. Keys go on `Integration.config` like the existing health and ramp-up keys:

```
warmup_mode              "off" | "manual" | "provider"
warmup_status            not_started | warming | paused | ready | degraded | error
warmup_started_at        ISO datetime (set by user in manual mode, by provider sync otherwise)
warmup_ready_at          ISO datetime, first time it became ready
warmup_provider          "instantly" | "smartlead" | ...
warmup_provider_account  provider's id for this inbox
warmup_health            0–100, the provider's inbox-placement / health score
warmup_sent_today        int
warmup_daily_target      int
warmup_synced_at         ISO datetime
warmup_error             text
warmup_filter_keywords   (exists) filled automatically from the provider's tag
```

The org-level provider connection is **one new table**, like the verification provider config:

```
warmup_provider_configs
  id, organization_id (unique with provider), provider,
  api_key_encrypted,         -- encrypt_secret(), like verification/ICP keys
  filter_tag,                -- the org's warmup tag at the provider
  is_active, last_checked_at, last_error,
  created_at/by, updated_at/by, deleted_at
```

Settings (`app/core/config.py`):

```
WARMUP_ENABLED=true
MAILBOX_MIN_WARMUP_DAYS=14            # exists
WARMUP_READY_MIN_HEALTH=90
WARMUP_DEGRADED_HEALTH=80
WARMUP_SYNC_INTERVAL_SECONDS=3600
```

### B4. Provider interface

This follows the verification provider registry pattern (`services/verification/registry.py` + `providers/`):

```python
# app/services/warmup/types.py
@dataclass(frozen=True)
class WarmupAccountState:
    external_id: str
    email: str
    enabled: bool
    health: int | None          # 0–100
    sent_today: int | None
    daily_target: int | None
    started_at: datetime | None
    error: str | None

class WarmupProvider(Protocol):
    name: str
    async def test_connection(self) -> None: ...
    async def find_account(self, email: str) -> WarmupAccountState | None: ...
    async def list_accounts(self) -> list[WarmupAccountState]: ...
    async def enable(self, email: str) -> WarmupAccountState: ...
    async def disable(self, email: str) -> WarmupAccountState: ...
    async def filter_tag(self) -> str | None: ...
```

```
app/services/warmup/
  types.py
  registry.py          # provider name → class, builds it from warmup_provider_configs
  providers/
    instantly.py
    smartlead.py
  service.py           # connect, start/pause, sync, state transitions
  readiness.py         # pure: is_ready(mailbox), warmup_status(mailbox)
```

Notes:

- Map each provider's API onto this interface. Check their current public API docs for the exact endpoints and fields, because these vendors change their APIs often.
- **Adding the inbox to the provider stays a manual step at first.** It needs the inbox's SMTP/IMAP credentials or a Google OAuth grant inside the provider. SalesPilot only *finds* the account by email and enables or reads it. Pushing credentials to the provider can come later, if their API allows it.
- Never log the API key. Errors are stored as text on the config row and the mailbox.

### B5. Background jobs

Add to `beat_schedule` in [celery_app.py](../../apps/api/app/workers/celery_app.py):

| Task | Schedule | Does |
|---|---|---|
| `warmup.sync_accounts` | hourly | For each active provider config: `list_accounts()`, match by email to SMTP mailboxes in `provider` mode, write the `warmup_*` keys, run the state machine, refresh `warmup_filter_keywords` from `filter_tag()` |
| `warmup.evaluate_manual` | hourly (same task is fine) | For `manual` mode, move `warming → ready` once `warmup_started_at + MIN_DAYS` has passed |

Rules:

- Use `organization_id` on every query (multi-tenant).
- Same compare-and-set style as `reserve_send_slot` when writing JSONB keys (`config || jsonb_build_object(...)`), so the sync never overwrites health or pacing keys written by other workers.
- Back off per provider on 429/5xx. A failed sync never changes `ready` to `error` on its own. Only a 401/403 or "account not found" does.

### B6. Where warmup state gates sending

| Place | Change |
|---|---|
| `mailbox_ramp_up.ramp_up_started_at` | Prefer `warmup_ready_at` when `warmup_mode != "off"` |
| `mailbox_ramp_up.effective_daily_limit` | `warming` / `paused` / `error` → **0 cold sends**. `degraded` → halve (same as health warning) |
| `launch_checklist._warmup` | `provider`/`manual` mode → pass only if `warmup_status in (ready, degraded)`. `off` → current age/confirmed rule. Message: *"Still warming: a@x.com (day 9/14, health 94%)"* |
| `mailbox_pool.choose` | A mailbox with 0 capacity is already skipped as "full", so no change is needed |
| Manual replies from Inbox | **Not gated.** Replying to a prospect is always allowed, same as health pause |
| `mailbox_health` | Optional extra penalty: `warmup_health < WARMUP_DEGRADED_HEALTH` → up to −10 |

Since `effective_daily_limit` is already the single answer for the send engine, the scheduler and the settings views, most of the gating comes from changing that one function.

### B7. Hiding warmup mail

The keyword filter already exists. Improve it:

1. **Auto-fill** `warmup_filter_keywords` from the provider's tag on sync. No copy-paste.
2. **Header match** in `inbound_parser.py`: also check headers the provider sets (store the provider-specific header names in the provider class, e.g. `WARMUP_HEADERS = [...]`).
3. **Never filter a SalesPilot thread.** If `In-Reply-To`/`References` points to an email SalesPilot sent, ingest it even if it contains the tag. A real prospect reply must never be lost.
4. Count skipped messages per mailbox per day (`warmup_skipped_today`) and show it, so users can see the filter is working.

### B8. API

```
GET    /settings/warmup/providers                 list configs (key masked)
PUT    /settings/warmup/providers/{provider}      { api_key, is_active }  → test_connection
DELETE /settings/warmup/providers/{provider}
POST   /settings/warmup/sync                      sync now

PATCH  /settings/email-sender/mailboxes/{id}      + warmup_mode, warmup_started_at
POST   /settings/email-sender/mailboxes/{id}/warmup/start
POST   /settings/email-sender/mailboxes/{id}/warmup/pause
```

`SenderMailboxResponse` gains `warmup_mode`, `warmup_status`, `warmup_day`, `warmup_days_required`, `warmup_health`, `warmup_sent_today`, `warmup_synced_at` and `warmup_error`. Permissions are the same as editing sender mailboxes (org admin/owner).

### B9. UI

- **Settings → Integrations → Warmup provider** card: provider select, API key, Test & save, last sync time, error.
- **Mailbox form** ([sender-mailbox-form-dialog.tsx](../../apps/web/src/features/email-sender/components/sender-mailbox-form-dialog.tsx)): replace the two switches (Ramp-up, Already warmed up) with a **Warmup** section: mode radio, start date (manual), filter keywords field (fixes gap 2), and Start/Pause buttons (provider).
- **Mailbox Activity** ([mailbox-daily-activity-panel.tsx](../../apps/web/src/features/email-sender/components/mailbox-daily-activity-panel.tsx)): a warmup badge next to the ramp-up badge: `Warming 9/14 · 94%`, `Ready`, `Degraded 76%`, `Error`.
- **Campaign mailbox pool** ([campaign-mailbox-pool-card.tsx](../../apps/web/src/features/campaigns/components/campaign-mailbox-pool-card.tsx)): grey out mailboxes that aren't ready, with a "Still warming" tooltip.

### B10. Alerts

Add these to `NotificationTypeEnum`. It's a plain string column, so no migration is needed. Send them through `AlertService`:

| Event | Who | Channel |
|---|---|---|
| `warmup_ready`: mailbox finished warming | Org owner | In-app |
| `warmup_degraded`: health fell below floor | Org owner | In-app + email |
| `warmup_error`: provider auth failed / account missing | Org owner | In-app + email |

### B11. Tests

- `readiness.py`: every state × mode, the boundary at exactly `MIN_DAYS`, health just under/over the threshold.
- `effective_daily_limit`: warming → 0, degraded → halved, ready → ramp from `warmup_ready_at`.
- Launch checklist messages for each mode.
- Sync: fake provider, email matching is case-insensitive, unknown accounts are ignored, 429 keeps the state, 401 → error.
- Inbound filter: tag in body skipped, tag in a reply to a SalesPilot email **kept**, header match skipped.
- API: key is never returned, and org isolation holds.

### B12. Milestones

| # | Scope | Value on its own |
|---|---|---|
| **W1** | `warmup_mode` + `manual` mode, `warmup_started_at`, ready → sets ramp start, keyword field in UI, checklist uses status | Fixes gaps 1–3 without any provider |
| **W2** | Provider config table, interface, Instantly provider, hourly sync, badges | Real warmup status in SalesPilot |
| **W3** | Gating on provider health (degraded), alerts, auto filter tag + header match + thread-safe filter | Hands-off safety |
| **W4** | Smartlead provider, Start/Pause from SalesPilot, Deliverability page section | More choice, one screen for everything |

Start with **W1**. It's small, it needs no vendor account, and it removes the ramp-up timing problem.

---

## Why not build our own warmup network?

Someone will ask, so here is the short answer:

- It needs thousands of real, varied inboxes (Gmail, Outlook, Yahoo, custom domains) that open, reply and rescue mail from spam. SalesPilot doesn't have that and can't fake it.
- A small pool of your own mailboxes emailing each other is a known pattern. It can **lower** reputation.
- The paid tools cost about $40/month for unlimited inboxes, which is far cheaper than building and running a network.

Revisit this only if SalesPilot ever has thousands of customer mailboxes that opt in to a shared network. That would be a separate product decision.

---

## Quick checklist (per mailbox)

- [ ] DNS passing (SPF, DKIM, DMARC, MX)
- [ ] Inbox connected to the warmup tool, warmup **on**, custom tag set
- [ ] 14–21 days of warmup, health ≥ 90%, no cold email
- [ ] Added to SalesPilot after warmup (or ramp-up restarted when warmup ended)
- [ ] "Already warmed up" ticked, warmup keyword saved on the mailbox
- [ ] Ramp-up on: 10 → 20 → 35 → 50/day
- [ ] Warmup left running permanently at ~15–20/day
