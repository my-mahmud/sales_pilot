# SalesPilot: CRM Foundation Phases

Source of truth: [`lead_acquisition_enrichment_crm_prd.md`](../../lead_acquisition_enrichment_crm_prd.md) (PRD v1.0, 16 Dec 2026).

These phases extend the **existing** SalesPilot application. Nothing here replaces or removes
what already works: leads, companies, campaigns, AI research, email generation, sending,
tracking, inbox, meetings, analytics and billing all stay live through every phase.

## How to use these files

1. Work one phase at a time, in order. A phase starts only when the previous phase meets its
   **Pass Standard**.
2. Give the phase file to the implementer (human or AI) as the prompt, along with
   [`00-pass-standards.md`](00-pass-standards.md). Every phase inherits those global rules.
3. Tick off the phase's checklist. Record decisions in the phase file's **Decision log**.
4. To add a new phase later (email sending upgrades, LinkedIn, opportunities and so on), copy
   [`_TEMPLATE.md`](_TEMPLATE.md) and give it the next number.

Phase 0 decisions and designs live in [`docs/crm/`](../../docs/crm/decisions.md). Every later
phase must follow them.

## Phase map

| # | Phase | PRD section | Depends on | Exit in one line |
|---|---|---|---|---|
| 0 | [Architecture and discovery](phase-00-architecture-discovery.md) | 16, 18 | none | Domain model, migration plan, provider interface and API contract approved |
| 1 | [Acquisition and data quality](phase-01-acquisition-data-quality.md) | 5.1, 5.2 | 0 | Users import and manage normalized, deduplicated contacts and companies |
| 2 | [Email verification](phase-02-email-verification.md) | 5.3 | 1 | Users verify addresses and see auditable outcomes |
| 3 | [Enrichment and ICP scoring](phase-03-enrichment-icp.md) | 5.4 | 1 | Users enrich records and see where data and scores came from |
| 4 | [CRM experience](phase-04-crm-experience.md) | 5.5, 5.7 | 1 (2 and 3 for full detail pages) | B2B and B2C records managed with full interaction history |
| 5 | [Lists and segmentation](phase-05-lists-segmentation.md) | 5.6 | 4 | Reusable audiences built from live CRM data |
| 6 | [Marketing integration](phase-06-marketing-integration.md) | 6, 16 | 5 | Campaigns use CRM audiences, with no second contact store |

Phases 2 and 3 are independent of each other and can run in parallel after Phase 1
(PRD section 20).

```
Phase 0 ─► Phase 1 ─┬─► Phase 2 ─┐
                    └─► Phase 3 ─┴─► Phase 4 ─► Phase 5 ─► Phase 6 ─► (future phases)
```

## Reserved for future phases

The PRD says more phases will follow. Suggested numbering so the order stays clear:

| # | Planned area | Notes |
|---|---|---|
| 7 | Email marketing and sending on CRM audiences | Builds on the existing `prompts/07-email-sending.txt` module |
| 8 | Automatic acquisition sources (ACQ-12) | Needs legal/compliance review per market (PRD section 11) |
| 9+ | Multi-channel outreach, opportunities, attribution | PRD section 3 non-goals for this release |

## Current codebase facts these phases build on

Checked on 16 Dec 2026, branch `feature/crm-foundation-phases`:

- `contacts` table already exists (`apps/api/app/models/crm/models.py`): `company_id` FK,
  unique `(organization_id, email)`, boolean `email_valid`, single `status`.
- `leads` is a separate table with optional `contact_id` and `company_id`. It drives campaigns,
  research and scoring today.
- `companies` has unique `(organization_id, domain)` and `archived_at`.
- `activities` has `lead_id` and `company_id` but **no `contact_id`**.
- `lead_scores` holds `icp_score`, `fit_score` and `factors`, keyed to leads.
- CSV import (`services/lead_import_export_service.py`) has preview and commit, but commit runs
  **inside the web request** (PRD ACQ-09 requires async).
- RBAC uses `require_permission(resource, action)` and plan gates use `require_plan_feature`
  and `require_plan_limit` (`app/auth/dependencies.py`).
- Background work runs on Celery (`app/workers/`). Telemetry, metrics and SLO signals are in
  `app/core/telemetry.py` and `docs/observability-and-reliability.md`.
- `EmailVerificationToken` / `email_verification_repository.py` handle **user account** email
  confirmation. They are not contact email verification; do not reuse or rename them.
