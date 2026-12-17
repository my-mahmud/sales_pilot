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
| GET | `/contacts` | contacts.read | Filters: `search`, `company_id`, `owner_id`, `source[]`, `lifecycle_status[]`, `verification_status[]` (incl. `unverified`), `icp_profile_id`, `icp_score_min/max`, `icp_band[]`, `seniority[]`, `department[]`, `enrichment_status[]`, `job_title` (contains), `has_company`, `created_after/before`, `last_activity_after/before`, `ids[]`, `list_id`, `archived`. Sort adds `last_activity_at` |
| GET | `/contacts/{id}` | contacts.read | Includes primary company, latest verification, latest ICP score, linked lead ids |
| PATCH | `/contacts/{id}` | contacts.update | Manual edits set field source to `manual_verified` |
| DELETE | `/contacts/{id}` | contacts.delete | Archive (sets `archived_at`, `lifecycle_status=archived`); never touches leads |
| POST | `/contacts/{id}/restore` | contacts.delete | Unarchive |
| POST | `/contacts/{id}/merge` | contacts.merge | Phase 4. Body `{ merge_ids[1..10], field_choices{field: contact_id}, duplicate_candidate_id? }`. `409` if a contact was already merged |
| GET | `/contacts/{id}/merges` | contacts.merge | Phase 4. Merges into this contact |
| GET | `/contacts/{id}/audit` | contacts.update | Phase 4. Who changed what (audit log rows for the contact) |
| GET | `/contacts/export` | contacts.export | Phase 4. Same filters as the list; returns `text/csv` (max 50,000 rows, formula-escaped). Writes an `export` audit entry. Synchronous at this size; a 202 job is a later change if exports grow |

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

## Relationships, timeline, duplicates (Phase 4, built)

| Method | Path | Permission | Notes |
|---|---|---|---|
| GET | `/contacts/{id}/companies` | contacts.read | `include_ended` |
| POST | `/contacts/{id}/companies` | contacts.update | `{ company_id, relationship_type, title, is_primary, started_at }`. `409` if already linked |
| GET | `/companies/{id}/contacts` | companies.read | `search`, `include_ended`, paging |
| POST | `/companies/{id}/contacts` | contacts.update | `{ contact_id, ... }` |
| PATCH | `/contact-company-relationships/{id}` | contacts.update | type, title, `started_at`, `is_primary` (demotes the old primary), `ended_at` |
| DELETE | `/contact-company-relationships/{id}` | contacts.update | Sets `ended_at`; the next current relationship becomes primary |
| GET | `/contacts/{id}/activities` | contacts.read | `type[]`, paging (max 100), newest first |
| POST | `/contacts/{id}/activities` | notes.manage | Note or call (below). 201 |
| PATCH / DELETE | `/contacts/{id}/notes/{note_id}` | notes.manage | |
| GET | `/companies/{id}/activities` | companies.read | `type[]`, `include_contacts` (events of current contacts) |
| POST | `/companies/{id}/activities` | notes.manage | |
| GET | `/duplicates` | duplicates.read | `status` (`open`, `dismissed`, `merged`), `contact_id`, paging |
| POST | `/duplicates/scan` | duplicates.resolve | 202 + CRM job (`duplicate_scan`) |
| GET | `/duplicates/{id}` | duplicates.read | Pair with both contacts side by side |
| POST | `/duplicates/{id}/dismiss` | duplicates.resolve | Not the same person; never re-queued |
| GET | `/contact-merges` | contacts.merge | Merge history |
| POST | `/contact-merges/{id}/revert` | contacts.merge | Undo. `409` if the merged email is taken again |
| GET | `/crm-jobs/{id}` | contacts.read | `{ status, total, processed, result, error_message }` |

**Timeline item:** `{ id, activity_type, summary, actor_id, actor_name, source (user/system), lead_id,
company_id, contact_id, entity_type, entity_id, body, metadata, occurred_at }`. `entity_type`/`entity_id`
is the related record (email, meeting, note, campaign, contact_list, ...).

**Log activity:** `{ "type": "note" | "call", "content": "...", "occurred_at"?, "is_pinned"?,
"call"?: { "direction": "outbound|inbound", "outcome": "connected|no_answer|voicemail|busy|wrong_number",
"duration_minutes" }, "idempotency_key"? }`. The same key from the same user returns the first activity.

## Lists and segments (Phase 5, built)

| Method | Path | Permission | Notes |
|---|---|---|---|
| GET | `/lists` | lists.read | `search`, `include_archived`, paging. Each row has `member_count` |
| POST | `/lists` | lists.create | `{ name, description? }`. `409` on a duplicate name (case-insensitive) |
| GET | `/lists/{id}` | lists.read | |
| PATCH | `/lists/{id}` | lists.update | `{ name?, description?, archived? }` |
| DELETE | `/lists/{id}` | lists.delete | Soft delete; contacts untouched. 204 |
| POST | `/lists/{id}/contacts` | lists.update | `{ contact_ids[≤5000] }` → 200 `{ added, already_members, skipped }`; or `{ segment_id, idempotency_key? }` → 202 + CRM job `list_add_segment`. `400` if the list is archived |
| DELETE | `/lists/{id}/contacts/{contact_id}` | lists.update | 204; `404` if not a member |
| GET | `/contacts?list_id=` | contacts.read | List members, with every contact filter |
| GET | `/contacts/{id}/lists` | lists.read | Memberships with `source` and who added |
| GET | `/contacts/{id}/segments` | segments.read | Saved segments the contact matches now |
| GET | `/segments/fields` | segments.read | The allow-list: fields, types, operators, choices |
| GET | `/segments` | segments.read | `search`, `include_archived`, paging. Rows carry `summary`, `last_count` |
| POST | `/segments` | segments.create | `{ name, description?, rules }`. `422` on bad rules, `409` on duplicate name |
| GET / PATCH / DELETE | `/segments/{id}` | segments.read / update / delete | A rules change bumps `version` and refreshes `last_count` |
| POST | `/segments/preview` | segments.read | `{ rules, page, page_size≤100 }` → `{ count, capped, cap, summary, contacts[], duration_ms }` |
| POST | `/segments/{id}/preview` | segments.read | Same, for saved rules; updates `last_count` |
| GET | `/segments/{id}/explain/{contact_id}` | segments.read | Tree of conditions with `matched` and the contact's `actual` value |

Full rules, operators and the campaign-facing contract: [audience-contract.md](audience-contract.md).

**Segment rules shape:**
```json
{
  "op": "and",
  "conditions": [
    { "field": "company.industry", "operator": "eq", "value": "SaaS" },
    { "field": "company.size_range", "operator": "in", "value": ["51-200", "201-1000"] },
    { "field": "contact.verification_status", "operator": "eq", "value": "valid" },
    { "field": "contact.icp_score", "operator": "gte", "value": 70 },
    { "op": "or", "conditions": [
      { "field": "contact.country", "operator": "eq", "value": "GB" },
      { "field": "contact.country", "operator": "eq", "value": "IE" } ] }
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
