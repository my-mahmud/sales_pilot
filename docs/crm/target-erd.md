# Target ERD: CRM Foundation

Existing tables are marked **(existing)**. New ones show which phase creates them.
Every new table has `id UUID PK`, `organization_id UUID NOT NULL FK organizations`,
`created_at`, `updated_at`, and soft delete via `deleted_at` where the `BaseModel` provides it.

```
                          ┌──────────────┐
                          │ organizations│ (existing)
                          └──────┬───────┘
                                 │ every table below is org-scoped
     ┌───────────────────────────┼────────────────────────────────┐
     │                           │                                │
┌────▼─────┐  optional    ┌──────▼──────┐   many   ┌──────────────▼──────────────┐
│  leads   │─contact_id──►│  contacts   │◄────────►│ contact_company_relationships│
│(existing)│  (SET NULL)  │ (existing,  │          │          (Phase 4)          │
└────┬─────┘              │  extended)  │          └──────────────┬──────────────┘
     │ 12 FK tables       └──┬───┬───┬──┘                         │
     │ (unchanged)           │   │   │                     ┌──────▼─────┐
     ▼                       │   │   │                     │ companies  │ (existing)
 campaigns, emails,          │   │   │                     └────────────┘
 inbox, meetings ...         │   │   │
        ┌────────────────────┘   │   └──────────────────────┐
        ▼                        ▼                          ▼
 email_verification_results  enrichment_results       activities (existing,
 (Phase 2)                   enrichment_jobs           + contact_id, Phase 4)
                             research_sources
                             icp_scores (Phase 3)
        ┌─────────────────────────────────────────────┐
        ▼                       ▼                     ▼
 contact_list_memberships   segments (Phase 5)   duplicate_candidates (Phase 1)
 contact_lists (Phase 5)                         contact_merges (Phase 4)

 import_jobs ─► import_rows (Phase 1)      icp_profiles (Phase 3)
 campaign_audience_snapshots (Phase 6)
```

## Changes to existing tables

### `contacts` (Phase 1)

| Column | Change | Notes |
|---|---|---|
| `email` | **nullable** | Decision 7: email or first name + phone |
| `email_normalized` | new, `String(255)` | Lowercased/trimmed; match key |
| `phone_normalized` | new, `String(32)` | E.164 where parseable |
| `full_name` | new, generated or maintained | Search |
| `seniority` | new | Enrichment target |
| `lifecycle_status` | new, default `new` | `new, active, qualified, disqualified, customer, archived` |
| `source` | new | `manual, csv, api, lead_backfill, campaign` |
| `source_ref` | new | e.g. source lead id, external id |
| `import_job_id` | new, FK `import_jobs` | ACQ-08 |
| `owner_id` | new, FK `users` | CRM-09 |
| `archived_at` | new | CRM-10 |
| `email_verification_status` | new (Phase 2) | Latest applicable result, for filtering |
| `email_verified_at` | new (Phase 2) | |
| `icp_score` | new (Phase 3) | Denormalized latest score for filtering |
| `status` | **kept** | Still drives the Company > Employees tab |
| `email_valid` | **kept** | Derived from verification status (Phase 2) |

Constraint change: drop `uq_contact_org_email`; add partial unique index
`uq_contacts_org_email_norm ON (organization_id, email_normalized) WHERE email_normalized IS NOT NULL AND deleted_at IS NULL`.
Add check: `email_normalized IS NOT NULL OR (first_name IS NOT NULL AND phone_normalized IS NOT NULL)`.

### `activities` (Phase 4)

Add `contact_id` (FK contacts, `SET NULL`), `idempotency_key` (unique per org, nullable),
`related_entity_type`, `related_entity_id`. Index `(organization_id, contact_id, occurred_at DESC)`.

### `campaigns` (Phase 6)

Add `audience_type`, `audience_ref_id`, `enrollment_mode`.

## New tables (column outline)

| Table | Key columns | Phase |
|---|---|---|
| `import_jobs` | type, status, file_ref, mapping JSONB, duplicate_policy, total/created/updated/skipped/failed counts, attempt_count, last_row_processed, started_at, completed_at, error_code, error_message, idempotency_key, created_by | 1 |
| `import_rows` | import_job_id, row_number, outcome (`created, updated, skipped, failed, review`), reasons JSONB, entity_type, entity_id, raw JSONB | 1 |
| `duplicate_candidates` | entity_type, record_a_id, record_b_id, signal, score, evidence JSONB, status (`open, merged, dismissed`), resolved_by, resolved_at | 1 |
| `email_verification_results` | contact_id, email_address, provider, normalized_status, provider_status, provider_response JSONB, checked_at, expires_at, attempt_count, error_code | 2 |
| `verification_jobs` | bulk job tracking (shared job columns) | 2 |
| `enrichment_jobs` | subject_type, subject_id, status, provider, fields_requested, fields_failed, shared job columns | 3 |
| `enrichment_results` | subject_type, subject_id, field, value JSONB, source_type (`manual_verified, provider, ai_inferred`), provider, source_url, confidence, retrieved_at, superseded_at | 3 |
| `research_sources` | enrichment_job_id, url, title, snippet, retrieved_at | 3 |
| `icp_profiles` | name, is_active, criteria JSONB (field, rule, weight) | 3 |
| `icp_scores` | contact_id, icp_profile_id, profile_version, score, breakdown JSONB, missing_fields, calculated_at | 3 |
| `contact_company_relationships` | contact_id, company_id, relationship_type, is_primary, started_at, ended_at | 4 |
| `contact_merges` | survivor_id, merged_id, merged_snapshot JSONB, moved_counts JSONB, merged_by, merged_at, reverted_at | 4 |
| `contact_lists` | name, description, owner_id, archived_at | 5 |
| `contact_list_memberships` | list_id, contact_id, added_by, source, added_at; unique (list_id, contact_id) | 5 |
| `segments` | name, rules JSONB, version, last_count, last_evaluated_at, owner_id | 5 |
| `campaign_audience_snapshots` | campaign_id, contact_id, lead_id, segment_version, evaluated_at | 6 |
| `outbox_events` | see [jobs-and-events.md](jobs-and-events.md) | 1 |

Partial unique index on `contact_company_relationships`:
`(contact_id) WHERE is_primary AND ended_at IS NULL`.
