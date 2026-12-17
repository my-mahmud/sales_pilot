# Phase 5: Lists and Segmentation

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).

**PRD reference:** 5.6 (SEG-01 to SEG-10), 16 Phase 5
**Depends on:** Phase 4 PASS
**Status:** Built on `feature/crm-experience`. Awaiting demo and contract review (pass standard items 1 and 3)

## 1. Objective

Users build reusable audiences: static lists with explicit membership and dynamic segments
from saved AND/OR rules over current CRM data, with a preview and a plain explanation of why
each contact matches. Define the contract campaigns will use in Phase 6.

## 2. Existing code to reuse

- `tags` / `lead_tags` (tags remain a filter field, lists are separate).
- Contact search filters built in Phase 4 (same query builder).
- `segment.evaluated` and `list.membership_changed` events feed `ActivityService`.

## 3. Scope

**In scope**
- `contact_lists`, `contact_list_memberships`, `segments` (rule JSON).
- Rule engine: AND/OR groups, operators (`=`, `!=`, `in`, `not in`, `contains`, `>=`, `<=`,
  `is empty`, `before`, `after`) over the PRD section 5.6 initial filter fields.
- Live evaluation with row cap, cached counts, readable rule summary.
- Audience contract for campaigns.

**Out of scope**
- Selecting audiences inside campaigns (Phase 6). Company lists (v1 is contacts only, Phase 0
  decision Q12).

## 4. Targets (deliverables)

### Backend
- [x] Migrations: `contact_lists`, `contact_list_memberships` (unique list+contact, added_by,
      added_at, source), `segments` (name, rules JSONB, version, last_count, last_evaluated_at).
- [x] `services/segments/rules.py`: validate rule JSON against an allow-list of fields and
      operators; compile to a SQLAlchemy expression (no raw SQL from user input).
- [x] `services/segments/explain.py`: for a contact, return which conditions matched.
- [x] Permission-aware evaluation: segment results only include contacts the user may see
      (SEG-10).
- [x] Indexes for every filter field not already indexed.
- [x] `docs/crm/audience-contract.md`: how a consumer asks for an audience, gets a
      paginated stream of contact IDs, and whether it is a snapshot or live (input to Phase 6).

### API
- [x] `POST/GET /api/v1/lists`, `GET /lists/{id}`, `POST /lists/{id}/contacts` (bulk add by
      IDs or by segment), `DELETE /lists/{id}/contacts/{contact_id}`.
- [x] `POST/GET /api/v1/segments`, `GET /segments/{id}`, `PATCH /segments/{id}`,
      `POST /segments/{id}/preview` (count + first page), `GET /segments/{id}/explain/{contact_id}`.
- [x] `POST /segments/preview` for unsaved rules (builder live preview).

### Frontend
- [x] Lists page: create, rename, archive, view members, add from contacts list selection.
- [x] Segment builder: field picker, operator, value, nested AND/OR groups, live count,
      readable summary ("SaaS companies with 50 to 500 staff, valid email, ICP at least 70").
- [x] "Why does this contact match?" on segment member rows.
- [x] Contact detail shows lists and matching segments.

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| Correct rules | Rule engine cases vs. hand-computed expected sets | 100% match |
| Live membership | Change a field, re-preview segment | Membership updates with no manual step |
| Safe input | Unknown field or operator in rules | Rejected with 422 |
| Speed | Preview on 100,000 contacts with 4 conditions (p95) | under 1 s |
| Tenant safety | Segment returns contacts from another org | 0 |

## 6. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| SEG-01, 02 | Must | Lists + memberships |
| SEG-03, 04, 05 | Must | Segments + rule engine |
| SEG-06 | Must | Preview endpoints |
| SEG-07 | Must | Live evaluation |
| SEG-08 | Should | Explain endpoint |
| SEG-09 | Must (marketing) | Audience contract doc (implemented in Phase 6) |
| SEG-10 | Must | Permission-aware evaluation |

## 7. Tests required

- Unit: every operator; nested groups; empty groups; rule validation; explain output.
- Integration: list add/remove; bulk add from segment; preview counts; permission filtering.
- Resilience: large segment evaluation (100,000 rows) stays under the row cap and time limit.

## 8. Pass Standard

Phase 5 passes when:
1. All Must rows are done and demoed.
2. Goals in section 5 meet target.
3. Audience contract is written and reviewed.
4. Global gates A to H are green.

## 9. Results (2026-12-17)

| Goal | Result |
|---|---|
| Correct rules | `test_every_operator_matches_hand_computed_sets` (44 cases, every operator and field type) and `test_nested_and_empty_groups`: all match the hand-computed sets |
| Live membership | `test_saved_segment_preview_explain_and_live_membership`: a contact edit changes the next preview with no manual step |
| Safe input | `test_rule_validation_rejects_unsafe_input`: unknown field/operator/key, wrong value type, too deep, too many conditions, non-object rules all return 422 |
| Speed | p95 **143 ms** for preview of 100,000 contacts with 4 conditions (company join included) (`test_preview_on_100k_contacts_is_fast_and_capped`); the row cap reports `capped` |
| Tenant safety | `test_other_organization_never_sees_audiences`: 0 cross-org contacts; another org's list id in a rule is 422; other org's ids are skipped on list add |

Timings are from the local test database, not production. Audience contract:
[`docs/crm/audience-contract.md`](../../docs/crm/audience-contract.md), with code in
`apps/api/app/services/segments/audience.py` and `test_audience_stream_pages_by_cursor`.

## 10. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-17 | Field allow-list lives in `services/segments/fields.py`; field keys are namespaced (`contact.*`, `company.*`, `membership.list`) and exposed by `GET /segments/fields` | One source for validation, SQL and the builder UI; no user text reaches SQL |
| 2026-12-17 | Company fields read the contact's **primary** company only | Decision 3; "any company ever" would surprise users and need a different join |
| 2026-12-17 | `neq` / `not_in` include contacts whose field is empty; `is_not_empty` excludes them | Matches how people read "industry is not SaaS"; the opposite is one extra condition |
| 2026-12-17 | Text comparisons are case-insensitive; `contains` escapes `%` and `_` | Data is entered inconsistently; wildcards in user input are literal |
| 2026-12-17 | Dates accept `YYYY-MM-DD`, ISO datetimes or relative `-30d` | "Active in the last 30 days" must stay correct without editing the segment daily |
| 2026-12-17 | Empty groups add no constraint and are dropped from their parent; no conditions = all visible contacts | An empty OR must never widen a rule to everyone |
| 2026-12-17 | Rule errors are 422 (`RuleValidationError`) with `errors` keyed by node path, e.g. `rules.conditions[1].operator` | Pass goal "Safe input"; lets the builder point at the bad condition |
| 2026-12-17 | Limits: 50 conditions, 4 levels of nesting, 500 values per `in`, preview row cap 100,000 (`segment_max_rows`) | Bounded cost per evaluation |
| 2026-12-17 | Audiences exclude archived and deleted contacts; list rows for archived contacts are kept | An archived contact must not be emailed, but restoring it restores its lists |
| 2026-12-17 | SEG-10 visibility is one function, `evaluator.visible_contacts(user)`: org, not deleted/archived, and only with `contacts.read` | Today every role with `contacts.read` sees all org contacts (permissions.md); owner scoping later changes one place |
| 2026-12-17 | Adding by ids runs in the request (≤5,000, idempotent, reports added/already/skipped); adding a segment is a `list_add_segment` CRM job (202) with an optional idempotency key | Gate D for the bulk path; quick feedback for selections |
| 2026-12-17 | A list filled from a segment is a snapshot; it does not follow later segment changes | Lists are static by definition (SEG-01); the live option is the segment itself |
| 2026-12-17 | `list_member_added/removed` activities are written without moving `contacts.last_activity_at` | Tidying a list is not engagement; it must not change "last activity" segments |
| 2026-12-17 | Segment `version` bumps only when the canonical rules change; renames don't. `last_count` refreshes on save and saved preview | Snapshots can record which rules produced them (audience contract) |
| 2026-12-17 | List and segment names are unique per org, case-insensitive (409) | Avoids two "Q1 webinar" lists in campaign pickers |
| 2026-12-17 | Merge moves list memberships to the kept contact; where both were members the merged contact's row is dropped and recorded so undo restores it | DQ-08 for Phase 5 data |
| 2026-12-17 | Tags field = tags on the contact's leads (`contact.tags`) or its primary company (`company.tags`); contacts have no tags of their own yet | Reuses `lead_tags` / `company_tags` as section 2 asks |
| 2026-12-17 | Indexes added: `contacts(org, icp_band)`, `contacts(org, split_part(email_normalized,'@',2))`, `companies(org, industry/country/employee_count)`. Text `contains` uses a scan within the org (no pg_trgm) | Meets the speed goal at 100k; trigram indexes if `contains` gets slow |
