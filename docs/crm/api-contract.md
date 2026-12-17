# CRM API Contract

Follows existing `/api/v1` conventions:

- Envelope: `ApiResponse { success, data, message, errors, meta }` (`app/schemas/common.py`).
- Lists: `page` (default 1), `page_size` (default 25, max 200), `sort_by`, `sort_desc`;
  `meta = { page, page_size, total }`.
- Errors: existing handlers; `422` validation with `errors` by field, `403` permission,
  `404` not found **or other org** (never reveal cross-tenant existence), `409` conflict.
- Bulk and long work: `202 Accepted` with `data = { job_id, status }`.
- Idempotent creates accept header `Idempotency-Key`.
- Every route: `require_permission(...)` from [permissions.md](permissions.md).

## Contacts (Phase 1, extended in 2 to 4)

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/contacts` | contacts.create | 201. `409` with `duplicate_of` if exact email exists (unless `on_duplicate=update`) |
| GET | `/contacts` | contacts.read | Filters: `search`, `company_id`, `owner_id`, `source`, `lifecycle_status`, `verification_status`, `icp_score_min/max`, `country`, `industry`, `seniority`, `tag`, `list_id`, `created_from/to`, `has_email`, `archived` |
| GET | `/contacts/{id}` | contacts.read | Includes primary company, latest verification, latest ICP score, linked lead ids |
| PATCH | `/contacts/{id}` | contacts.update | Manual edits set field source to `manual_verified` |
| DELETE | `/contacts/{id}` | contacts.delete | Archive (sets `archived_at`, `lifecycle_status=archived`); never touches leads |
| POST | `/contacts/{id}/restore` | contacts.delete | Unarchive |
| POST | `/contacts/{id}/merge` | contacts.merge | Phase 4. Body `{ merge_ids[], field_choices{} }` |
| GET | `/contacts/{id}/audit` | contacts.read + admin | Phase 4 |
| POST | `/contacts/export` | contacts.export | 202, CSV file job |

**Create request (minimum, decision 7):**
```json
{ "email": "ana@acme.com" }
```
or
```json
{ "first_name": "Ana", "phone": "+44 20 7946 0958" }
```
Neither present: `422 { errors: { email: ["Email or first name + phone is required"] } }`.

## Imports (Phase 1)

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/contacts/import/preview` | contacts.import | multipart CSV. Returns headers, detected header row, suggested mapping, first 50 normalized rows, validation errors, duplicate candidates |
| POST | `/contacts/import` | contacts.import | 202. Body: `file_id`, `mapping`, `duplicate_policy` (`skip, update, review`), `header_row` |
| GET | `/imports` | contacts.import | History |
| GET | `/imports/{id}` | contacts.import | Status, counts |
| GET | `/imports/{id}/errors` | contacts.import | `text/csv` row number + reasons |
| POST | `/imports/{id}/retry` | contacts.import | Re-run failed rows only |
| POST | `/integrations/lead-sources/{source_id}/ingest` | API key | Batch up to 500 records; `Idempotency-Key` required |

Existing `/leads/import*` routes are unchanged.

## Lead sources — scheduled Google Sheet sync (Phase 1, built)

All routes: `leads.import`.

| Method | Path | Notes |
|---|---|---|
| GET | `/lead-sources` | Org's sources |
| POST | `/lead-sources/preview` | Body `{ sheet_url }`. Fetches the shared sheet; returns headers, 10 sample rows, suggested mapping, total rows. `422` with an actionable message if not shared / not found / too big |
| POST | `/lead-sources` | 201. `{ name, sheet_url, column_mapping, schedule_time "HH:MM", timezone, is_active }`. Mapping must include `email` |
| GET / PATCH / DELETE | `/lead-sources/{id}` | Delete is soft and stops the schedule; imported leads stay |
| POST | `/lead-sources/{id}/run` | 202 with the queued import job |
| GET | `/imports?lead_source_id=` | Run history (CSV imports included), newest first |
| GET | `/imports/{id}` | One run |
| GET | `/imports/{id}/rows?outcome=created\|skipped_duplicate\|failed` | Row-level outcomes with reasons |

## Duplicates (Phase 1 data, Phase 4 UI)

| Method | Path | Permission |
|---|---|---|
| GET | `/duplicates?entity_type=contact&status=open` | duplicates.read |
| POST | `/duplicates/{id}/dismiss` | duplicates.resolve |

## Verification (Phase 2)

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/contacts/{id}/verify-email` | verification.run | Returns fresh result (200) or queues check (202). `?force=true` ignores freshness |
| POST | `/contacts/bulk/verify-email` | verification.bulk | 202. Body: `contact_ids[]` or `filter{}` or `list_id`/`segment_id` |
| GET | `/contacts/{id}/email-verification` | contacts.read | `{ current, history[] }` |
| GET | `/verification-jobs/{id}` | verification.bulk | |
| GET | `/verification/settings` | verification.manage | |
| PUT | `/verification/settings` | verification.manage | `primary_provider`, `fallback_enabled`, `freshness_days` (default 90), `monthly_quota` |
| GET | `/verification/usage?from&to` | verification.manage | Counts by provider and status, estimated cost |

## Enrichment and ICP (Phase 3)

| Method | Path | Permission |
|---|---|---|
| POST | `/contacts/{id}/enrich` | enrichment.run |
| POST | `/companies/{id}/enrich` | enrichment.run |
| POST | `/contacts/bulk/enrich` | enrichment.bulk |
| GET | `/enrichment-jobs/{id}` | enrichment.run |
| POST | `/enrichment-jobs/{id}/retry` | enrichment.run |
| GET | `/contacts/{id}/enrichment` | contacts.read |
| GET | `/companies/{id}/enrichment` | companies.read |
| GET | `/enrichment/conflicts` | enrichment.manage |
| POST | `/enrichment/conflicts/{id}/resolve` | enrichment.manage |
| GET | `/icp-profile` | icp.read |
| PUT | `/icp-profile` | icp.manage |
| POST | `/icp-profile/preview` | icp.manage |
| GET | `/contacts/{id}/icp-score` | icp.read |

## Relationships and activities (Phase 4)

| Method | Path | Permission |
|---|---|---|
| GET | `/contacts/{id}/companies` | contacts.read |
| POST | `/companies/{id}/contacts` | contacts.update |
| PATCH | `/contact-company-relationships/{id}` | contacts.update |
| DELETE | `/contact-company-relationships/{id}` | contacts.update (sets `ended_at`) |
| GET | `/contacts/{id}/activities` | contacts.read |
| POST | `/contacts/{id}/activities` | notes.manage |
| GET | `/companies/{id}/activities` | companies.read |
| POST | `/companies/{id}/activities` | notes.manage |

## Lists and segments (Phase 5)

| Method | Path | Permission |
|---|---|---|
| POST / GET | `/lists` | lists.create / lists.read |
| GET / PATCH / DELETE | `/lists/{id}` | lists.read / update / delete |
| POST | `/lists/{id}/contacts` | lists.update (body: ids, or `segment_id`) |
| DELETE | `/lists/{id}/contacts/{contact_id}` | lists.update |
| POST / GET | `/segments` | segments.create / read |
| GET / PATCH / DELETE | `/segments/{id}` | segments.read / update / delete |
| POST | `/segments/preview` | segments.read (unsaved rules) |
| POST | `/segments/{id}/preview` | segments.read |
| GET | `/segments/{id}/explain/{contact_id}` | segments.read |

**Segment rules shape:**
```json
{
  "op": "and",
  "conditions": [
    { "field": "company.industry", "operator": "eq", "value": "SaaS" },
    { "field": "company.employee_range", "operator": "in", "value": ["50-200", "201-500"] },
    { "field": "email_verification_status", "operator": "eq", "value": "valid" },
    { "field": "icp_score", "operator": "gte", "value": 70 },
    { "op": "or", "conditions": [
      { "field": "country", "operator": "eq", "value": "GB" },
      { "field": "country", "operator": "eq", "value": "IE" } ] }
  ]
}
```
Fields and operators come from a server allow-list; anything else is `422`.

## Campaign audience (Phase 6)

| Method | Path | Permission |
|---|---|---|
| PATCH | `/campaigns/{id}` (adds `audience_type`, `audience_ref_id`, `enrollment_mode`) | campaigns.update |
| POST | `/campaigns/{id}/audience/preview` | campaigns.read |
| GET | `/campaigns/{id}/audience` | campaigns.read |
