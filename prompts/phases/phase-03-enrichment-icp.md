# Phase 3: Enrichment, Multiple ICPs and Auto Scoring

> Inherits every rule in [`00-pass-standards.md`](00-pass-standards.md).
> Reuse the existing AI research agent, `AIJobService` and LangGraph engine. Do not build a
> second research stack.
> Architecture only. No code in this file; the build follows it step by step (section 13).

**PRD reference:** 5.4 (ENR-01 to ENR-10), 16 Phase 3
**Depends on:** Phase 1 PASS. Phase 2 (email verification) is done on `feature/email-verification`.
**Status:** Architecture written, build not started
**Branch:** `feature/enrichment-icp`

## 1. Objective

1. **Enrich** leads, contacts and companies with traceable data: every value carries where it
   came from, when, and whether it is verified, provider-supplied or AI-inferred.
2. **Multiple ICPs**: an organization defines as many Ideal Customer Profiles as it needs
   ("Mid-market SaaS CTOs", "EU agencies", ...), each with its own criteria and weights.
3. **Choose the ICP when enriching**: the enrich dialog asks which ICP(s) to score against;
   the organization's default ICP is preselected.
4. **Auto scoring**: every record gets a 0-100 score per selected ICP, with a "why" breakdown,
   recalculated automatically when the data or the ICP changes.
5. **Hybrid scoring**: hard facts (industry, size, country, seniority) are scored by
   deterministic rules; fuzzy questions ("does their product match our ideal customer?") are
   answered by a decision model: **Jev** (TypeSafe System One model) first, the organization's
   existing LLM as fallback.
6. **Cost visible before spending**: every enrich / score action shows an estimate first.

## 2. Existing code to reuse

| What | Where | How this phase uses it |
|---|---|---|
| Company research (website fetch + LLM) | `services/ai/company_research_service.py`, `agents/research_agent.py`, `workers/research_tasks.py`, table `company_research` | The first and only enrichment provider (Phase 0 decision 9). Already per company, cached 30 days (`research_staleness_days`), robots.txt honoured. Its output is mapped to fields with provenance `ai_inferred`. |
| Prospect analysis (per lead) | `prospect_analysis_service.py`, table `prospect_analyses` | Unchanged. Its `buying_intent` can feed an optional ICP criterion. |
| AI job runner, per-task models | `AIJobService`, `ai_agents` rows per `AIAgentTypeEnum` | Add agent type `icp_scoring` so the fallback LLM model is chosen per org like every other task. |
| LLM providers | `services/ai/llm_client.py` (OpenAI, Anthropic, Groq, Google, Ollama) | Fallback decision model goes through it. Jev does **not** (it does not generate text; see 6.4). |
| Prompts | `prompt_service.py` (versioned, Jinja) | New system template `icp_criterion_decision` for the LLM fallback. |
| Cost tracking | `cost_tracking_callback.py`, `pricing.py`, `ai_jobs.cost_usd` | LLM fallback cost is tracked as today. Jev calls are recorded in the new decision log (7) with their own price row. |
| Encrypted org credentials | Fernet via `security/crypto.py` | Jev API key stored encrypted on `icp_settings.jev_api_key_encrypted`, env fallback `JEV_API_KEY`. |
| Resumable bulk jobs | Phase 2 `email_verification_jobs` / runner, `import_jobs` | Copy the pattern: claimed with heartbeat, resumable, each step committed, counters updated in the same transaction. |
| Score columns | `Lead.icp_match_score` (0.0-1.0, unused today), `lead_scores` (append-only, unused today) | `icp_match_score` mirrors the lead's primary ICP score / 100. One `lead_scores` row is appended per lead scoring for history. |
| Manual score | `Lead.lead_score` (manual 0-100, used by filters, campaign enrollment, import/export) | **Not touched.** ICP score is a separate field; campaigns can filter on it later. |

## 3. Scope

**In scope**
- `services/enrichment/` with the research agent as provider, field provenance, precedence,
  conflict review, enrichment jobs (single + bulk, resumable).
- Derived contact/lead fields that ICP rules need but the schema lacks: **seniority** and
  **department** from job title (rules first, decision model for titles the rules cannot place).
- `services/icp/`: profiles, criteria, deterministic rule scorer, decision-model criteria,
  aggregation, triggers, rescoring jobs.
- Decision-model adapters: Jev, LLM fallback, fake (tests).
- Org settings: default ICP, auto-score on import (rules + cached AI answers), scoring model
  order, monthly AI-scoring budget.
- UI: ICP profiles settings, enrich-and-score dialog, ICP score column / filter / detail card,
  enrichment panel with provenance, conflict review.

**Out of scope**
- Paid enrichment providers (Apollo, Clearbit, ...). The provider interface allows them later.
- Automatic **enrichment** on every import (cost). Auto **scoring** on import is in scope.
- Using ICP score in campaign enrollment rules (Phase 5 lists/segments will read it).
- Training or fine-tuning any model.

## 4. System architecture

```
                         ┌──────────────── Web app ────────────────┐
                         │ Leads table · Lead detail · Settings→ICP│
                         └───────────────┬─────────────────────────┘
                                         │ REST
┌────────────────────────────────────────▼───────────────────────────────────────┐
│ API                                                                             │
│  /enrich (single, bulk, estimate)   /icp-profiles   /icp-scores   /conflicts   │
└──────┬──────────────────────────────────────┬──────────────────────────────────┘
       │ enqueue                               │ enqueue / debounce
┌──────▼──────────────── worker: queue "enrichment" ─────────────────────────────┐
│  EnrichmentRunner                         IcpScoringRunner                      │
│   1 research company (reuse if fresh) ─┐   1 build ScoringSubject              │
│   2 map → field values + provenance    │   2 rule criteria (pure, free)         │
│   3 precedence / conflicts             │   3 must-have gate                     │
│   4 derive seniority / department      │   4 AI criteria → DecisionModel chain  │
│   5 hand off to scoring ───────────────┼─▶ 5 aggregate → score, band, coverage  │
│                                        │   6 store icp_scores, mirror to lead   │
└────────────────────────────────────────┘          │
                                                     ▼
                         DecisionModel chain: Jev ─(unavailable/error)─▶ LLM (llm_client)
                         answers cached by (criterion version, input hash)
```

- Enrichment and scoring are **separate stages**. Enrichment collects facts once; scoring can
  run against any ICP at any time without enriching again.
- "Choose an ICP when enriching" = enrichment job carries `icp_profile_ids`; when a record's
  enrichment finishes, it is scored against those profiles.
- New Celery queue `enrichment` (add to the worker `-Q` lists, as with `verification`).

## 5. Enrichment

### 5.1 What is enriched

| Record | Fields | Source in this phase |
|---|---|---|
| Company | description, industry, sub_industry, employee range, country/city, technologies, products/services, target customers, business model, funding stage, growth signals | Website fetch + research LLM (`company_research`), all `ai_inferred` unless already present |
| Contact / Lead | seniority, department (derived from job title) | Title rules (`rule`), else decision model (`ai_inferred`) |
| Research (not fields) | summary, pain points, opportunities, buying signals, personalization angles | Existing research output; shown as **AI insight**, never as fact |

Lead rows hold their own company fields (`industry`, `company_size`, ...). Enrichment writes
to the **Company** and, where the lead has a `company_id`, fills empty lead fields from it.
Leads without a company: a company is matched/created by domain first (existing Phase 1
duplicate rules), so research stays per company and is shared by all its leads.

### 5.2 Provenance (ENR-04, ENR-05)

Every enriched value is stored as an **enrichment result**: field, value, `source_type`
(`manual_verified` | `provider` | `ai_inferred` | `rule`), provider name, source URL (page the
value came from, when known), confidence (0-1, when known), retrieved_at, job id.
The record column holds the **current** value; the results table holds where it came from and
every competing value.

### 5.3 Precedence and conflicts (ENR-10)

`manual_verified` > `provider` > `rule` > `ai_inferred`.

| Situation | Action |
|---|---|
| Field empty | Write the value, store provenance |
| Existing value has lower precedence | Overwrite, keep old value in results |
| Existing value has higher or equal precedence and differs | **Do not write**; open a conflict for review |
| Same value | Refresh retrieved_at only |

Any value a user types or edits in the UI becomes `manual_verified`. Conflicts appear in a
review list (accept incoming / keep current); accepting makes the value `manual_verified`.

### 5.4 Seniority and department

No seniority column exists today. Add `seniority` and `department` (where missing) to
contacts and leads, with values:
- Seniority: `owner`, `c_level`, `vp`, `head`, `director`, `manager`, `senior`, `entry`, `intern`, `unknown`.
- Department: `executive`, `engineering`, `product`, `sales`, `marketing`, `operations`,
  `finance`, `hr`, `it`, `legal`, `support`, `other`.

Order: (1) keyword rules on the title ("CEO", "Founder", "VP", "Head of", ...), deterministic and
free; (2) titles the rules cannot place go to the decision model as a classification with
these fixed options (ideal Jev task: fixed labels + probability). Results below 0.6 confidence
stay `unknown`. Rerun when the title changes.

### 5.5 Enrichment statuses and job flow

Statuses: `pending`, `queued`, `processing`, `completed`, `partial`, `failed` (PRD).
`partial` = some fields filled, some failed or unavailable (for example the website blocked
fetching but title derivation worked).

Per record: claim → research company (reuse if fresher than 30 days unless `force`) → map
fields → precedence → derive seniority/department → mark status → enqueue scoring for the
job's ICPs. Bulk jobs: same resumable pattern as Phase 2 (heartbeat, per-record commit,
counters, cancel, retry failed/partial only, ENR-09). Research is grouped by company so
50 leads at one company cost one research call.

## 6. ICP profiles and scoring

### 6.1 ICP profile (what the user defines)

| Part | Meaning |
|---|---|
| Name, description | "Mid-market SaaS CTOs" |
| Ideal customer text | Free text describing the ideal customer; used by AI criteria |
| Applies to | Leads and contacts (company criteria resolve through the linked company) |
| Criteria | List, each with type, rule, weight (0-10), must-have flag |
| Bands | Score thresholds, default A ≥ 80, B ≥ 60, C ≥ 40, D below |
| Status | Active / archived; one active profile is the org **default** |
| Version | Increments on every change to criteria, weights or ideal text |

**Criterion types**

| Type | Data used | Rule options | Scored by |
|---|---|---|---|
| Industry | company / lead industry | is any of / is none of | Rules |
| Company size | employee_count or size range | between min-max | Rules (partial credit just outside range) |
| Revenue | annual_revenue | between | Rules |
| Geography | country (state, city optional) | is any of / none of | Rules |
| Seniority | derived seniority | is any of | Rules |
| Department | derived department | is any of | Rules |
| Job title keywords | job_title | contains any / none | Rules |
| Technology | company technologies | uses any / all / none | Rules |
| Email quality | Phase 2 verification status | is valid / not invalid | Rules |
| Custom field | lead custom_fields key | equals / any of / range | Rules |
| **AI question** | ideal text + enriched profile + research summary | user-written question, e.g. "Does their product serve B2B companies?" Fixed answers: `strong`, `partial`, `none` | Decision model |

Limits: max 20 criteria and max 5 AI questions per profile (cost control).

### 6.2 Criterion result

Each criterion returns: `match` (1.0), `partial` (0.5), `no_match` (0.0) or `unknown`
(data missing or model unavailable), plus evidence (the value it looked at, or the AI answer
and its probability).

For AI questions the value is the **expected value** of the probabilities:
`P(strong) × 1 + P(partial) × 0.5`. If the top probability is below 0.6 the criterion is
flagged **low confidence** (shown in the UI, still counted).

### 6.3 Final score

- **Score** = Σ(weight × value) ÷ Σ(weight of criteria that are not unknown) × 100, rounded.
- **Coverage** = Σ(weight of known criteria) ÷ Σ(all weights). Shown next to the score
  ("72 · 80% data"). Below 50% coverage the score is marked **insufficient data** and gets
  no band.
- **Must-have**: if a must-have criterion is `no_match`, the score is capped at 30 and the
  record is marked **disqualified** for that ICP. AI questions are then **skipped** (no
  spend), the same idea as Phase 2 skipping paid checks after an internal fail.
- **Band** from the profile thresholds.
- **Deterministic**: same data + same profile version gives the same score. Rules are pure;
  AI answers are cached (6.5), so a rescore with unchanged input reuses them.
- **Primary ICP** for a record = the org default ICP if scored, else the highest score.
  `Lead.icp_match_score` = primary score ÷ 100 (existing column, kept compatible).

### 6.4 Decision models (Jev first, LLM fallback)

One interface, three adapters:

| Adapter | How it answers | Notes |
|---|---|---|
| **Jev** (TypeSafe System One) | Hosted API: typed answer from a fixed option set + calibrated probabilities | Early access / waitlist. Announced price: $0.042 per million input tokens, output free; 70-500 ms. Does not generate text, which is fine: the "why" comes from the breakdown. No OpenAI-compatible endpoint announced, so it gets its own adapter. Exact request shape to be confirmed from `docs.typesafe.ai` at build step 7. |
| **LLM fallback** | Existing `llm_client` with agent type `icp_scoring`; prompt asks for one of the fixed options plus a probability per option, strict JSON | Output validated against the option set; invalid output = `unknown`, never a guessed score. Model chosen in Settings → AI like other agents (a small, cheap model is enough). |
| **Fake** | Scripted answers | Tests only. |

Order is an org setting: `Jev → LLM` (default once a Jev key exists), `LLM only`, or
`Jev only`. Jev unavailable, out of credits, rate limited or erroring → that question falls
through to the LLM; auth / quota errors block Jev for the rest of the job (Phase 2 rule).
Both failing → criterion `unknown`, score status `partial`, retried by the next rescore.

The same chain answers seniority/department classification (5.4).

### 6.5 Answer cache

Key: profile id + criterion id + criterion version + hash of the exact input text sent.
Value: answer, probabilities, model, cost, time. A rescore whose input did not change reuses
the answer at no cost. Changing the question or ideal text changes the version, so stale
answers are never reused. Cache entries expire after 90 days.

### 6.6 When scoring runs (auto scoring)

| Trigger | What is scored | Notes |
|---|---|---|
| Enrichment finishes | The record, against the ICPs chosen in the enrich dialog | Main path |
| Lead / contact / company field used by a criterion changes | That record, against every active ICP it already has a score for | Debounced 30 s per record (Redis key) so a bulk edit scores once |
| ICP profile saved (new version) | All records already scored against it | Background job with progress; rules-only changes cost nothing, AI-question changes show an estimate first |
| Import finishes | New records, against the default ICP | Org setting "auto-score new leads", **on** by default for rules; AI questions run only if "include AI questions on import" is on (off by default) |
| Manual "Score" / "Rescore" | Selected records, selected ICPs | No enrichment needed |
| Verification verdict changes | Records with an Email-quality criterion | Rules only, free |

### 6.7 Cost control

- Estimate endpoint before any enrich or score action: companies to research (minus fresh
  cache), AI questions to ask (minus cached answers and must-have skips), expected cost per
  model.
- Monthly AI-scoring budget per org (optional). When reached, AI questions return `unknown`
  with reason `budget_reached`; rules still score.
- Research reused for 30 days, AI answers for 90 days, one research per company.

Reference estimate (10,000 leads, 3,000 companies, 3 AI questions per ICP, ~1,500 tokens per
question): research with a cheap LLM ~$12-60 once; scoring per ICP ~$2 with Jev, ~$10-50 with a
cheap LLM; rules-only rescoring $0. Figures from public price lists at time of writing; the
estimate endpoint uses `pricing.py`.

## 7. Data model

| Table | Purpose | Key columns |
|---|---|---|
| `enrichment_jobs` | Single and bulk enrich requests | org, target_type (lead/contact/company), targets, icp_profile_ids, force, status, total, processed, counts, cost, heartbeat, attempt_count, started/completed |
| `enrichment_results` | One row per field value with provenance | org, record_type, record_id, field, value (JSONB), source_type, provider, source_url, confidence, retrieved_at, job_id, is_current |
| `research_sources` | Pages used by research | org, company_id, url, title, fetched_at, http_status, used_for (fields) |
| `field_conflicts` | Review list | org, record_type, record_id, field, current_value + source, incoming_value + source, status open/accepted/rejected, resolved_by/at |
| `icp_profiles` | Profiles | org, name, description, ideal_text, applies_to, criteria (JSONB, each with id, type, rule, weight, must_have), bands, is_default, status, version, created_by |
| `icp_scores` | Current score per record per profile | org, record_type, record_id, icp_profile_id, profile_version, score, band, coverage, disqualified, status (scored/partial/insufficient_data/error), breakdown (JSONB per criterion: result, value, evidence, source), cost, scored_at. Unique (record_type, record_id, icp_profile_id) |
| `icp_decisions` | AI answer cache + call log | org, cache_key, profile_id, criterion_id, criterion_version, input_hash, model (jev / llm name), answer, probabilities, latency_ms, input_tokens, cost, error, created_at |
| `icp_settings` | Org settings | default_profile_id, auto_score_on_import, ai_on_import, model_order, monthly_budget_usd |

Column changes: `seniority`, `department` on leads and contacts (department exists on
contacts); no change to `lead_score`. History: one `lead_scores` row per lead scoring
(`icp_score`, `fit_score` = primary score, `factors` = breakdown, `model_version` = profile
version + decision model).

## 8. SalesPilot API (what the web app connects to)

| Method | Path | Permission | Purpose |
|---|---|---|---|
| POST | `/enrichment/estimate` | enrichment.run | Cost / work estimate for records + ICPs |
| POST | `/leads/{id}/enrich`, `/contacts/{id}/enrich`, `/companies/{id}/enrich` | enrichment.run | Single enrich (+ optional `icp_profile_ids`), 202 |
| POST | `/leads/bulk/enrich`, `/contacts/bulk/enrich` | enrichment.bulk | Bulk job, 202 `{job_id}` |
| GET | `/enrichment/jobs/{id}`, `/enrichment/jobs/{id}/results` | enrichment.run | Progress, per-record outcome |
| POST | `/enrichment/jobs/{id}/cancel`, `/enrichment/jobs/{id}/retry` | enrichment.bulk | Cancel; retry failed/partial only |
| GET | `/{record}/{id}/enrichment` | read on record | Fields with provenance + research summary + sources |
| GET/PUT | `/enrichment/conflicts`, `/enrichment/conflicts/{id}` | enrichment.run | Review list, accept/reject |
| GET/POST | `/icp-profiles` | icp.read / icp.manage | List, create |
| GET/PUT/DELETE | `/icp-profiles/{id}` | icp.read / icp.manage | Read, update (new version), archive |
| POST | `/icp-profiles/{id}/preview` | icp.manage | Score up to 20 sample records with an unsaved draft (no writes) |
| POST | `/icp-profiles/{id}/rescore` | icp.manage | Rescore all scored records, 202 |
| POST | `/leads/bulk/score`, `/contacts/bulk/score` | enrichment.run | Score selected records against chosen ICPs without enriching |
| GET | `/leads/{id}/icp-scores`, `/contacts/{id}/icp-scores` | read on record | All profile scores with breakdown |
| GET/PUT | `/icp/settings` | icp.manage | Default ICP, auto-score, model order, budget |
| GET | `/icp/usage` | icp.manage | AI scoring calls, cost by model and month |

List filters on `GET /leads` and `GET /contacts`: `icp_profile_id`, `icp_score_min`,
`icp_score_max`, `icp_band`, `seniority`, `department`. Sort by ICP score (primary or a chosen
profile).

Permissions (seeded like Phase 2): `enrichment.run|bulk`, `icp.read|manage`. Owner/admin:
all; manager: run, bulk, read; sales: run, read.

Jev credentials: `PUT /icp/settings` takes `jev_api_key` (encrypted on `icp_settings`; `""` clears it),
`POST /icp/settings/test-jev` checks it, with `JEV_API_KEY` / `JEV_BASE_URL` env fallback.

## 9. UI architecture

### 9.1 Where it appears

| Place | What |
|---|---|
| Leads table | Column **ICP** (primary score + band badge, tooltip with profile name and coverage); filters ICP profile / band / min score / seniority; bulk actions **Enrich & score**, **Score only**; row menu same |
| Lead detail | **ICP fit** card (score per profile, breakdown) and **Enrichment** card (fields with source labels, research summary, sources) |
| Contacts table / detail | Same as leads |
| Company detail | Enrichment card (company fields + research) |
| Settings → ICP & scoring (new) | Profile list and editor with preview; decision model order, Jev key + test connection, budget, usage |
| Settings → AI (existing) | `icp_scoring` agent model (the LLM fallback) |
| Enrichment → Conflicts (new page) | Review list |

### 9.2 Enrich & score dialog

1. **Records**: "42 leads selected · 18 companies · 6 have fresh research".
2. **ICPs**: multi-select of active profiles, default preselected; "Score only, don't
   enrich" toggle.
3. **Options**: force fresh research; include AI questions (on).
4. **Estimate**: research calls, AI questions (cached / skipped by must-have), expected
   cost per model, monthly budget left.
5. **Start** → progress view (same layout as bulk verification): counts per status, cost so
   far, cancel; when done, link "Show these leads sorted by ICP score".

### 9.3 ICP fit card

```
Mid-market SaaS CTOs (default)            82  A   · 90% data
 ✔ Industry        SaaS                      rule      w8
 ✔ Company size    120 employees (50-500)    rule      w6
 ✖ Geography       Brazil (wanted US, UK)    rule      w4
 ✔ Seniority       c_level  ← "CTO"          rule      w8  must-have
 ◐ AI: B2B product?  partial · 71%           Jev       w5
 ? Technology      unknown (no data)                   w3
 Scored 2 min ago · profile v4 · [Rescore]
EU agencies                                  41  C   · 70% data   ▸
```

Rows show source tags (rule / Jev / LLM / AI-inferred), low-confidence and disqualified states.

### 9.4 ICP profile editor (Settings → ICP profiles)

- Header: name, description, default toggle, bands.
- **Ideal customer** text area.
- **Criteria builder**: add criterion → type → rule inputs (multi-selects, ranges, keyword
  chips) → weight slider 0-10 → must-have switch. Reorder, remove. AI question rows show
  "asked via Jev → LLM" and cost per 1,000 records.
- **Live preview** panel: pick or sample 20 leads, see their scores with the unsaved draft,
  before/after deltas against the saved version.
- Save → "This will rescore 3,214 records (rules free, AI ≈ $0.70). Rescore now / later".

### 9.5 Frontend structure

`features/enrichment/` (types, service, hooks, components: enrich-dialog, enrichment-card,
provenance-label, conflicts-table) and `features/icp/` (types, service, hooks, components:
icp-badge, icp-fit-card, icp-profile-editor, criteria-builder, icp-preview, icp-settings).
Pages: `app/(app)/settings/icp/`, `app/(app)/enrichment/conflicts/`. Same patterns as
`features/verification/` (React Query keys, polling hooks, invalidation of lead/contact lists).

## 10. Targets (deliverables)

### Backend
- [ ] Migrations for section 7 tables and columns; permission seeding.
- [ ] `services/enrichment/`: provider protocol, research provider mapper, precedence,
      conflicts, title classifier, runner, service.
- [ ] `services/icp/`: profile validation + versioning, subject builder, rule evaluators per
      criterion type, aggregation, decision-model chain + cache, scoring runner, triggers
      (debounce), estimate, usage.
- [ ] `services/icp/decision/`: `jev.py`, `llm.py`, `fake.py`.
- [ ] Mirror to `Lead.icp_match_score` and `lead_scores`.
### API
- [ ] Section 8 routes and list filters.
### Workers
- [ ] Queue `enrichment`: `enrichment.process_job`, `icp.score_records`, `icp.rescore_profile`,
      `icp.debounced_rescore`, beat task resuming stale jobs. Add queue to every worker `-Q` list.
### Frontend
- [ ] Section 9 screens.
### Config
- [ ] `JEV_API_KEY`, `JEV_BASE_URL` in `.env.example` files (empty values only).

## 11. Goals (measurable)

| Goal | Measure | Target |
|---|---|---|
| Provenance | Enriched fields with source_type + retrieved_at | 100% |
| Honest AI | AI-derived values labeled AI-inferred in API and UI | 100% |
| Trust | `manual_verified` values overwritten by enrichment | 0 |
| Explainable | Scores with a stored per-criterion breakdown | 100% |
| Deterministic | Same input + profile version → same score (with cache) | 100% |
| No wasted spend | AI questions asked after a must-have fail, or with a cached answer for the same input | 0 |
| Fallback works | Scores lost when Jev is down (LLM configured) | 0 |
| Partial handled | Jobs with some failed fields ending `partial`, not `failed` | 100% |
| Speed | Rules-only rescore of 10,000 leads | under 60 s |
| Cost visible | Enrich/score actions started without an estimate shown | 0 |

## 12. Requirement coverage

| PRD ID | Priority | Delivered by |
|---|---|---|
| ENR-01, 02, 03 | Must | Enrich endpoints, enrichment jobs, progress |
| ENR-04, 05 | Must | `enrichment_results` provenance, AI-inferred labels |
| ENR-06 | Should | Multiple ICP profiles, criteria + weights editor |
| ENR-07 | Must | `icp_scores`, hybrid scorer, auto rescoring |
| ENR-08 | Must | Enrichment card with research summary and sources |
| ENR-09 | Should | Retry failed/partial only |
| ENR-10 | Must | Precedence + conflict review |

## 13. Build steps (in order)

1. **Contracts**: update `docs/crm/provider-interfaces.md` with the enrichment provider and
   decision-model interfaces, criterion types and the score formula. No code yet.
2. **Data model**: section 7 migrations, seniority/department columns, permissions.
3. **Rule scorer** (pure): criterion evaluators, aggregation, must-have, coverage, bands, with
   unit tests. No AI yet.
4. **ICP profiles API + editor UI + preview** (rules only) = first demo: create two ICPs and
   see scores on existing leads.
5. **Scoring runner + triggers**: field-change debounce, profile rescore job, import hook,
   ICP column, filters, fit card.
6. **Decision-model interface + LLM adapter + fake + cache**; AI-question criteria and
   seniority/department classification through the LLM.
7. **Jev adapter**: get early access, confirm the API from `docs.typesafe.ai`, build the adapter
   against recorded sample responses, settings (key, test connection, model order), fallback
   tests.
8. **Enrichment**: research mapper, provenance, precedence, conflicts, enrichment card.
9. **Enrich & score dialog**: estimate, bulk job, progress, cancel, retry.
10. **Usage + budget** view.
11. Resilience tests, regression of research/email generation, pass review.

## 14. Tests required

- Unit: every criterion type (match/partial/no_match/unknown); weights and coverage; must-have
  cap and AI skip; bands; expected value from probabilities; low-confidence flag; title rules;
  precedence table; cache key changes with question/ideal text/version.
- Integration: two ICPs on one lead give two scores; enrich with chosen ICPs scores only those;
  field change triggers one debounced rescore; profile edit rescoring; import auto-score
  (rules only by default); Jev → LLM fallback; LLM invalid output → `unknown`; budget reached;
  `Lead.icp_match_score` mirror; tenant isolation; permissions per role.
- Resilience: Jev timeout / 429 / auth error (blocks for job), LLM error, website blocked
  (`partial`), worker crash mid-job resumes without asking an AI question twice, duplicate
  task delivery.
- Regression: `test_research.py`, `test_ai.py`, `test_langgraph_engine.py`, campaign
  enrollment on `lead_score`, Phase 2 verification tests.

## 15. Pass Standard

Phase 3 passes when:
1. All Must rows are done and demoed with rules + fake decision model, and with Jev and the
   LLM where credentials exist.
2. Goals in section 11 meet target.
3. A user can create several ICPs, pick ICPs in the enrich dialog, and see per-ICP scores
   with a breakdown that names the source of every criterion.
4. Scores update on their own after enrichment, data edits and ICP edits.
5. Existing research and email generation still work and read the same research data;
   `lead_score` behaviour is unchanged.
6. Global gates A to H are green.

## 16. Decision log

| Date | Decision | Reason |
|---|---|---|
| 2026-12-17 | Enrichment and scoring are separate stages; the enrich job carries the chosen ICP ids and hands off to scoring. | Data collected once, scored against any ICP any time without paying again |
| 2026-12-17 | Multiple ICP profiles per org, one default; one current score per record per profile. | Owner wants several ICPs and to pick per enrichment |
| 2026-12-17 | Hybrid scoring: rules for hard facts, decision model only for user-written AI questions; final score is a weighted total with coverage. | Cheap, deterministic where possible, explainable |
| 2026-12-17 | Decision model chain **Jev → LLM fallback**, org-configurable; answers cached by input hash. | Jev fits typed scoring and is very cheap, but is early access; fallback keeps scoring working |
| 2026-12-17 | `lead_score` (manual) untouched; ICP score mirrored to `icp_match_score` and `lead_scores`. | No regression for campaigns and import/export; uses the unused columns as intended |
| 2026-12-17 | Seniority/department derived from title (rules, then decision model). | ICP rules need them; schema had none |
| open | Jev access (waitlist), API contract and terms of use for customer data. | Needed before build step 7 |
| open | Must-have cap value (30) and coverage threshold (50%) to confirm with real data. | Tune during preview testing |
