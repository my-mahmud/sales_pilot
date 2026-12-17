# Audience Contract

How another module, first of all campaigns in Phase 6, reads the contacts in a CRM list
or segment (SEG-09). Written in Phase 5. Code: `apps/api/app/services/segments/audience.py`.

## 1. What an audience is

An audience is either:

| Kind | What it holds | Changes when |
|---|---|---|
| `list` | Contacts someone added by hand, by selection or from a segment | A person adds or removes a contact |
| `segment` | Saved AND/OR rules, evaluated against current CRM data | Any contact or company field the rules read changes |

v1 audiences hold **contacts only** (decision 12).

These contacts are never part of an audience:
- archived or deleted contacts;
- contacts from another organization.

A list keeps its membership row for an archived contact. The contact simply drops out of the
audience until it is restored.

## 2. Asking for an audience

```python
from app.services.segments.audience import AudienceRef, audience_page, audience_count, contains

ref = AudienceRef("segment", segment_id)        # or AudienceRef("list", list_id)
total = await audience_count(db, org_id, ref, actor=user)

cursor = None
while True:
    page = await audience_page(db, org_id, ref, after=cursor, limit=1000, actor=user)
    enroll(page.contact_ids)                    # your work here
    if page.next_cursor is None:
        break
    cursor = page.next_cursor
```

| Call | Returns |
|---|---|
| `audience_page(db, org_id, ref, after=None, limit=1000, actor=None)` | `AudiencePage(contact_ids, next_cursor, segment_version)` |
| `audience_count(db, org_id, ref, actor=None)` | Number of contacts in the audience now |
| `contains(db, org_id, ref, contact_id, actor=None)` | Whether this contact is in the audience now |

- **Paging is keyset by contact id.** Pages come in ascending id order, `after` is the last id
  of the previous page, and `limit` can be at most 5,000. A contact inserted or removed while
  you page is never skipped or repeated within the remaining pages.
- **`segment_version`** is the version of the segment's rules that were read; it is `None` for a
  list. Store it next to a snapshot so you can tell which rules produced it.
- **Errors:** a list or segment that is missing, deleted or belongs to another org raises
  `NotFoundError` (HTTP 404 at the API).
- **Visibility (SEG-10):**
  - `actor=user` applies what that user may see. Today that means every org contact if they
    hold `contacts.read`, and none if they do not.
  - `actor=None` is for system jobs that run with no user, such as ongoing enrollment. These
    see all contacts in the org.
  - Owner-scoped visibility, if added later, changes `evaluator.visible_contacts` only, and
    every consumer follows.

## 3. Live or snapshot?

Every call is **live**. A segment is evaluated against the data as it is at the moment of the
call (decision 11), and a list returns its current members. Nothing is materialized.

The consumer chooses the behaviour it needs:

| Campaign `enrollment_mode` | What Phase 6 does with this contract |
|---|---|
| `snapshot` | Page through the audience once at launch and store the ids, plus `segment_version`, in `campaign_audience_snapshots`. Later CRM edits do not change who was enrolled. |
| `ongoing` | On a schedule, page through again and enroll new ids. At send time, call `contains()` and stop contacts that no longer match. |

Eligibility rules still belong to the campaign. Checks such as valid email, unsubscribed,
suppressed, or already enrolled are applied by Phase 6 at enrollment and again at send time.
An audience answers only "who is in it", not "who may be emailed".

## 4. Limits

| Limit | Value | Where |
|---|---|---|
| Preview row cap (count reported as `cap`, `capped: true`) | 100,000 | `settings.segment_max_rows` |
| Add-segment-to-list job cap | 100,000 contacts per run | same setting |
| Page size for `audience_page` | 1 to 5,000 | `audience.MAX_PAGE` |
| Conditions per segment | 50 | `rules.MAX_CONDITIONS` |
| Group nesting | 4 levels | `rules.MAX_DEPTH` |
| Values in one `in` / `not_in` | 500 | `rules.MAX_LIST_VALUES` |

`audience_page` itself is **not** capped. Paging a 300,000-contact segment returns all of
them. The cap only bounds interactive previews and the list-fill job.

## 5. Segment rules (for builders and API clients)

```json
{ "op": "and", "conditions": [
    { "field": "company.industry", "operator": "eq", "value": "SaaS" },
    { "field": "company.employee_count", "operator": "gte", "value": 50 },
    { "field": "contact.verification_status", "operator": "eq", "value": "valid" },
    { "op": "or", "conditions": [
        { "field": "contact.icp_score", "operator": "gte", "value": 70 },
        { "field": "contact.seniority", "operator": "in", "value": ["vp", "c_level"] } ] } ] }
```

The server allow-list is `GET /segments/fields`. Unknown fields, operators, value types or keys
return `422`, with `errors` keyed by the path of the bad node, for example
`rules.conditions[1].operator`.

| Type | Fields | Operators |
|---|---|---|
| string | `contact.name`, `contact.email`, `contact.email_domain`, `contact.job_title`, `contact.department`, `contact.country`, `company.name`, `company.domain`, `company.industry`, `company.country` | `eq`, `neq`, `in`, `not_in`, `contains`, `is_empty`, `is_not_empty` (case-insensitive) |
| enum | `contact.verification_status` (incl. `unverified` = never checked), `contact.seniority`, `contact.source`, `contact.lifecycle_status`, `contact.icp_band`, `company.size_range` | `eq`, `neq`, `in`, `not_in`, `is_empty`, `is_not_empty` |
| number | `contact.icp_score`, `company.employee_count` | `eq`, `neq`, `gte`, `lte`, `is_empty`, `is_not_empty` |
| date | `contact.created_at`, `contact.last_activity_at` | `before`, `after`, `is_empty`, `is_not_empty`. Value `YYYY-MM-DD`, an ISO datetime, or relative `-30d` |
| boolean | `contact.is_decision_maker` | `eq`, `is_empty`, `is_not_empty` |
| user | `contact.owner` | `eq`, `neq`, `in`, `not_in`, `is_empty`, `is_not_empty` (user ids) |
| tags | `contact.tags` (tags on the contact's leads), `company.tags` | `in`, `not_in`, `is_empty`, `is_not_empty` (tag names) |
| lists | `membership.list` | `in`, `not_in` (list ids of the same org) |

Semantics:
- `company.*` fields read the contact's **primary** company (decision 3).
- **Negative operators include empty values.** `neq` and `not_in` match contacts whose field
  is empty, so "industry is not SaaS" includes contacts with no industry. To exclude empty
  values as well, add `is_not_empty`.
- `is_empty` on text means NULL or blank.
- `before` X means earlier than X. `after` X means at or after X.
- **Empty groups** add no constraint and are dropped from their parent group, so an empty OR
  never widens a rule. A rule set with no conditions at all matches every visible contact.

## 6. Events

| Event | Recorded as |
|---|---|
| Contact added to / removed from a list | `list_member_added` / `list_member_removed` activity on the contact (`entity_type = contact_list`). Does not move `last_activity_at` |
| Segment evaluated | Metric `segment.evaluated{kind}` and histogram `segment.evaluation.duration{kind}` (`kind` = preview, save, list_add) |
| List or segment created / changed / deleted | Audit log (`resource_type` = `contact_list` / `segment`) |
| Contact merged | Memberships move to the kept contact; undo puts them back |
