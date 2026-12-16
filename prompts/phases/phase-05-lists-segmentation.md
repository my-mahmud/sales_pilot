# Phase 5: Lists and Segmentation

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).

**PRD reference:** 5.6 (SEG-01 to SEG-10), 16 Phase 5
**Depends on:** Phase 4 PASS
**Status:** Not started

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
- [ ] Migrations: `contact_lists`, `contact_list_memberships` (unique list+contact, added_by,
      added_at, source), `segments` (name, rules JSONB, version, last_count, last_evaluated_at).
- [ ] `services/segments/rules.py`: validate rule JSON against an allow-list of fields and
      operators; compile to a SQLAlchemy expression (no raw SQL from user input).
- [ ] `services/segments/explain.py`: for a contact, return which conditions matched.
- [ ] Permission-aware evaluation: segment results only include contacts the user may see
      (SEG-10).
- [ ] Indexes for every filter field not already indexed.
- [ ] `docs/crm/audience-contract.md`: how a consumer asks for an audience, gets a
      paginated stream of contact IDs, and whether it is a snapshot or live (input to Phase 6).

### API
- [ ] `POST/GET /api/v1/lists`, `GET /lists/{id}`, `POST /lists/{id}/contacts` (bulk add by
      IDs or by segment), `DELETE /lists/{id}/contacts/{contact_id}`.
- [ ] `POST/GET /api/v1/segments`, `GET /segments/{id}`, `PATCH /segments/{id}`,
      `POST /segments/{id}/preview` (count + first page), `GET /segments/{id}/explain/{contact_id}`.
- [ ] `POST /segments/preview` for unsaved rules (builder live preview).

### Frontend
- [ ] Lists page: create, rename, archive, view members, add from contacts list selection.
- [ ] Segment builder: field picker, operator, value, nested AND/OR groups, live count,
      readable summary ("SaaS companies with 50 to 500 staff, valid email, ICP at least 70").
- [ ] "Why does this contact match?" on segment member rows.
- [ ] Contact detail shows lists and matching segments.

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

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
