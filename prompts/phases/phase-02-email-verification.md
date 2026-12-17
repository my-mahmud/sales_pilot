# Phase 2: Email Verification

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Do not touch `EmailVerificationToken` (user account email confirmation). This phase is about
> **contact** email quality.
> Architecture only. No code in this file; the build follows it step by step (section 12).

**PRD reference:** 5.3 (VER-01 to VER-12), 16 Phase 2
**Depends on:** Phase 1 PASS. Can run in parallel with Phase 3.
**Status:** Not started

## 1. Objective

The user picks **how** an email is checked each time they verify: one provider only (for
example "Hunter only"), the organization's default chain, or a custom chain such as
`Reacher → ZeroBounce → NeverBounce → Hunter`. Every run returns a **step-by-step report**
showing which step passed, failed, was inconclusive or was skipped, plus one final verdict
and the provider that decided it. Results are kept as history, reused while fresh, and shown
in the CRM so audiences can filter on them.

## 2. Existing code to reuse

- `contacts.email_valid` (boolean): keep it, derive it from the latest final verdict
  (`valid` maps to true, `invalid` to false, otherwise null).
- `services/lead_suppression.py`: verification does not replace suppression.
- `services/crm/import_jobs.py` and `workers/import_tasks.py`: copy the resumable job
  pattern (chunked, crash-safe, per-row outcome) for bulk verification.
- `Integration` model (`models/remaining_domains.py`): encrypted-credential pattern for
  provider API keys and the Reacher secret.
- Celery (`workers/celery_app.py`), Redis, telemetry, and billing usage counters
  (`services/billing`) for provider cost.
- Permissions `verification.run / bulk / manage` already defined in
  [`docs/crm/permissions.md`](../../docs/crm/permissions.md).
- Contacts feature (`apps/web/src/features/contacts`) and Settings area
  (`apps/web/src/app/(app)/settings`).

## 3. Scope

**In scope**
- In-app module `services/verification/` (not a microservice, see decision log).
- Five providers behind one interface: **Internal** (built-in), **Reacher** (self-hosted,
  open source), **ZeroBounce**, **NeverBounce**, **Hunter**.
- User-selectable **pipeline** per run: single provider, org default, or custom ordered chain.
- Three **stop rules** (section 6.3) and a defined **final verdict rule** (section 6.4).
- Per-step results stored and shown (pass / fail / warn / inconclusive / error / skipped).
- Single and bulk verification, freshness reuse per provider, retry, rate limit, quota.
- Cost estimate before a run, and usage/cost reporting after.

**Out of scope**
- Provider bulk-file APIs (ZeroBounce `sendfile`, NeverBounce jobs). Workers call the single
  endpoints in parallel; bulk-file APIs come later if volume needs them.
- Hunter email **finding** / domain search (that is enrichment, Phase 3).
- Sending eligibility policy (Phase 6). Verification is never consent to send.
- A standalone verification microservice. The module boundary makes it extractable later.

## 4. System architecture

```
 Web (Next.js)                         API (FastAPI)                     Workers (Celery)
 ─────────────                         ─────────────                     ────────────────
 Verify dialog  ──POST verify──►  Verification API routes
 Bulk dialog    ──POST bulk────►        │
 Settings page  ──GET/PUT──────►        ▼
                                  VerificationService  (only public entry point)
                                   ├─ PipelineResolver   (request → ordered steps)
                                   ├─ FreshnessCache     (reuse step results < N days)
                                   ├─ CostEstimator
                                   └─ PipelineRunner ──single, ≤20 s──► runs inline
                                         │
                                         └─bulk / timeout──► queue "verification" ──► VerificationWorker
                                                                                        │
                          ┌──────────────────────┬──────────────┬──────────────┬────────┴─────┐
                          ▼                      ▼              ▼              ▼              ▼
                     InternalAdapter      ReacherAdapter  ZeroBounceAdapter NeverBounceAdapter HunterAdapter
                     (DNS/MX/lists,        (HTTP to own    (HTTPS API)     (HTTPS API)     (HTTPS API)
                      no network cost)     port-25 VPS)
                                                 │
                          Redis: token buckets per (provider, org) + per target domain (Reacher)
                          Postgres: runs, step results, provider configs, settings, jobs
```

Module rules:
1. Business code (contacts, lists, campaigns) calls **only** `VerificationService`.
2. Adapters never write to the database; they return a normalized step result or raise an
   error from the taxonomy in [`provider-interfaces.md`](../../docs/crm/provider-interfaces.md).
3. All verification tables are prefixed `email_verification_*`; other modules don't join
   on them directly, they read the cached fields on `contacts`.
4. Bulk work runs on its own Celery queue `verification` so it never blocks imports or sends.

## 5. Providers: what to connect and what not

| Provider | Type | Connect (this phase) | Do NOT connect | Credentials |
|---|---|---|---|---|
| **Internal** | Built-in | Syntax, domain A/AAAA, MX, disposable list, role-based flag | SMTP probing (Reacher does that) | none |
| **Reacher** | Self-hosted open source (`check-if-email-exists`, Docker) | Its HTTP "check email" endpoint on **our own** server | Reacher's paid hosted SaaS | Base URL + shared secret header |
| **ZeroBounce** | Paid API | Single validate endpoint; get-credits endpoint | Bulk `sendfile`, AI scoring, activity data | API key |
| **NeverBounce** | Paid API | Single check endpoint; account-info (credits) endpoint | Jobs (bulk) API, JS widget | API key |
| **Hunter** | Paid API | Email-verifier endpoint; account endpoint (credits) | Email finder, domain search, enrichment | API key |

Confirm exact paths, parameters, response codes and rate limits against each provider's
current docs when the adapter is built, and record them in `provider-interfaces.md`.
Known quirk to design for: Hunter can answer "still in progress" (HTTP 202); the adapter
treats it as `ProviderTemporaryError` and retries.

### Reacher infrastructure
- Runs on a VPS that **allows outbound port 25** (most clouds block it), with its own IP,
  **never** the IP or domain used for sending campaigns.
- Reachable only from the workers (private network or firewall allow-list) and protected by
  the shared secret.
- Reacher's own throttling plus our per-target-domain bucket (e.g. Outlook, Gmail) to avoid
  blocks. Optional SOCKS5 proxy later.
- Licence: open-source version is AGPL-3.0. Owner to confirm commercial licence need before
  production (decision log).

### Status mapping (adds Reacher to the table in `provider-interfaces.md`)

| Normalized | Internal | Reacher (`is_reachable`) | ZeroBounce | NeverBounce | Hunter |
|---|---|---|---|---|---|
| `valid` | never | `safe` | `valid` | `valid` | `valid` |
| `invalid` | bad syntax, no domain, no MX | `invalid` | `invalid` | `invalid` | `invalid` |
| `risky` | disposable | `risky` (not catch-all) | `spamtrap`, `abuse`, `do_not_mail` | `disposable` | `disposable` |
| `catch_all` | n/a | `risky` with catch-all flag | `catch-all` | `catchall` | `accept_all` |
| `unknown` | syntax + MX ok | `unknown` | `unknown` | `unknown` | `unknown` |

Internal can never return `valid`. Reacher can, because it performs the SMTP check.

## 6. Verification pipeline

### 6.1 Pipeline definition (what the user chooses)

A pipeline = **ordered list of steps** + **stop rule** + **force** flag.

| Mode in UI | Steps | Example |
|---|---|---|
| Org default | From org settings | `Reacher → ZeroBounce` |
| Single provider | Exactly one | `Hunter` |
| Custom chain | 1 to 4 providers, user-ordered | `Reacher → ZeroBounce → NeverBounce → Hunter` |

Rules:
- **Internal always runs first** as step 0 and can't be removed (it's free). If it returns
  `invalid` (bad syntax, no MX), every later step is `skipped` with reason
  `internal_invalid`: no money is spent on a dead domain.
- Only providers that are **enabled and configured** for the org can be picked.
- Each provider appears at most once in a chain.
- The resolved pipeline is **snapshotted on the run**, so later settings changes don't
  rewrite history.

### 6.2 Step outcome (what each step returns)

| Outcome | Comes from normalized status | UI |
|---|---|---|
| `pass` | `valid` | green check |
| `fail` | `invalid` | red cross |
| `warn` | `risky`, `catch_all` | amber |
| `inconclusive` | `unknown` | grey |
| `error` | provider error after retries | red outline + reason |
| `skipped` | not run; reason: `stopped_early`, `internal_invalid`, `quota_reached`, `provider_disabled`, `cancelled` | muted |

Every executed step also stores: provider, raw provider code, sub-status, flags
(disposable, role, free provider, MX), latency, credits used, `cached` (reused from a fresh
earlier result, 0 credits).

### 6.3 Stop rules (when the chain stops)

| Stop rule | Behaviour | When to use |
|---|---|---|
| `stop_on_definitive` (**default**) | Stop at the first `pass` or `fail`; continue on `warn`, `inconclusive`, `error` | Cheapest; paid providers only see hard cases |
| `stop_on_fail` (strict gate) | Continue while steps `pass`; stop at the first `fail` or `warn` | "Must pass every provider" before sending |
| `run_all` | Run every step regardless (except after `internal_invalid`) | Comparing providers, audits; most expensive |

A single-provider pipeline behaves the same under every rule.

### 6.4 Final verdict (one answer per run)

1. Ignore steps that are `inconclusive`, `error` or `skipped` (no opinion).
2. From the remaining steps, the **most severe** wins:
   `invalid` > `risky` > `catch_all` > `valid`.
3. If no step gave an opinion: `unknown` (or `error` if every executed step errored).
4. `decided_by` = the provider whose result set the verdict (first one, in chain order, on ties).
5. Disagreements (e.g. Reacher `valid`, ZeroBounce `invalid`) are flagged `conflict = true`
   on the run and shown in the UI.

`catch_all`, `risky` and `unknown` are never shown or exported as valid.

### 6.5 Freshness and cost control

- Per **provider + email**: if that provider checked this email within the org freshness
  window (default 90 days), the step reuses the stored result (`cached`, 0 credits) unless
  `force = true` (permission-gated).
- **Estimate before run**: for the selected contacts and pipeline, return worst-case credits
  per provider, how many are cached, and remaining credits/quota. Shown in the dialog.
- **Quota**: monthly limit per provider per org. When reached mid-run, remaining steps for
  that provider become `skipped: quota_reached`; the chain continues with the next provider.
- **Idempotency**: the same contact + same pipeline already queued or running attaches to
  the existing run instead of starting a second one.

### 6.6 Run flow (one contact)

```
request ─► resolve pipeline ─► Internal step
                                  │ invalid ─► skip rest ─► verdict invalid
                                  ▼
                         for each provider step:
                           fresh cached result? ─► use it (0 credits)
                           quota left? no ─► skipped: quota_reached
                           rate-limit token ─► call adapter (retry temp errors ×3)
                           save step result
                           stop rule says stop? ─► mark rest skipped: stopped_early
                                  ▼
                         compute final verdict + decided_by + conflict
                         update contact cached fields + email_valid (same transaction)
                         activity "email_verification.completed" on timeline
```

## 7. Data model

| Table | One row per | Key columns |
|---|---|---|
| `email_verification_runs` | verification of one contact | `organization_id`, `contact_id`, `email`, `requested_by`, `source` (single / bulk / api), `job_id`, `pipeline_snapshot` (steps, stop rule, force), `final_status`, `decided_by`, `conflict`, `credits_total`, `started_at`, `finished_at` |
| `email_verification_results` | step inside a run | `run_id`, `step_index`, `provider`, `outcome`, `status`, `provider_status`, `sub_status`, flags, `raw` (kept 12 months, decision 13), `latency_ms`, `credits_used`, `cached_from_result_id`, `skip_reason`, `checked_at` |
| `email_verification_jobs` | bulk request | `organization_id`, `requested_by`, `pipeline_snapshot`, totals by final status, credits by provider, `processed / total`, `state`, `stop_reason` |
| `email_verification_provider_configs` | org × provider | `enabled`, `integration_id` (encrypted creds), `base_url` (Reacher), `monthly_quota`, `cost_per_check`, `last_test_at`, `last_test_ok` |
| `email_verification_settings` | org | `default_steps`, `default_stop_rule`, `freshness_days` (90), `allow_custom_pipeline_roles` |
| `contacts` (new cached columns) | contact | `email_verification_status`, `email_verified_at`, `email_verified_by` (provider) |

Indexes: results `(provider, email, checked_at desc)` for freshness lookup; runs
`(organization_id, contact_id, started_at desc)` for history; contacts
`(organization_id, email_verification_status)` for list filters.

## 8. SalesPilot API (what the web app connects to)

| Method + path | Purpose | Permission |
|---|---|---|
| `GET /api/v1/verification/providers` | Enabled providers for the picker: name, configured, credits left, cost per check, quota used | `verification.run` |
| `POST /api/v1/verification/estimate` | Body: contact ids or list filter + pipeline. Returns credits per provider, cached count, quota warnings | `verification.run` |
| `POST /api/v1/contacts/{id}/verify-email` | Body: pipeline (optional; default = org) + `force`. Runs inline up to ~20 s and returns the run with steps; otherwise `202 {run_id}` | `verification.run` (`force` needs `verification.manage`) |
| `POST /api/v1/contacts/bulk/verify-email` | Body: contact ids or filter + pipeline + `force`. Returns `202 {job_id}` | `verification.bulk` |
| `GET /api/v1/verification/jobs/{id}` | Progress, counts by verdict, credits by provider, stop reason | `verification.bulk` |
| `POST /api/v1/verification/jobs/{id}/cancel` | Stop a bulk job; unprocessed rows marked `cancelled` | `verification.bulk` |
| `GET /api/v1/verification/jobs/{id}/results` | Paged per-contact verdicts, filter by verdict / decided_by / conflict | `verification.bulk` |
| `GET /api/v1/verification/runs/{run_id}` | One run with every step | `verification.run` |
| `GET /api/v1/contacts/{id}/email-verification` | Current verdict + run history (paged) | `verification.run` |
| `GET / PUT /api/v1/verification/settings` | Default pipeline, stop rule, freshness, who may customize | `verification.manage` |
| `PUT /api/v1/verification/providers/{provider}` | Enable/disable, credentials, Reacher URL, quota, cost | `verification.manage` |
| `POST /api/v1/verification/providers/{provider}/test` | Test connection with a known address; returns ok + credits | `verification.manage` |
| `GET /api/v1/verification/usage` | Counts by provider × status × month, credits, estimated cost | `verification.manage` |
| `GET /api/v1/contacts` (extended) | Filters: `verification_status`, `verified_by`, `verified_before`, `verification_conflict` | existing |

Progress updates: the web app polls the job endpoint (every 2–3 s while open). Use the
existing notification channel for "bulk verification finished" if one exists.

## 9. UI architecture

### 9.1 Where it appears

| Place | What the user does |
|---|---|
| Contact list | Status badge column, filters, select rows → **Verify emails** (bulk) |
| Contact detail | **Verify** split button, latest result card, history panel |
| Bulk job drawer | Live progress, per-verdict counts, credits used, cancel, results table |
| Settings → Email verification | Provider cards, default pipeline, stop rule, freshness, quotas, usage |

### 9.2 Verify dialog (single and bulk share it)

```
┌ Verify email(s) ─────────────────────────────────────────────┐
│ ( ) Use organization default   Reacher → ZeroBounce           │
│ ( ) Single provider            [ Hunter            ▾ ]        │
│ (•) Custom chain                                              │
│      ☑ Reacher       ⇅                                        │
│      ☑ ZeroBounce    ⇅                                        │
│      ☑ NeverBounce   ⇅                                        │
│      ☑ Hunter        ⇅      (drag to reorder)                 │
│ Stop rule:  [ Stop at first clear answer ▾ ]                  │
│ ☐ Re-check even if a fresh result exists (force)              │
│                                                               │
│ Estimate: 250 contacts · 40 cached                            │
│   Reacher 210 (free) · ZeroBounce ≤210 · NeverBounce ≤210 ... │
│   ⚠ NeverBounce: 120 credits left                             │
│                                   [ Cancel ]  [ Verify ]      │
└───────────────────────────────────────────────────────────────┘
```

- Internal checks are shown as a fixed, non-removable first row ("Basic checks, free").
- Disabled/unconfigured providers are greyed with "Set up in Settings" (link for admins).
- Roles not allowed to customize see only "Use organization default".
- The estimate refreshes on every change (debounced call to `/verification/estimate`).

### 9.3 Result card (step timeline)

```
Final: ✖ Invalid     decided by ZeroBounce     ⚠ providers disagree
──────────────────────────────────────────────────────────────────
✔ Basic checks   syntax ok · MX found · not disposable        free
✔ Reacher        safe                                          free
✖ ZeroBounce     invalid (mailbox_not_found)                 1 credit
– NeverBounce    skipped: stopped early
– Hunter         skipped: stopped early
Checked 17 Dec 2026, 14:02 · pipeline: custom · stop at first clear answer
```

- Each row expands to raw code, sub-status, latency, cached-from date.
- Badge colours: `valid` green, `invalid` red, `risky` / `catch_all` amber with distinct
  icons, `unknown` grey, `error` red outline, `pending` spinner. None of amber/grey look green.

### 9.4 Settings → Email verification

- **Provider cards** (one per provider): enabled toggle, API key (masked, write-only) or
  Reacher URL + secret, monthly quota, cost per check, **Test connection**, credits left,
  last test result.
- **Default pipeline builder**: same chain control as the dialog + default stop rule.
- **Freshness** days, **who may customize** the pipeline (roles).
- **Usage**: per provider per month, checks, credits, estimated cost, verdict mix.

### 9.5 Frontend structure

- New feature folder `apps/web/src/features/verification/` with `services` (API client),
  `hooks` (providers, estimate, run, job polling), `components` (VerifyDialog,
  PipelineBuilder, StepTimeline, VerificationBadge, JobProgressDrawer, ProviderCard),
  `types` (mirrors section 6 outcomes and statuses).
- Contacts feature imports only the badge, dialog and timeline from it.
- Settings route `apps/web/src/app/(app)/settings/verification`.

## 10. Targets (deliverables)

### Backend
- [ ] `services/verification/`: protocol + normalized result, the five adapters, fake
      adapter (scripted valid / catch_all / 429 / timeout / 202), `PipelineResolver`,
      `PipelineRunner`, verdict rule, freshness cache, cost estimator, Redis rate limiter
      (per provider × org, per target domain for Reacher), quota tracking.
- [ ] Migrations for every table in section 7 and the contact cached columns.
- [ ] Provider credentials via the encrypted `Integration` pattern; never logged.
- [ ] Contact cached fields + `email_valid` updated in the same transaction as the run.
- [ ] Activity `email_verification.completed` on the contact timeline.
- [ ] Usage recorded in billing usage counters per provider.

### API
- [ ] Every endpoint in section 8, permission-gated as listed.

### Workers
- [ ] `workers/verification_tasks.py` on queue `verification`: chunked, resumable after a
      worker crash, respects quota and rate limits, cancellable, no double-charge on
      duplicate delivery.

### Infrastructure
- [ ] Reacher container on a port-25 VPS, separate IP, firewall + secret, health check.
- [ ] `verification` queue worker in docker-compose (dev and prod).

### Frontend
- [ ] Everything in section 9.

## 11. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| Provider-independent | Business code importing a concrete adapter | 0 imports outside `services/verification/` |
| User choice honoured | Runs whose executed steps differ from the chosen pipeline + stop rule | 0 |
| Step transparency | Runs without one stored row per pipeline step (incl. skipped) | 0 |
| Cost control | Provider calls for a provider+email inside freshness window without `force` | 0 |
| No waste on dead domains | Paid calls after `internal_invalid` | 0 |
| Correct mapping | Provider status codes covered by mapping tests | 100% |
| Safe failure | Contact rows changed by a provider error | 0 |
| Bulk speed | 1,000 contacts, fake adapters, 4-step chain | under 60 s |
| Visibility | Usage report vs. provider call log | exact match |

## 12. Build steps (in order)

1. **Contracts**: update `provider-interfaces.md` (Reacher row, outcomes, stop rules,
   verdict rule). No code yet.
2. **Data model**: tables and contact columns from section 7.
3. **Internal adapter + fake adapter** and the mapping tests.
4. **Pipeline core**: resolver, runner, stop rules, verdict, freshness, idempotency,
   all tested with fake adapters only.
5. **Single verify API** + result card + badge (internal + fake = first demo).
6. **Settings + provider configs** (credentials, test connection, default pipeline).
7. **Reacher**: deploy the VPS, then the adapter; per-domain throttling.
8. **ZeroBounce, NeverBounce, Hunter adapters**, one at a time, each with mapping tests
   against recorded sample responses.
9. **Estimate + quota + usage**.
10. **Bulk**: job table, worker, progress drawer, cancel, results table.
11. **List filters** and the `email_valid` compatibility check across existing code.
12. Resilience tests, then the pass review.

## 13. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| VER-01, 02 | Must | Single + bulk endpoints, pipeline runner |
| VER-03, 04 | Must | Provider protocol + mapping (5 adapters) |
| VER-05 | Must | `email_verification_runs` + `_results` |
| VER-06 | Must | Freshness per provider + email |
| VER-07, 08 | Must | Retry + Redis rate limiter + quota |
| VER-09 | Should | Org default pipeline, stop rule, user-chosen pipeline |
| VER-10, 11 | Must | Badge, step timeline, history, list filter |
| VER-12 | Should | Estimate, usage endpoint + settings view |

## 14. Tests required

- Unit: internal checks (DNS mocked); every provider code to normalized status; outcome
  mapping; each stop rule against scripted step sequences; verdict rule incl. conflicts
  and all-error; freshness per provider; pipeline validation (duplicates, disabled
  provider, role not allowed to customize).
- Integration: single run (fresh, stale, forced); single-provider "Hunter only"; full
  4-step chain under each stop rule; `internal_invalid` skips paid steps; bulk job with
  progress and cancel; filter by status / decided_by / conflict.
- Resilience: timeout, HTTP 429, Hunter 202, quota reached mid-chain, malformed JSON, bad
  API key, retry exhaustion ending in `error`, worker crash mid-bulk resumes, duplicate
  task delivery does not double-charge.

## 15. Pass Standard

Phase 2 passes when:
1. All Must rows are done and demoed with Internal + fake adapters, and with each real
   provider that has credentials configured.
2. Goals in section 11 meet target.
3. A user can run "single provider", "org default" and "custom chain" and see every step's
   outcome and the deciding provider.
4. `catch_all`, `risky` and `unknown` never appear as valid anywhere in UI, API or export.
5. `contacts.email_valid` still works for existing code paths.
6. Global gates A to H are green.

## 16. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-17 | Build as an in-app module `services/verification/`, not a microservice. Extract later only if it's sold standalone, reused by another app, or needs separate scaling. | Reuses workers, DB, auth, permissions; clear boundary keeps extraction cheap |
| 2026-12-17 | Add **Reacher** (self-hosted) as a provider. SMTP probing is allowed **only through Reacher** on its own port-25 host; Internal still never returns `valid`. Supersedes "SMTP probing is not used" in `provider-interfaces.md`. | Free first-pass check before paid credits |
| 2026-12-17 | All four external adapters (Reacher, ZeroBounce, NeverBounce, Hunter) are built in this phase. Supersedes decision 4's "built later". | Owner wants selectable providers now |
| 2026-12-17 | Pipeline is **chosen per run** (single provider, org default, custom chain) with stop rules `stop_on_definitive` (default), `stop_on_fail`, `run_all`. Supersedes decision 5 (fallback only on error/unknown). | Owner wants control over which checks run and to see where each check passed |
| 2026-12-17 | Final verdict = most severe opinion; `unknown` / `error` / `skipped` give no opinion; conflicts flagged. | Protects sender reputation; one clear answer per run |
| open | Reacher AGPL-3.0 vs. commercial licence for production SaaS use. | Must be settled before go-live |
