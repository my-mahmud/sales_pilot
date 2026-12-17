# Phase 4: CRM Experience

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Extend the existing `/companies` and `/leads` pages. Add `/contacts`; do not delete anything.

**PRD reference:** 5.5 (CRM-01 to CRM-12), 5.7 (ACT-01 to ACT-07), 5.2 merge (DQ-07, DQ-08),
10, 16 Phase 4
**Depends on:** Phase 1 PASS (Phases 2 and 3 for the verification and enrichment panels)
**Status:** Built on `feature/crm-experience`. Awaiting demo and review (pass standard items 1 and 3)

## 1. Objective

One CRM experience for people and organizations: contact and company detail pages, many-to-
many relationships, search and filters, a unified activity timeline with notes and calls,
and a safe duplicate review and merge flow. Works for B2B (contact with company) and B2C
(contact without company).

## 2. Existing code to reuse

- `activities` table (has `lead_id`, `company_id`, `entity_type`, `entity_id`, `metadata`),
  `notes`, `attachments`, `tags`, `activity_repository.py`, `note_service.py`.
- `apps/web/src/app/(app)/companies/[id]` and `leads/[id]` pages and their components.
- `audit_log_repository.py` for audit history.

## 3. Scope

**In scope**
- `contact_company_relationships` (+ `contacts.company_id` kept as current-primary pointer).
- Contact detail and list pages; company page shows related contacts.
- Activity timeline for contacts (add `contact_id` to `activities`) and companies.
- Manual notes and call logs; automatic system activities.
- Duplicate review queue (from `duplicate_candidates`) and merge with audit and recovery.

**Out of scope**
- Opportunities/deals, forecasting (PRD non-goals).

## 4. Targets (deliverables)

### Backend
- [x] Migration: `contact_company_relationships` (relationship_type, is_primary,
      started_at, ended_at). Backfill from `contacts.company_id`. Constraint: at most one
      `is_primary` open relationship per contact.
- [x] Migration: `activities.contact_id`, `activities.idempotency_key` (unique per org),
      index `(organization_id, contact_id, occurred_at desc)`. Backfill `contact_id` from
      `leads.contact_id`.
- [x] `ActivityService.record(...)`: single entry point; dedup by idempotency key (ACT-07).
      Hook existing events: email sent/opened/clicked, reply received, meeting
      scheduled/completed/cancelled, list membership, verification, enrichment, owner change.
- [x] `MergeService`: choose survivor, keep non-conflicting values, move activities, notes,
      list memberships, relationships, leads and source refs; write `contact_merges` record
      with snapshot of the loser for recovery (DQ-07, DQ-08).
- [x] Search: name, email, company, title, owner, source, lifecycle, verification, ICP;
      sortable; paginated (CRM-07, CRM-08).

### API
- [x] `POST /api/v1/companies/{id}/contacts`, `DELETE` relationship.
- [x] `GET/POST /api/v1/contacts/{id}/activities`, `GET/POST /companies/{id}/activities`
      (paginated, filter by type).
- [x] `GET /api/v1/duplicates`, `POST /duplicates/{id}/dismiss`,
      `POST /contacts/{id}/merge` (permission `contacts.merge`, see decision log).
- [x] `GET /contacts/{id}/audit` (permission-gated).

### Frontend
- [x] `/contacts` list: columns from PRD section 10, multi-select, bulk verify / enrich /
      add to list (list action enabled in Phase 5), export where permitted.
- [x] `/contacts/[id]`: identity, company relationships, verification, enrichment and
      research, ICP explanation, lists/segments (Phase 5), timeline, audit.
- [x] `/companies/[id]`: add associated contacts and company timeline to the existing page.
- [x] Timeline component shared by both pages; note and call-log forms.
- [x] Duplicate review screen: side-by-side compare, pick field values, merge or dismiss.
- [x] Navigation: Contacts and Companies grouped under one CRM section; Leads stays.

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| B2C works | Contact created, listed and segmented with no company | Pass |
| B2B works | Contact with 2 relationships, one primary, shown on both pages | Pass |
| No data loss on merge | Activities, notes, lists, leads and relationships after merge | 100% preserved |
| Timeline speed | First page of timeline for contact with 10,000 activities (p95) | under 300 ms |
| List speed | Contacts list with 100,000 rows and 3 filters (p95) | under 500 ms |
| No duplicate events | Same event delivered twice | 1 activity |

## 6. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| CRM-01 to 08, 10, 12 | Must | Contact/company CRUD, relationships, search, archive, RBAC |
| CRM-09 | Should | owner/source on list and detail |
| CRM-11, DQ-07 | Should | Merge flow |
| DQ-08 | Must (merge exists) | MergeService preservation |
| ACT-01 to 05, 07 | Must | ActivityService + timeline |
| ACT-06 | Should | `related_entity` links in timeline |

## 7. Tests required

- Unit: merge field resolution; primary-relationship rule; activity dedup.
- Integration: relationship create/end; timeline pagination; merge moves every related row;
  audit entry written; archive keeps history.
- Resilience: merge of records with thousands of activities; concurrent merges of the same pair.
- Regression: lead detail, company detail, inbox and meetings tests green.

## 8. Pass Standard

Phase 4 passes when:
1. All Must rows are done and demoed (B2B and B2C scripts).
2. Goals in section 5 meet target on seeded data.
3. Existing `/leads/[id]` and `/companies/[id]` keep working.
4. Global gates A to H are green.

## 9. Results (2026-12-17)

| Goal | Result |
|---|---|
| B2C works | `test_b2c_contact_without_company`; segment on `company.name is empty` in Phase 5 tests |
| B2B works | `test_b2b_two_relationships_one_primary` (two relationships, one primary, both pages) |
| No data loss on merge | `test_merge_moves_everything_and_can_be_undone`, `test_merge_moves_list_memberships_and_undo_restores_them` |
| Timeline speed | p95 **20 ms** for the first page, contact with 10,000 activities (`test_timeline_first_page_with_10k_activities`) |
| List speed | p95 **45 ms**, 100,000 contacts, 3 filters (`test_contacts_list_100k_rows_three_filters`) |
| No duplicate events | `test_duplicate_event_delivery_records_once`, `test_same_manual_activity_twice_is_one_activity` |

Timings are from the local test database (Postgres in Docker, same machine), not production.

Regression: `pytest apps/api` baseline 520 passed before the Phase 4/5 test files; `npm run typecheck`,
`npm run lint`, `npm run test` green. Demo script: `docs/crm/demo-scripts.md`.

## 10. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-17 | `related_entity` (ACT-06) reuses the existing `activities.entity_type` / `entity_id` columns instead of a new column | Already polymorphic and populated by email, meeting and note events; no backfill needed |
| 2026-12-17 | `activities.contact_id` is filled by an ORM `before_insert` hook from the lead, and `contacts.last_activity_at` by an `after_insert` hook | Every existing activity writer (email, inbox, meetings, verification, enrichment) reaches the contact timeline without editing each call site; inserts with an idempotency key do the same in `ActivityRepository` |
| 2026-12-17 | Idempotency key is unique per org (partial index); event keys are `email_sent:{id}`, `reply:{message_id}`, `meeting_scheduled:{id}:{start}`, `meeting_cancelled:{id}`, `meeting_completed:{id}`, `enrichment:{job}:{record}:{status}`, `merge:{id}`; manual entries `manual:{user}:{key}` | ACT-07: a redelivered event or double-click records one activity |
| 2026-12-17 | Changing the company in the contact form makes the new company primary and keeps the old one as a current, non-primary relationship (it is not ended) | A form edit doesn't prove the person left; ending is an explicit action on the relationship |
| 2026-12-17 | Ending the primary relationship promotes the most recent other current relationship, or clears `contacts.company_id` | Keeps the primary pointer and the relationships in step (decision 3) |
| 2026-12-17 | Merge is gated by the existing `contacts.merge` permission (owner/admin), not a new `duplicates:merge`; dismissing needs `duplicates.resolve` | Matches decision 14 and the permissions already seeded in Phase 1 |
| 2026-12-17 | Audit history (`GET /contacts/{id}/audit`) needs `contacts.update` | Shows who changed what, including emails and owners; read-only roles don't need it |
| 2026-12-17 | Duplicate signals: same normalized phone 0.9, same name at the same company 0.8, same name and same work email domain 0.6 (free mail domains excluded). Name alone never queues a pair | Decision 8: only exact email auto-merges; everything else is reviewed |
| 2026-12-17 | Merge records the ids of every moved row and a snapshot of both contacts. Undo restores the kept contact's fields to their pre-merge values and moves exactly those rows back; `409` if the merged email has been reused since | DQ-08 recovery without guessing which rows belonged to whom |
| 2026-12-17 | Merge moves leads, activities, notes, verification runs, import rows, relationships and (Phase 5) list memberships; a duplicate current company link is ended, not duplicated | DQ-08 "100% preserved" while keeping one open relationship per pair |
| 2026-12-17 | CSV export is synchronous up to 50,000 rows, formula-escaped, audited | Simple at current sizes; a 202 job can replace it if exports grow |
| 2026-12-17 | Small CRM background work (duplicate scan, add segment to list) uses one `crm_jobs` table and the `crm` Celery queue, with a 60 s beat that resumes stale jobs | Gate D (202 + job id) without a table per job type |
