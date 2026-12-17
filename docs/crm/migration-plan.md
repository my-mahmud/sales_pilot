# Migration Plan: CRM Foundation

Current alembic head: `d5b1f7e3c9a2` (inbound reply pipeline).
Every migration below has a working `downgrade()`. Every backfill is idempotent (safe to
re-run) and tagged so it can be reversed.

## Order

| # | Migration | Phase | Upgrade | Downgrade |
|---|---|---|---|---|
| M1 | `crm_contacts_foundation` | 1 | Add contact columns (see target ERD); make `email` nullable; fill `email_normalized` from `lower(trim(email))`; swap `uq_contact_org_email` for partial unique on `email_normalized`; add check constraint | Fail if any contact has `email IS NULL`; otherwise restore NOT NULL and old constraint, drop new columns |
| M2 | `import_jobs_and_rows` | 1 | Create `import_jobs`, `import_rows` | Drop tables |
| M3 | `duplicate_candidates` | 1 | Create table | Drop table |
| M4 | `outbox_events` | 1 | Create table | Drop table |
| B1 | Backfill: leads to contacts | 1 | See below (data migration, separate revision) | Delete contacts with `source='lead_backfill'` and unchanged since backfill; null matching `leads.contact_id` |
| M5 | `email_verification` | 2 | `email_verification_results`, `verification_jobs`, contact status columns | Drop |
| M6 | `enrichment_and_icp` | 3 | `enrichment_jobs`, `enrichment_results`, `research_sources`, `icp_profiles`, `icp_scores`, `contacts.icp_score` | Drop |
| M7 | `crm_relationships_activities` | 4 | `contact_company_relationships`, `contact_merges`; `activities` new columns | Drop |
| B2 | Backfill: relationships + activity contact_id | 4 | Relationship row per `contacts.company_id` (primary); `activities.contact_id` from `leads.contact_id` | Delete backfilled relationships; null `activities.contact_id` |
| M8 | `lists_and_segments` | 5 | `contact_lists`, `contact_list_memberships`, `segments` | Drop |
| M9 | `campaign_audiences` | 6 | `campaigns` audience columns, `campaign_audience_snapshots` | Drop |
| M10 | `permissions_crm` | 1 | Seed new permissions and role grants from `security/permissions.py` | Remove seeded rows |

## B1: leads to contacts (one-time copy, decision 1a)

Runs as a Celery task triggered by the migration, in batches of 1,000 leads per org, with a
run id stored in `contacts.metadata.backfill_run_id`.

For each non-deleted lead with `contact_id IS NULL`:

1. Normalize email and phone with the Phase 1 `NormalizationService` (same code as imports).
2. If normalized email exists:
   `INSERT ... ON CONFLICT (organization_id, email_normalized) DO NOTHING RETURNING id`;
   if nothing returned, select the existing contact.
3. Else if first name + phone exist: create a phone-only contact.
4. Else: skip and log `lead_backfill_skipped` with the lead id.
5. Copy fields: names, job_title, phone, linkedin_url, country, `company_id`;
   `source='lead_backfill'`, `source_ref=lead.id`, `owner_id=lead.owner_id`,
   `lifecycle_status` from the mapping below.
6. Set `leads.contact_id`.

**Conflict rule:** when two leads share an email, the oldest lead creates the contact, both
link to it; later leads never overwrite contact fields (first-write wins). Conflicting field
values are written to `duplicate_candidates` for review.

**Lifecycle mapping from `lead.status`:**

| lead.status | contact.lifecycle_status |
|---|---|
| `won` | `customer` |
| `qualified`, `interested`, `demo_scheduled`, `meeting_scheduled`, `meeting_completed`, `proposal`, `negotiation` | `qualified` |
| `lost`, `unqualified` | `disqualified` |
| everything else (`new`, `researching`, `contacted`, `email_*`, `bounced`, `unsubscribed` ...) | `active` |

`bounced` and `unsubscribed` are **not** lifecycle states. They stay on the lead and in the
existing suppression list; Phase 6 eligibility reads suppression directly.
| lead `is_archived` | `archived` |

## Sizing queries (run on staging and production before B1)

```sql
select count(*) from leads where deleted_at is null;
select count(*) from leads where deleted_at is null and (email is null or trim(email) = '');
select count(*) from (
  select organization_id, lower(trim(email)) from leads
  where deleted_at is null and email is not null
  group by 1, 2 having count(*) > 1) x;
select count(*) from contacts where deleted_at is null;
```

## Spike result (local dev, 16 Dec 2026)

| Measure | Value |
|---|---|
| Leads to copy | 137 |
| Expected contacts | 137 |
| Duplicate-email conflicts | 0 |
| Leads skipped (no email, no phone) | 0 |
| Existing contacts collided | 0 (table empty) |

Local data shows zero conflicts. The production run must repeat the sizing queries first.

## Compatibility guarantees

- Existing `/api/v1/leads/*`, `/companies/*` and the Employees tab return the same shapes.
- `contacts.status` and `contacts.email_valid` keep working.
- No `leads` row is modified except setting `contact_id`.
- No FK on the 12 lead-dependent tables changes.

## Baseline before Phase 1

Record the current test counts here before merging any Phase 1 migration:

| Suite | Result |
|---|---|
| `pytest apps/api/app/tests` | _see Phase 0 PR_ |
| `npm run typecheck` | _see Phase 0 PR_ |
| `npm run test` | _see Phase 0 PR_ |
