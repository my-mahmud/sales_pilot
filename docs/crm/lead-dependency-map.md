# Lead Dependency Map

Generated 16 Dec 2026 from branch `feature/crm-foundation-phases` (alembic head `d5b1f7e3c9a2`).

**Why this matters:** decision 1 keeps `leads` and `contacts` independent, so **none of these
dependencies change**. This map is the list of things the CRM work must not break, and the
regression scope for every phase.

## 1. Tables with a foreign key to `leads.id`

All use `ON DELETE CASCADE`. Hard-deleting a lead removes rows in every table below. The CRM
must never hard-delete a lead as a side effect of a contact action (merge, archive, delete).

| Table | Domain | Model file |
|---|---|---|
| `lead_tags` (PK part) | CRM | `models/crm/models.py` |
| `lead_scores` | CRM / AI scoring | `models/crm/models.py` |
| `notes` | CRM | `models/crm/models.py` |
| `activities` | CRM timeline | `models/crm/models.py` |
| `attachments` | CRM | `models/crm/models.py` |
| `prospect_analyses` | AI | `models/ai/models.py` |
| `campaign_leads` | Campaigns | `models/campaigns/models.py` |
| `campaign_step_runs` | Campaigns | `models/campaigns/models.py` |
| `emails` | Communication | `models/communication/models.py` |
| `conversations` | Inbox | `models/communication/models.py` |
| `messages` | Inbox | `models/communication/models.py` |
| `meetings` | Meetings | `models/communication/models.py` |

## 2. Code that reads or writes leads (non-test)

Count = lines matching `lead_id` or `Lead`. Higher counts mean tighter coupling.

| Count | File | Area |
|---|---|---|
| 101 | `api/v1/leads.py` | Lead API |
| 79 | `repositories/lead_repository.py` | Lead queries |
| 26 | `services/email/email_sending_service.py` | Sending |
| 24 | `services/lead_service.py` | Lead CRUD |
| 18 | `services/ai/prospect_analysis_service.py` | AI |
| 18 | `services/ai/email_generation_service.py` | AI |
| 15 | `services/note_service.py` | Notes |
| 15 | `services/campaigns/enrollment_service.py` | Campaigns |
| 15 | `services/attachment_service.py` | Attachments |
| 14 | `services/communication/inbound_email_service.py` | Inbox |
| 14 | `services/campaigns/campaign_scheduler_service.py` | Campaigns |
| 12 | `repositories/email_repository.py` | Email |
| 10 | `services/communication/meeting_service.py` | Meetings |
| 10 | `repositories/conversation_repository.py` | Inbox |
| 6 to 9 | `tag_repository`, `note_repository`, `attachment_repository`, `research_tasks`, `schemas/leads`, `lead_serializers`, `prospect_analysis_repository`, `campaign_lead_repository` | Mixed |
| 1 to 5 | 40 more files across API, schemas, workers, analytics, unsubscribe, tokens | Mixed |

Full list: `grep -rlE "\blead_id\b|\bLead\b" --include=*.py apps/api/app | grep -v tests`.

## 3. Current `contacts` usage

| Where | What it does |
|---|---|
| `repositories/company_repository.py` | Company > Employees tab (read-only list, filters on `Contact.status`) |
| `api/v1/companies.py`, `schemas/companies.py` | Employees endpoint and schema |
| `models/crm/models.py` | `Lead.contact_id` FK (`ON DELETE SET NULL`) exists but **nothing sets it** |

Constraint: `uq_contact_org_email (organization_id, email)`, `email NOT NULL`.

## 4. Current lead data (local dev database, 16 Dec 2026)

| Measure | Value |
|---|---|
| Organizations | 46 |
| Leads (not deleted) | 137 |
| Leads with email | 137 |
| Leads without email | 0 |
| Duplicate email groups (same org) | 0 |
| Contacts | 0 |
| Leads already linked to a contact | 0 |
| Companies | 14 |
| Activities | 876 |

Run the same queries against staging and production before the Phase 1 backfill (see
[migration-plan.md](migration-plan.md), "Sizing queries").

## 5. Impact of the chosen option

| Option | Tables to repoint | Code files touched | Risk |
|---|---|---|---|
| **Chosen: independent + optional link** | 0 | ~0 existing (new code only) | Low |
| Merge leads into contacts | 12 | ~60 | High |
| Lead requires contact | 0 | ~5 (lead create paths) | Medium |
