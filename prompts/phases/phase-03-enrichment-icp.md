# Phase 3: Enrichment and ICP Scoring

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Reuse the existing AI research agent and LangGraph engine. Do not build a second research stack.

**PRD reference:** 5.4 (ENR-01 to ENR-10), 16 Phase 3
**Depends on:** Phase 1 PASS. Can run in parallel with Phase 2.
**Status:** Not started

## 1. Objective

Enrich contacts and companies with traceable data, run AI research that is clearly labeled as
inference, and calculate a configurable, explainable ICP score per organization.

## 2. Existing code to reuse

- `agents/research_agent.py`, `workers/research_tasks.py`, `repositories/company_research_repository.py`
- AI provider settings, prompt templates and cost tracking in `services/ai`
- `lead_scores` (`icp_score`, `fit_score`, `factors`, `reasoning`): keep for leads; new ICP
  scores attach to contacts and companies and can be mirrored to `lead_scores` for
  existing campaign logic.

## 3. Scope

**In scope**
- `EnrichmentService` with the existing website/AI research agent as the first and only
  provider (Phase 0 decision 9). Every value it returns is `ai_inferred`. Paid providers plug
  in later through the same interface.
- `enrichment_jobs`, `enrichment_results`, `research_sources` with field-level provenance.
- Statuses: `pending`, `queued`, `processing`, `completed`, `partial`, `failed`.
- `icp_profiles` (criteria + weights per org) and `icp_scores` (score + breakdown).
- Protection of manually verified fields.

**Out of scope**
- Automatic enrichment on every import by default (make it an org setting, off by default).

## 4. Targets (deliverables)

### Backend
- [ ] `services/enrichment/`: `base.py` (`EnrichmentProvider` protocol), adapters,
      `service.py` (orchestration, field precedence, conflict detection).
- [ ] Migrations: `enrichment_jobs`, `enrichment_results` (field, value, source_type
      `verified | provider | ai_inferred`, provider, source_url, confidence, retrieved_at),
      `research_sources`, `icp_profiles`, `icp_scores`.
- [ ] Field precedence: `manual_verified` > `provider` > `ai_inferred`. Lower precedence
      never overwrites higher; conflicts go to a review list (ENR-10).
- [ ] `services/icp/scoring.py`: pure, deterministic weighted scorer. Criteria: industry,
      company size, geography, role/seniority, technology. Output: score 0 to 100 plus
      per-criterion breakdown and "missing data" flags.
- [ ] Rescore when relevant fields or the ICP profile change (debounced job).
- [ ] Activity entries `enrichment.completed` and `icp_score.calculated`.

### API
- [ ] `POST /api/v1/contacts/{id}/enrich`, `POST /companies/{id}/enrich`,
      `POST /contacts/bulk/enrich` (`202 {job_id}`), `GET /enrichment-jobs/{id}`,
      `POST /enrichment-jobs/{id}/retry` (failed or partial fields only, ENR-09).
- [ ] `GET/PUT /api/v1/icp-profiles`, `GET /contacts/{id}/icp-score` with breakdown.
- [ ] `GET /contacts` and `GET /companies` support `icp_score_min`, `icp_score_max`.

### Frontend
- [ ] Enrichment panel on contact and company detail: each field shows source, time and a
      label (Verified / Provider / AI-inferred).
- [ ] Research summary with source links; AI text visibly marked as inference.
- [ ] ICP profile editor (criteria, weights, live preview on sample records).
- [ ] ICP score with "why this score" breakdown.
- [ ] Conflict review list (accept or reject incoming value).

## 5. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| Provenance | Enriched fields with source + retrieved_at | 100% |
| Honest AI | AI-derived values labeled `ai_inferred` in API and UI | 100% |
| Trust | Manually verified fields overwritten by enrichment | 0 |
| Explainable | ICP scores with a stored breakdown | 100% |
| Deterministic | Same inputs + profile give the same score | 100% (unit test) |
| Partial handled | Jobs where some fields fail end as `partial`, not `failed` | 100% |

## 6. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| ENR-01, 02, 03 | Must | Enrich endpoints + jobs |
| ENR-04, 05 | Must | `enrichment_results.source_type` + provenance |
| ENR-06 | Should | ICP profile editor |
| ENR-07 | Must | `icp_scores` |
| ENR-08 | Must | Research panel with sources |
| ENR-09 | Should | Selective retry |
| ENR-10 | Must | Field precedence |

## 7. Tests required

- Unit: scorer (each criterion, weights summing, missing data); field precedence; provider
  mapping.
- Integration: enrich contact and company; partial result; retry only failed fields; profile
  change triggers rescore.
- Resilience: provider timeout, AI provider error, worker restart mid-job, duplicate job.
- Regression: existing `test_research.py`, `test_ai.py`, `test_langgraph_engine.py` green.

## 8. Pass Standard

Phase 3 passes when:
1. All Must rows are done and demoed.
2. Goals in section 5 meet target.
3. Existing AI research and email generation still work and use the same research data.
4. Global gates A to H are green.

## 9. Decision log

| Date | Decision | Reason |
|---|---|---|
