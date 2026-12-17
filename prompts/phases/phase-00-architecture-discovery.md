# Phase 0: Architecture and Discovery

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> This phase produces **decisions and designs only**. No production schema changes ship here.

**PRD reference:** sections 7, 8, 9, 16 (Phase 0), 18 (open decisions)
**Depends on:** none
**Status:** PASS (approved by owner 2026-12-16)

## 1. Objective

Decide how the PRD's CRM model fits on top of the existing `leads` / `contacts` / `companies`
tables without breaking campaigns, research, sending or inbox. Produce an approved domain
model, migration plan, provider interface and API contract that Phases 1 to 6 follow.

## 2. Existing code to review

- `apps/api/app/models/crm/models.py`: `Contact`, `Lead`, `Company`, `LeadScore`, `Activity`,
  `Note`, `Tag`
- `apps/api/app/models/ERD.md`, `ARCHITECTURE.md`, `MIGRATIONS.md`
- `apps/api/app/services/lead_service.py`, `lead_import_export_service.py`,
  `company_service.py`, `lead_status_resolver.py`, `lead_suppression.py`
- Every place that reads `lead_id`: campaigns (`campaign_leads`), emails, research, inbox,
  meetings, analytics. Produce the full dependency list.
- `apps/api/app/auth/dependencies.py` for RBAC and plan gates.

## 3. Scope

**In scope**
- Dependency map of `Lead` across the codebase.
- Answers to every open decision in PRD section 18 (or an explicit "deferred, default is X").
- Target ERD, migration plan, provider adapter interfaces, API contract, permission matrix.

**Out of scope**
- Any feature code or migration applied to a shared database.

## 4. Targets (deliverables)

Write these under `docs/crm/`:

- [ ] `lead-dependency-map.md`: every module, table and query that depends on `leads`, with
      the impact of each migration option.
- [ ] `decisions.md`: answers to PRD section 18, questions 1 to 15. Recommended defaults to
      confirm:
  - Q1 **(answered: keep leads and contacts independent.)** `leads.contact_id` stays
    optional; one-time copy of existing leads into contacts. Campaigns keep using `lead_id`.
  - Q2 Single primary email in v1 (`contacts.email`); design `contact_emails` but do not build it.
  - Q3 Add `contact_company_relationships` with `is_primary`; keep `contacts.company_id` as a
    denormalized "current company" pointer for compatibility.
  - Q4/Q5 One primary verification provider plus internal checks. Fallback only on
    `error` / `unknown`, configured per org.
  - Q6 Verification freshness default 90 days, configurable.
  - Q7 Required to create a contact: email **or** (first name + last name + phone).
  - Q8 Auto-merge only exact normalized email within one org; everything else goes to review.
  - Q11 Segments evaluated live with a row cap and cached counts; materialize later if needed.
  - Q12 Lists hold contacts only in v1.
  - Q14 Permission matrix (see below).
- [ ] `target-erd.md`: new and changed tables from PRD section 8, mapped to existing tables.
- [ ] `migration-plan.md`: ordered migrations, backfill steps (lead to contact linking),
      rollback for each, data-volume estimate, and a compatibility layer so existing APIs keep
      returning the same shapes.
- [ ] `provider-interfaces.md`: Python `Protocol` signatures for
      `EmailVerificationProvider` and `EnrichmentProvider`, normalized result models, error
      taxonomy, rate-limit and quota contract.
- [ ] `api-contract.md`: PRD section 9 routes aligned to `/api/v1` conventions, with request
      and response schemas, status codes and permissions.
- [ ] `permissions.md`: new RBAC resources and actions (`contacts`, `imports`,
      `verification`, `enrichment`, `lists`, `segments`, `duplicates`) by role
      (`owner`, `admin`, `member`).
- [ ] `jobs-and-events.md`: job table shape (PRD section 7), domain event names, and whether
      to adopt a transactional outbox.
- [ ] Provider shortlist with pricing, limits, data terms and the chosen first provider.
- [ ] Privacy and retention note (PRD section 11) reviewed by the owner.

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| No unknown blast radius | `Lead` usages found by grep vs. listed in dependency map | 100% listed |
| Decisions closed | PRD section 18 questions answered or explicitly deferred | 15 of 15 |
| Safe migration | Each migration step has a rollback | 100% |
| Contract ready | Every PRD section 9 endpoint has a schema and permission | 100% |

## 6. Requirement coverage

| PRD item | Delivered by |
|---|---|
| Section 16 Phase 0 bullets | Targets above |
| Section 18 open decisions | `decisions.md` |
| Section 7 service boundaries | `target-erd.md`, `jobs-and-events.md` |

## 7. Tests required

- Spike (throwaway branch): run the planned lead-to-contact backfill against a copy of real
  data and record row counts, conflicts and run time.
- Confirm current suite is green as a baseline: `pytest apps/api`, `npm run typecheck`,
  `npm run test`. Record the counts in `migration-plan.md`.

## 8. Pass Standard

Phase 0 passes when:
1. All deliverables above exist in `docs/crm/` and the owner has approved them (note the date
   in the Decision log).
2. The backfill spike ran with zero data loss and conflicts are listed with a resolution rule.
3. Baseline test results are recorded.
4. No production code or migration was merged.

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-16 | Leads and contacts independent; `leads.contact_id` optional; one-time copy of leads into contacts | Owner: avoid touching the 12 lead-dependent tables |
| 2026-12-16 | Contacts can link to many companies, one primary | Owner |
| 2026-12-16 | Built-in email checks first; ZeroBounce, NeverBounce, Hunter adapters later on the same interface | Owner |
| 2026-12-16 | Auto-merge on exact normalized email only | Owner |
| 2026-12-16 | Phase 6 enrolls CRM contacts by creating or finding a linked lead | Owner: campaign engine stays unchanged |
| 2026-12-16 | Verification freshness 90 days | Owner |
| 2026-12-16 | Contact needs email, or first name + phone | Owner; `contacts.email` becomes nullable |
| 2026-12-16 | First enrichment source: existing AI research agent | Owner: no new cost |
| 2026-12-16 | Segments: live evaluation + cached count | Owner |
| 2026-12-16 | Export, merge, bulk verify, bulk enrich: owner and admin only | Owner |
| 2026-12-16 | Raw provider responses and research sources kept 12 months | Owner |
| 2026-12-16 | Adopt transactional outbox in Phase 1 | Claude: activities, rescoring and campaigns all consume the same events |
| 2026-12-16 | Backfill spike (local): 137 leads to 137 contacts, 0 conflicts, 0 skipped | Read-only sizing queries; production must repeat them |
| 2026-12-16 | Phase 0 approved | Owner |
