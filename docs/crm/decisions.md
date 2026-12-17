# CRM Foundation: Phase 0 Decisions

Answers to PRD section 18 ("Open Product and Engineering Decisions").
Source: owner answers on 16 Dec 2026. Rows marked **default** were not asked directly; they
follow from the answers and can be changed before Phase 1 starts.

| # | Question | Decision | Source |
|---|---|---|---|
| 1 | Migrate `leads` into `contacts`, or keep separate? | **Keep both independent.** `leads` stays the outreach/sales record and keeps all 12 tables that point at it. `contacts` is the CRM identity record. The link `leads.contact_id` stays **optional**. | Owner |
| 1a | Copy existing leads into contacts at go-live? | **Yes, one-time copy, then link.** Each lead creates or finds a contact; `leads.contact_id` is set. | Owner |
| 1b | Do new leads create contacts after go-live? | **No.** A new lead links to a contact only if one with the same normalized email already exists. Contacts never create leads, except Phase 6 campaign enrollment (row 15). | Default |
| 2 | Multiple emails per contact in v1? | **No.** One primary email (`contacts.email`). `contact_emails` is designed but not built. | Default |
| 3 | Multiple company relationships over time? | **Yes, many with one primary.** New `contact_company_relationships` table. `contacts.company_id` stays as the current-primary pointer for existing code. | Owner |
| 4 | First verification provider? | **Built-in checks now** (syntax, domain, MX, disposable). The adapter interface is designed for **ZeroBounce, NeverBounce and Hunter**; all three adapters are built later. | Owner |
| 5 | Fallback automatic or user-triggered? | **Automatic, org-configurable, off by default.** Fallback runs only on `error` or `unknown`. Only relevant once two or more external adapters exist. | Default |
| 6 | Verification freshness period? | **90 days**, configurable per organization. | Owner |
| 7 | Fields required to create a contact? | **Email, or first name + phone.** Requires `contacts.email` to become nullable (see migration plan). | Owner |
| 8 | Which duplicates auto-merge? | **Exact normalized email within one organization only.** Every other signal (phone, name + company, domain) goes to the review queue. Never auto-merge on name alone. | Owner |
| 9 | Enrichment providers in the first release? | **Existing AI research agent** (`agents/research_agent.py`). Values are stored as `ai_inferred`. Paid providers (Apollo, Hunter, Clearbit) plug into the same interface later. | Owner |
| 10 | Which ICP criteria are configurable? | **All five, per organization:** industry, company size, geography, role/seniority, technology. Weights 0 to 100. One active profile per org in v1. | Default |
| 11 | Segments live, cached or materialized? | **Live evaluation + cached count.** Row cap per preview; materialize later only if p95 exceeds target. | Owner |
| 12 | Lists hold companies as well as contacts? | **Contacts only** in v1. | Default |
| 13 | Retention for provider responses and research sources? | **12 months** for raw provider responses and research source snapshots. Normalized results stay until the contact is deleted. | Owner |
| 14 | Roles that can export, merge, bulk-verify, bulk-enrich? | **Owner and admin only.** Single-record verify/enrich open to manager and sales. Full matrix in [permissions.md](permissions.md). | Owner |
| 15 | Map campaign history to contacts? | **Through `leads.contact_id`.** The one-time copy (row 1a) links historical emails, replies and meetings to contacts via their lead. In Phase 6, a campaign using a CRM list/segment **creates or finds a linked lead** per contact, so the campaign engine runs unchanged. | Owner |

## Phase 1 ingestion decisions (16 Dec 2026)

| # | Question | Decision | Source |
|---|---|---|---|
| P1-1 | Ways leads come in | **Single entry, CSV upload, and a scheduled Google Sheet sync.** All three use `services/crm/acquisition_service.py`. | Owner |
| P1-2 | Where ingested rows are saved | **Lead (status `new`) + linked contact** (found or created by normalized email). | Owner |
| P1-3 | Status for new leads | **Existing `new`**, no new `init` value. | Owner |
| P1-4 | How the sheet is read | **Shared link** ("Anyone with the link can view"), downloaded as CSV. No Google login. | Owner |
| P1-5 | Schedule | **Many sources per org, each with its own daily time + timezone**, a "Run now" button and run history. | Owner |
| P1-6 | Duplicate email (already a lead in the org, or earlier in the same file) | **Skip and log** with row number and reason; the existing lead is not changed. | Owner |
| P1-7 | Rows without email | **Rejected** ("Email is required."). Applies to CSV and sheet rows. | Owner |
| P1-8 | Single entry with a duplicate email | **Blocked: 409 Conflict** with `existing_lead_id`, same rule as CSV and Sheet. Email still optional for single entry (unchanged form). | Owner (2026-12-16) |

Decision 7 above (contact = email or first name + phone) still applies to manual
*contact* creation, which arrives with the Contacts screens later in Phase 1.

## Consequences to keep in mind

1. **Two records per person is expected.** A person can be a contact and also one or more
   leads. The CRM shows linked leads on the contact page; leads are not deduplicated against
   each other by this project.
2. **Lead edits don't update contacts** (and the reverse), because they are independent. If
   the owner later wants sync, it is a new decision, not a bug.
3. **`leads.status` keeps its mixed pipeline values** (`researching`, `contacted`,
   `won` ...). The new `contacts.lifecycle_status` is clean and separate, as the PRD asks.
4. **Contacts without email** (phone-only) cannot be email-verified or enrolled in email
   campaigns. Eligibility rules in Phase 6 skip them with reason `no_email`.

## Change log

| Date | Change | By |
|---|---|---|
| 2026-12-16 | Initial decisions recorded | Owner + Claude |
