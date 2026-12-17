# Phase 2: Email Verification

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Do not touch `EmailVerificationToken` (user account email confirmation). This phase is about
> **contact** email quality.

**PRD reference:** 5.3 (VER-01 to VER-12), 16 Phase 2
**Depends on:** Phase 1 PASS. Can run in parallel with Phase 3.
**Status:** Not started

## 1. Objective

Check contact email quality through a provider-independent service, keep the full history of
results, reuse fresh results, and show status in the CRM so audiences can filter on it.

## 2. Existing code to reuse

- `contacts.email_valid` (boolean): keep it, derive it from the latest result for
  compatibility (`valid` maps to true, `invalid` to false, otherwise null).
- `services/lead_suppression.py`: verification does not replace suppression.
- Celery, telemetry and billing usage counters (`services/billing`) for provider usage.

## 3. Scope

**In scope**
- `EmailVerificationService` with `InternalValidationProvider`. Design the adapter interface
  for ZeroBounce, NeverBounce and Hunter (Phase 0 decision 4); the external adapters are
  built later, and a stub test adapter proves the interface now.
- Normalized statuses: `pending`, `valid`, `invalid`, `risky`, `catch_all`, `unknown`, `error`.
- Single and bulk verification, freshness, retry, rate limit and quota handling.
- Usage and estimated cost reporting.

**Out of scope**
- Adapters for every candidate provider. Add others later through the same interface.
- Sending eligibility policy (Phase 6). Verification is never consent to send.

## 4. Targets (deliverables)

### Backend
- [ ] `services/verification/` package:
  - `base.py`: `EmailVerificationProvider` protocol and `VerificationResult` model.
  - `internal.py`: syntax, domain, MX (DNS with timeout), disposable-domain list.
  - `fake.py`: test adapter with scripted responses (valid, catch_all, 429, timeout ...).
    Real `zerobounce.py`, `neverbounce.py`, `hunter.py` follow the same shape later; see
    `docs/crm/provider-interfaces.md` for the status mapping table.
  - `service.py`: freshness check, provider selection, fallback per org policy, retry with
    backoff on temporary errors, per-provider rate limiter in Redis.
- [ ] Migration: `email_verification_results` (PRD section 5.3 model plus `organization_id`),
      index on `(organization_id, contact_id, checked_at desc)`.
- [ ] Contact exposes `email_verification_status` and `email_verified_at` (latest applicable
      result) for fast filtering. Updated in the same transaction as the result insert.
- [ ] Org settings: primary provider, fallback on/off, freshness days (default 90), monthly
      quota. Provider API keys stored encrypted using the existing integrations pattern.
- [ ] Activity entry `email_verification.completed` on the contact timeline.

### API
- [ ] `POST /api/v1/contacts/{id}/verify-email` (uses fresh result if present; `force=true`
      to re-check, permission-gated).
- [ ] `POST /api/v1/contacts/bulk/verify-email` returns `202 {job_id}`.
- [ ] `GET /api/v1/contacts/{id}/email-verification` (current plus history).
- [ ] `GET /api/v1/verification/usage` (counts by provider and status, estimated cost).
- [ ] `GET /contacts` supports `verification_status` filter.

### Workers
- [ ] `workers/verification_tasks.py`: chunked bulk job, respects quota, stops cleanly when
      quota is reached and reports how many remain.

### Frontend
- [ ] Status badge in contact list and detail (distinct look for `catch_all`, `risky`,
      `unknown`; none of them shown as valid).
- [ ] Verify button, bulk verify from list selection, job progress.
- [ ] History panel: provider, checked time, staleness, failure reason.
- [ ] Settings page section for provider, fallback, freshness and usage.

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| Provider-independent | Business code importing a concrete provider | 0 imports outside `services/verification/` |
| Cost control | Re-verify inside freshness window without `force` | 0 provider calls |
| Correct mapping | Provider status codes covered by mapping tests | 100% |
| Safe failure | Contact rows changed by a provider error | 0 |
| Bulk speed | 1,000 contacts with stubbed provider | under 60 s |
| Visibility | Usage report matches provider call log | exact match |

## 6. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| VER-01, 02 | Must | Single + bulk endpoints |
| VER-03, 04 | Must | Provider protocol + mapping |
| VER-05 | Must | `email_verification_results` |
| VER-06 | Must | Freshness check |
| VER-07, 08 | Must | Retry + Redis rate limiter + quota |
| VER-09 | Should | Org provider/fallback settings |
| VER-10, 11 | Must | Badge, history, list filter |
| VER-12 | Should | Usage endpoint + settings view |

## 7. Tests required

- Unit: syntax/domain/MX checks (DNS mocked); every provider code to normalized status;
  freshness rules; fallback policy.
- Integration: verify single (fresh, stale, forced); bulk job; filter by status.
- Resilience: provider timeout, HTTP 429, quota exceeded, malformed JSON, retry exhaustion
  ending in `error`; duplicate bulk-job delivery does not double-charge.

## 8. Pass Standard

Phase 2 passes when:
1. All Must rows are done and demoed with the internal provider and the fake adapter.
2. Goals in section 5 meet target.
3. `catch_all`, `risky` and `unknown` never appear as valid anywhere in UI or API.
4. `contacts.email_valid` still works for existing code paths.
5. Global gates A to H are green.

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
