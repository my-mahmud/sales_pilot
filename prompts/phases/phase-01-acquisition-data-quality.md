# Phase 1: Acquisition and Data Quality

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Do not remove the existing `/leads/import` flow. Move it onto the new shared pipeline.

**PRD reference:** 5.1 (ACQ-01 to ACQ-11), 5.2 (DQ-01 to DQ-06), 16 Phase 1
**Depends on:** Phase 0 PASS
**Status:** In progress: ingestion pipeline, Google Sheet sources, Contacts module and background CSV import built; ingest API, duplicate review, backfill and outbox remaining

## 1. Objective

Every way a record enters the system (manual, CSV, API) goes through one pipeline:
**validate, normalize, deduplicate, create or update**. Large imports run in the background
with row-level outcomes. Users can create and manage contacts and companies.

## 2. Existing code to reuse

- `services/lead_import_export_service.py`: header auto-detect, mapping, preview. Keep it;
  have it call the new pipeline.
- `models/crm/models.py`: `Contact` (unique org+email), `Company` (unique org+domain), `Lead`.
- `services/lead_service.py`, `company_service.py`, `repositories/company_repository.py`.
- `workers/celery_app.py` for the import task.
- `/leads/import` page in `apps/web/src/app/(app)/leads/import`.

## 3. Scope

**In scope**
- `NormalizationService`, `DeduplicationService` (exact matches), `AcquisitionService`.
- `import_jobs` and `import_rows` tables, async CSV import with progress.
- Duplicate policies: skip, update with field precedence, send to review queue.
- Source and import batch tracking on every record.
- Contact CRUD with archive; company CRUD already exists, wire it to normalization.
- API ingestion endpoint (ACQ-11, Should).
- **Scheduled Google Sheet sources** (owner request, brings part of ACQ-12 forward): shared
  sheet link, column mapping, own daily time + timezone per source, Run now, run history.

**Out of scope**
- Fuzzy matching and merge UI (Phase 4). Automatic acquisition sources (ACQ-12, later).

## 4. Targets (deliverables)

### Backend
- [ ] `services/crm/normalization.py`: trim, email lowercase for matching, phone to E.164
      where possible, URL to bare domain, country to ISO-3166, company name match key. Keep the
      original value alongside (DQ-05).
- [ ] `services/crm/deduplication.py`: exact normalized email (contacts), domain or external ID
      (companies). Returns match + evidence.
- [ ] `services/crm/acquisition_service.py`: single entry point used by manual create, CSV
      and API, so all three share rules (ACQ acceptance criterion).
- [ ] Migration: `import_jobs` (id, org, type, status, file ref, mapping, duplicate_policy,
      counts created/updated/skipped/failed, attempt_count, timestamps, error_code,
      idempotency_key), `import_rows` (job, row_number, outcome, reasons, entity id).
- [ ] Migration: `contacts` gets `source`, `source_ref`, `import_job_id`, `owner_id`,
      `lifecycle_status`, `archived_at`, `normalized_phone`. Backfill `lifecycle_status` from
      existing data. Keep existing `status` readable for compatibility.
- [ ] Migration: `duplicate_candidates` (entity_type, a_id, b_id, signal, score, status).
- [ ] `contacts.email` becomes nullable; partial unique index on `email_normalized`; check
      "email or first name + phone" (Phase 0 decision 7).
- [ ] Backfill B1 from `docs/crm/migration-plan.md`: one-time copy of leads into contacts and
      set the optional `leads.contact_id`. Leads stay independent afterwards.
- [ ] `outbox_events` table and dispatcher (`docs/crm/jobs-and-events.md`).
- [ ] New permissions seeded from `docs/crm/permissions.md`.
- [ ] Concurrency: DB unique constraints plus `INSERT ... ON CONFLICT` so two imports with the
      same email never create two contacts (DQ-06).

### API
- [ ] `POST /api/v1/contacts`, `GET /contacts`, `GET /contacts/{id}`, `PATCH /contacts/{id}`,
      `DELETE /contacts/{id}` (archive).
- [ ] `POST /api/v1/contacts/import` returns `202 {import_id}`.
- [ ] `GET /api/v1/imports/{id}`, `GET /imports/{id}/errors` (CSV download),
      `POST /imports/{id}/retry`.
- [ ] `POST /api/v1/integrations/lead-sources/{source_id}/ingest` (API key auth, idempotency key).
- [ ] Existing `/leads/import` endpoints keep their response shape and use the new pipeline.

### Workers
- [ ] `workers/import_tasks.py`: chunked processing, resumable from last row after a worker
      restart, idempotent per row.

### Frontend
- [ ] Import wizard: upload, header row, map, preview normalized data, review errors and
      duplicates, choose policy, confirm, progress, download errors (PRD section 10).
- [ ] Contacts list (basic) and create/edit contact form.

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| One pipeline | Manual, CSV and API share normalization and dedup code path | 3 of 3 |
| No duplicate creation | Concurrent import test with same emails | 0 duplicates |
| Async imports | 10,000-row CSV: request returns | under 2 s with job ID |
| Throughput | 10,000-row import completes (local Docker) | under 3 min |
| Clear outcomes | Invalid rows with row number and reason | 100% |
| Provenance | Imported records with source and import_job_id | 100% |

## 6. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| ACQ-01 | Must | Contact create API + form |
| ACQ-02, 03, 04, 05 | Must | Import wizard + preview |
| ACQ-06 | Must | DeduplicationService in preview |
| ACQ-07 | Should | Duplicate policy selector |
| ACQ-08 | Must | `source`, `import_job_id` columns |
| ACQ-09, 10 | Must | Celery import task + job counts |
| ACQ-11 | Should | Ingest endpoint |
| DQ-01, 02, 03, 05, 06 | Must | Normalization, dedup, constraints |
| DQ-04 | Should | `duplicate_candidates` populated (review UI in Phase 4) |

## 7. Tests required

- Unit: each normalizer (emails with spaces/case, phones in 5 formats, URLs with paths and
  `www`, country names and codes); dedup matcher.
- Integration: CSV with valid, invalid and duplicate rows; each duplicate policy; manual and
  API create hitting the same duplicate.
- Resilience: worker killed mid-import then resumed; same job delivered twice; two concurrent
  imports with overlapping emails.
- Regression: existing `test_leads.py`, `test_companies.py`, campaign tests unchanged and green.

## 8. Pass Standard

Phase 1 passes when:
1. All Must rows in section 6 are done and demoed.
2. Every Goal in section 5 hits its target, with the numbers recorded in the PR.
3. The existing lead import page still works end to end.
4. Global gates A to H are green.

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-16 | Ingestion = single entry, CSV, scheduled Google Sheet; all through `AcquisitionService` | Owner |
| 2026-12-16 | Ingested rows saved as lead (status `new`) + linked contact | Owner |
| 2026-12-16 | Sheet read via shared link as CSV; many sources per org, each with its own time | Owner |
| 2026-12-16 | Duplicate email: skip and log; rows without email rejected | Owner |
| 2026-12-16 | Single entry duplicate email returns 409 (confirmed); single-entry email stays optional | Owner |
| 2026-12-17 | Ingestion finds or creates the row's company (`services/crm/company_matching.py`): match on website domain, then name; the work-email domain only becomes a new company's domain, never a match key; free-mail domains ignored; rows with no company or website stay B2C. New contacts get the company as primary; existing contacts and companies are never changed by an import | Found in the Phase 4/5 end-to-end check: imports created no companies, so company segments, company timelines and People were empty for imported data |
| 2026-12-16 | `test_email_sending::test_prior_hard_bounce_suppresses_send` now inserts its same-email lead directly, since the API blocks it | Claude |
| 2026-12-16 | Per-org advisory lock serializes ingestion (DQ-06) instead of a unique index on `leads`, so existing lead flows that may hold duplicate emails don't break | Claude |
| 2026-12-16 | `contacts.email` stays NOT NULL until the Contacts screens land; names made nullable now | Claude: ingestion always has an email |
| 2026-12-16 | Sheet sync tasks run on the default `celery` queue (no compose change) | Claude |
| 2026-12-16 | `contacts.email` now optional; DB check `ck_contacts_identity` = email, or first name + phone (decision 7). The model fills `email_normalized`/`normalized_phone` itself | Claude |
| 2026-12-16 | Only `contacts` and `duplicates` permissions seeded now; verification/enrichment/icp/lists/segments arrive with their phases | Claude |
| 2026-12-16 | One contact per email per org, archived ones included: creating it again is a 409 that points to the archived contact (restore instead) | Claude |
| 2026-12-16 | Background CSV is `mode=queue` on the existing `POST /leads/import` (202 + import job) rather than a new `/contacts/import`; `mode=commit` kept for existing clients | Claude: imports create leads + contacts, one entry point |
| 2026-12-16 | Uploaded CSV stored in `import_files` (deleted on completion, kept on failure for retry), because worker containers don't share the API's upload volume | Claude |
| 2026-12-16 | Resume = chunk + `processed_rows` commit together; heartbeat claim (stale after 2 min); beat `imports.resume_stale` every 60 s; max 5 attempts | Claude |

## 10. Progress (16 Dec 2026)

Built:
- [x] `services/crm/normalization.py`, `acquisition_service.py`, `import_jobs.py`
- [x] `services/crm/google_sheets.py` (shared-link CSV fetch, SSRF-safe), `schedule.py`, `lead_source_service.py`
- [x] Migration `e9c4a1d7f2b3`: `lead_sources`, `import_jobs`, `import_rows`, contact identity columns, `lower(email)` index
- [x] CSV import and single entry routed through the shared pipeline
- [x] Celery beat `lead_sources.dispatch_due` (60 s) + `lead_sources.sync`
- [x] API `/lead-sources*`, `/imports*`
- [x] UI `/leads/sources` (add/edit drawer with column mapping, run now, run history, duplicate/failed rows)
- [x] Tests `app/tests/test_lead_acquisition.py`

- [x] Contacts: migration `f4b8d2e6a1c9` (email optional, `owner_id`, `normalized_phone`, identity check, `contacts.*`/`duplicates.*` grants backfilled), API `/contacts` (list/search/filter/sort, create, get, patch, archive, restore), UI `/contacts` + sidebar entry, tests `test_contacts.py`
- [x] Background CSV import: migration `a7d3f9b2c5e8`, `services/crm/csv_import_service.py`, `workers/import_tasks.py`, `POST /leads/import mode=queue` (202), `GET /imports/{id}/errors` (CSV), `POST /imports/{id}/retry`, import wizard shows live progress, tests `test_csv_background_import.py` (crash + resume, retry, concurrent imports with 0 duplicates)

Remaining for Phase 1 PASS:
- [ ] `POST /integrations/lead-sources/{id}/ingest` API ingestion (ACQ-11)
- [ ] `duplicate_candidates` + review queue data (DQ-04)
- [ ] Backfill B1 (existing leads to contacts), `outbox_events`
- [ ] Goals table measurements: 10,000-row import timing on Docker (concurrency: covered by `test_concurrent_imports_never_duplicate`)
- [ ] Country to ISO-3166 normalization (DQ, listed in section 4)
