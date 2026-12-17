# Phase 6: Marketing Integration

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Existing campaigns, sequences, sending and tracking keep working. This phase connects them
> to CRM audiences; it does not rebuild them.

**PRD reference:** 6 (workflow rules), 5.6 SEG-09, 11, 16 Phase 6
**Depends on:** Phase 5 PASS
**Status:** Not started

## 1. Objective

Campaigns pick their audience from CRM lists and segments, re-check eligibility and
suppression at send time, record which audience was used, and write email activity back to
the CRM timeline. The CRM stays the only source of truth for contacts.

## 2. Existing code to reuse

- `services/campaigns`, `campaign_lead_repository.py`, `workers/campaign_scheduler_tasks.py`
- `services/email/email_sending_service.py`, `email_tracking_service.py`
- `services/lead_suppression.py`, unsubscribe flow, `/unsubscribe/[token]`
- Prompts `prompts/07-email-sending.txt`, `08-email-tracking.txt`, `11-campaigns-sequences.txt`
  for the existing module contracts.

## 3. Scope

**In scope**
- Campaign audience source: manual leads (existing), CRM list, or CRM segment.
- Enrollment mode per campaign: one-time snapshot or ongoing evaluation (PRD section 6).
- Eligibility policy at send time: suppression, unsubscribe, verification status policy,
  archived contacts, missing email.
- Audience snapshot table for reproducibility.
- Email events (sent, opened, clicked, bounced, replied) to contact timeline.
- Mapping existing campaign history to contact IDs (PRD section 18 Q15).

**Out of scope**
- New campaign builder, multi-channel automation, attribution (later phases).

## 4. Targets (deliverables)

### Backend
- [ ] Migration: `campaigns.audience_type` (`manual | list | segment`), `audience_ref_id`,
      `enrollment_mode` (`snapshot | ongoing`); `campaign_audience_snapshots`
      (campaign, contact, evaluated_at, segment_version).
- [ ] Enrollment: for each eligible contact, find or create the `lead` linked to it so the
      existing campaign engine (which uses `lead_id`) runs unchanged.
- [ ] `EligibilityService.check(contact, campaign)` called **at send time** in the sending
      task, not only at enrollment. Reasons recorded on skip.
- [ ] Org setting: which verification statuses may receive email (default: `valid` only;
      `catch_all` and `risky` opt-in; `invalid` never).
- [ ] Ongoing mode: scheduled job enrolls new segment members and stops contacts who no
      longer match (configurable).
- [ ] Backfill: link historical `emails`, `campaign_leads` and replies to `contact_id` via
      `leads.contact_id`; create timeline activities idempotently.

### API
- [ ] Campaign create/update accepts audience fields; `GET /campaigns/{id}/audience` returns
      count, snapshot info and skip reasons.
- [ ] `POST /campaigns/{id}/audience/preview` (eligible vs. excluded with reasons).

### Frontend
- [ ] Campaign wizard audience step: Leads (existing) / List / Segment, with eligible count
      and excluded breakdown.
- [ ] Campaign detail shows audience source and snapshot time.
- [ ] Contact timeline shows email events with links to the campaign and message.

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| Single source of truth | Contacts created by campaign code outside the CRM services | 0 |
| Compliance | Sends to suppressed, unsubscribed or `invalid` contacts in tests | 0 |
| Send-time check | Contact unsubscribes after enrollment, before send | Not sent |
| Reproducible | Snapshot campaigns: audience re-listed after CRM edits | unchanged |
| Feedback loop | Email events visible on contact timeline | 100% of tracked events |
| No regression | Existing manual-lead campaigns | Work unchanged |

## 6. Requirement coverage

| PRD item | Delivered by |
|---|---|
| SEG-09 | Audience selection in campaigns |
| Section 6 rule: re-check at send time | EligibilityService in send task |
| Section 6 rule: snapshot vs. ongoing | `enrollment_mode` + snapshots |
| Section 11: verification is not consent; suppression | Eligibility policy |
| Section 18 Q15 | Historical backfill |

## 7. Tests required

- Unit: eligibility rules matrix (every verification status x suppression x unsubscribe x
  archived).
- Integration: campaign from list; from segment (snapshot and ongoing); unsubscribe between
  enrollment and send; activity written on each email event.
- Resilience: segment membership churn during an ongoing campaign; duplicate tracking webhook.
- Regression: `test_campaigns.py`, `test_campaign_automation.py`, `test_email_sending.py`,
  `test_email_tracking.py`, `test_inbound_replies.py` green.

## 8. Pass Standard

Phase 6 passes when:
1. Everything in sections 4 and 6 is done and demoed.
2. Goals in section 5 meet target. The compliance goal must be exactly 0.
3. Compliance review sign-off recorded in the Decision log (PRD section 11).
4. The PRD section 19 Definition of Done is met in full.
5. Global gates A to H are green.

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
