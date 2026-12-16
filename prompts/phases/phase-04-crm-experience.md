# Phase 4: CRM Experience

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Extend the existing `/companies` and `/leads` pages. Add `/contacts`; do not delete anything.

**PRD reference:** 5.5 (CRM-01 to CRM-12), 5.7 (ACT-01 to ACT-07), 5.2 merge (DQ-07, DQ-08),
10, 16 Phase 4
**Depends on:** Phase 1 PASS (Phases 2 and 3 for the verification and enrichment panels)
**Status:** Not started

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
- [ ] Migration: `contact_company_relationships` (relationship_type, is_primary,
      started_at, ended_at). Backfill from `contacts.company_id`. Constraint: at most one
      `is_primary` open relationship per contact.
- [ ] Migration: `activities.contact_id`, `activities.idempotency_key` (unique per org),
      index `(organization_id, contact_id, occurred_at desc)`. Backfill `contact_id` from
      `leads.contact_id`.
- [ ] `ActivityService.record(...)`: single entry point; dedup by idempotency key (ACT-07).
      Hook existing events: email sent/opened/clicked, reply received, meeting
      scheduled/completed/cancelled, list membership, verification, enrichment, owner change.
- [ ] `MergeService`: choose survivor, keep non-conflicting values, move activities, notes,
      list memberships, relationships, leads and source refs; write `contact_merges` record
      with snapshot of the loser for recovery (DQ-07, DQ-08).
- [ ] Search: name, email, company, title, owner, source, lifecycle, verification, ICP;
      sortable; paginated (CRM-07, CRM-08).

### API
- [ ] `POST /api/v1/companies/{id}/contacts`, `DELETE` relationship.
- [ ] `GET/POST /api/v1/contacts/{id}/activities`, `GET/POST /companies/{id}/activities`
      (paginated, filter by type).
- [ ] `GET /api/v1/duplicates`, `POST /duplicates/{id}/dismiss`,
      `POST /contacts/{id}/merge` (permission `duplicates:merge`).
- [ ] `GET /contacts/{id}/audit` (permission-gated).

### Frontend
- [ ] `/contacts` list: columns from PRD section 10, multi-select, bulk verify / enrich /
      add to list (list action enabled in Phase 5), export where permitted.
- [ ] `/contacts/[id]`: identity, company relationships, verification, enrichment and
      research, ICP explanation, lists/segments (Phase 5), timeline, audit.
- [ ] `/companies/[id]`: add associated contacts and company timeline to the existing page.
- [ ] Timeline component shared by both pages; note and call-log forms.
- [ ] Duplicate review screen: side-by-side compare, pick field values, merge or dismiss.
- [ ] Navigation: Contacts and Companies grouped under one CRM section; Leads stays.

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

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
