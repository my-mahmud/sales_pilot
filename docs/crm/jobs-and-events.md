# Background Jobs and Domain Events

## Job tables

The existing `ai_jobs` table is AI-specific (provider, model, tokens). CRM jobs get their own
tables with a **shared column set** (SQLAlchemy mixin `JobMixin`):

| Column | Type | Purpose |
|---|---|---|
| `id` | UUID | Job id returned by `202` responses |
| `organization_id` | UUID | Tenant |
| `job_type` | str | e.g. `csv_import`, `bulk_verify`, `bulk_enrich` |
| `status` | enum | `queued, processing, completed, partial, failed, cancelled` |
| `total`, `processed`, `succeeded`, `failed_count` | int | Progress |
| `attempt_count` | int | Retries so far |
| `last_checkpoint` | JSONB | Resume point after worker restart |
| `idempotency_key` | str, unique per org | Duplicate request returns the same job |
| `celery_task_id` | str | Ops lookup |
| `error_code`, `error_message` | str | Safe message only, no PII or secrets |
| `created_by` | UUID | Actor |
| `queued_at`, `started_at`, `completed_at` | timestamptz | Timing |

Tables using it: `import_jobs` (Phase 1), `verification_jobs` (Phase 2), `enrichment_jobs`
(Phase 3), `crm_jobs` (Phases 4 and 5: small CRM jobs keyed by `job_type`, e.g.
`duplicate_scan`, `list_add_segment`; params/result JSON, `idempotency_key` unique per org).

## Celery tasks

| Task | Queue | Phase | Idempotency |
|---|---|---|---|
| `crm.import.process(job_id)` | `crm` | 1 | Resumes from `last_checkpoint`; per-row upsert |
| `crm.backfill.leads_to_contacts(run_id, org_id)` | `crm` | 1 | `ON CONFLICT DO NOTHING`, skips linked leads |
| `crm.verify.bulk(job_id)` | `crm_providers` | 2 | Skips contacts with fresh result |
| `crm.verify.single(contact_id, force)` | `crm_providers` | 2 | Freshness check |
| `crm.enrich.run(job_id)` | `crm_providers` | 3 | Only `fields_failed` on retry |
| `crm.icp.rescore(contact_ids)` | `crm` | 3 | Deterministic; safe to repeat |
| `crm.retention.purge()` (beat, daily) | `crm` | 2 | Nulls raw payloads older than 12 months |
| `crm.outbox.dispatch()` (beat, every 5 s) | `crm` | 1 | Marks events dispatched |
| `crm.process_job(job_id)` | `crm` | 4, 5 | Atomic claim of the `crm_jobs` row; handlers idempotent (`ON CONFLICT DO NOTHING`); up to 3 attempts |
| `crm.resume_stale()` (beat, every 60 s) | `crm` | 4 | Re-queues jobs whose heartbeat is older than the stale window |

A separate `crm_providers` queue keeps slow provider calls from starving imports.

## Transactional outbox: adopt

Decision: **adopt** `outbox_events` in Phase 1. Activities (Phase 4), ICP rescoring and
Phase 6 campaign feedback all react to the same events; writing the event in the same DB
transaction as the change means nothing is lost if Celery is down.

`outbox_events`: `id, organization_id, event_type, aggregate_type, aggregate_id, payload JSONB,
occurred_at, dispatched_at, attempts`. Index on `(dispatched_at) WHERE dispatched_at IS NULL`.

## Event names

| Event | Emitted by | Consumers |
|---|---|---|
| `contact.created` / `contact.updated` | ContactService | Activity, ICP rescore, segments cache |
| `contact.duplicate_detected` | DeduplicationService | Review queue counts |
| `contact.merged` | MergeService | Activity, lists |
| `company.created` / `company.updated` | CompanyService | Activity, ICP rescore |
| `import.completed` | Import task | Notifications |
| `email_verification.requested` / `.completed` | VerificationService | Activity, segments cache |
| `enrichment.requested` / `.completed` | EnrichmentService | Activity, ICP rescore |
| `icp_score.calculated` | ICP scorer | Activity |
| `list.membership_changed` | ContactListService | Activity (`list_member_added` / `list_member_removed`, written directly; no outbox hop) |
| `segment.evaluated` | segments/evaluator.py | Metrics `segment.evaluated{kind}`, `segment.evaluation.duration{kind}` (ms) |
| `activity.created` | ActivityService | Notifications (later) |

## Telemetry (uses `app/core/telemetry.py`)

- Counter `crm_jobs_total{job_type,status}` (CRM jobs: `crm.jobs.finished{job_type,status,attempts}`, histogram `crm.job.duration`)
- Histogram `crm_job_duration_seconds{job_type}`
- Histogram `crm_provider_latency_seconds{provider,operation}`
- Counter `crm_provider_calls_total{provider,outcome}`
- Gauge `crm_outbox_pending`
