"""
Celery application for asynchronous work.

Queues:
- `ai` — LLM job execution (app/workers/ai_tasks.py). Isolated in its own
  queue so long-running provider calls never compete with future
  email-sending or scheduler workers.
- `research` — Company Research / Prospect Analysis orchestration
  (app/workers/research_tasks.py). These tasks poll `ai`-queue jobs until
  terminal and then finalize (parse structured output into CompanyResearch /
  ProspectAnalysis) — kept off the `ai` queue so a chain of waits here never
  blocks LLM job execution.
- `email` — Email Generation orchestration (app/workers/email_tasks.py).
  Same poll-then-finalize shape as `research`, splitting a generated
  variants array into individually-approvable AIOutput rows.
- `sending` — Email Sending dispatch (app/workers/email_sending_tasks.py).
  A Celery-beat periodic task finds due SCHEDULED emails and fans out a
  per-row send task; isolated in its own queue so a burst of outbound sends
  never competes with LLM/orchestration work on the other queues.
- `metrics` — Email Tracking analytics aggregation
  (app/workers/email_metrics_tasks.py). One hourly Celery-beat task per
  worker cycle; isolated so a slow aggregation pass never delays sends.
- `inbox` — Inbox reply-classification finalize (app/workers/inbox_tasks.py).
  Same poll-then-finalize shape as `research`/`email`, applying
  classification side effects once the `ai`-queue job completes.
- `meetings` — Meeting Scheduling & Calendar Booking internal reminders
  (app/workers/meeting_tasks.py). One periodic Celery-beat task per worker
  cycle, isolated so it never competes with the other queues.
- `campaigns` — Multi-Step Sequence Automation (app/workers/
  campaign_scheduler_tasks.py). `dispatch_due_campaign_steps` runs every 60
  seconds and claims due CampaignLead rows with `SELECT ... FOR UPDATE SKIP
  LOCKED` (see models/ARCHITECTURE.md §3), fanning out one
  `execute_campaign_step` per row — isolated in its own queue since a step
  that waits on AI generation can run considerably longer than this queue's
  usual tasks.
- `analytics` — Dashboard/Reports Metric aggregation (app/workers/
  analytics_tasks.py). `aggregate_daily_metrics` runs once daily (01:00 UTC)
  and writes the pipeline/AI-cost/campaign/meeting Metric rows the module 12
  dashboard reads; `check_scheduled_reports` runs hourly and delivers any
  due saved Report — isolated so a slow daily aggregation pass never delays
  the other queues' usual sub-minute tasks.
- `billing` — Webhook Ingestion & Background Jobs (app/workers/
  billing_tasks.py). `process_pending_events` runs every 90 seconds as the
  retry backstop for webhook rows a crash left mid-dispatch;
  `rollup_usage`/`dunning_check` run hourly/daily — isolated so a webhook
  processing retry never competes with AI/email queues, and so a burst of
  Stripe redeliveries can't delay unrelated background work.
- `verification` — Contact/lead email verification (app/workers/
  verification_tasks.py). Reacher SMTP checks and paid provider calls take
  seconds each and bulk jobs run for a long time, so they get their own queue.
- `enrichment` — Enrichment + ICP scoring (app/workers/enrichment_tasks.py):
  jobs wait on company research and call Jev / the LLM per record, and
  debounced rescores follow data edits.
- `crm` — CRM jobs (app/workers/crm_tasks.py): duplicate scans and adding a
  segment's contacts to a list. Set-based SQL, but over a whole org.

Run a worker locally with:
  celery -A app.workers.celery_app worker --loglevel=info -Q ai,research,email,sending,metrics,inbox,meetings,campaigns,analytics,billing,verification,enrichment,crm,celery
Run beat (for scheduled sends + hourly metrics) alongside it with:
  celery -A app.workers.celery_app beat --loglevel=info
"""

import asyncio

from celery import Celery
from celery.schedules import crontab

from app.core.asyncio_compat import ensure_selector_event_loop_policy
from app.core.config import get_settings

# Same Windows/psycopg-async note as app/main.py — each task's
# `asyncio.run(...)` (see app/workers/session_utils.py) creates a fresh loop
# per invocation, so the policy must be set once here at worker-process
# import time, before the first task ever runs.
ensure_selector_event_loop_policy()

from celery.signals import beat_init, worker_process_init  # noqa: E402

from app.core.telemetry import setup_logging, setup_telemetry  # noqa: E402


# The worker forks child processes. Exporters and their background threads do
# not survive fork(), so each child sets up its own. The parent never runs tasks.
@worker_process_init.connect(weak=False)
def _init_worker_telemetry(*_args, **_kwargs):
    setup_logging()
    setup_telemetry("worker")


@beat_init.connect(weak=False)
def _init_beat_telemetry(*_args, **_kwargs):
    setup_logging()
    setup_telemetry("beat")


# Same "must run once, before any task could hold an open transaction"
# requirement as app/main.py's lifespan — see `bootstrap_checkpoint_tables`'s
# docstring. In a real Celery worker process, this module is imported
# exactly once at true cold start (no event loop running yet), so
# `asyncio.run(...)` here is that process's bootstrap point. In the API
# process and in tests, though, this module is imported *lazily* — from
# inside `AIJobService.run_job`'s non-eager dispatch branch, itself already
# running inside an event loop (FastAPI's/pytest-asyncio's) — where
# `asyncio.run()` would raise; skip in that case, since that caller's own
# process already bootstrapped the tables itself (`app/main.py`'s lifespan,
# or the test suite's session-scoped schema fixture).
from app.agents.base import bootstrap_checkpoint_tables  # noqa: E402

try:
    asyncio.get_running_loop()
except RuntimeError:
    asyncio.run(bootstrap_checkpoint_tables())

celery_app = Celery(
    "salespilot",
    broker=get_settings().redis_url,
    backend=get_settings().redis_url,
)

celery_app.conf.update(
    task_default_queue="celery",
    task_routes={
        "ai.*": {"queue": "ai"},
        "research.*": {"queue": "research"},
        "email.*": {"queue": "email"},
        "sending.*": {"queue": "sending"},
        "metrics.*": {"queue": "metrics"},
        "inbox.*": {"queue": "inbox"},
        "meetings.*": {"queue": "meetings"},
        "campaigns.*": {"queue": "campaigns"},
        "analytics.*": {"queue": "analytics"},
        "billing.*": {"queue": "billing"},
        "verification.*": {"queue": "verification"},
        "enrichment.*": {"queue": "enrichment"},
        "icp.*": {"queue": "enrichment"},
        "crm.*": {"queue": "crm"},
    },
    task_time_limit=get_settings().ai_job_timeout_seconds * 2,
    task_soft_time_limit=get_settings().ai_job_timeout_seconds,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    # celery-exporter (queue length, task rates, failures) reads these events.
    worker_send_task_events=True,
    task_send_sent_event=True,
    # Keep our JSON log lines intact. Celery would otherwise prefix them with
    # "[time: LEVEL/ForkPoolWorker-1]" and Loki could not parse the trace_id.
    worker_hijack_root_logger=False,
    beat_schedule={
        "dispatch-due-scheduled-emails": {
            "task": "sending.dispatch_due_scheduled_emails",
            "schedule": 60.0,
        },
        "aggregate-email-metrics": {
            "task": "metrics.aggregate_email_metrics",
            "schedule": 3600.0,
        },
        # Inbound reply retrieval. 60s matches the outbound dispatcher's
        # cadence — a prospect's reply should surface about as fast as a
        # scheduled send goes out.
        "poll-inbound-mailboxes": {
            "task": "inbox.poll_inbound_mailboxes",
            "schedule": 60.0,
        },
        "send-meeting-reminders": {
            "task": "meetings.send_reminders",
            "schedule": 900.0,
        },
        "dispatch-due-campaign-steps": {
            "task": "campaigns.dispatch_due_steps",
            "schedule": 60.0,
        },
        "aggregate-daily-metrics": {
            "task": "analytics.aggregate_daily_metrics",
            "schedule": crontab(hour=1, minute=0),
        },
        "check-scheduled-reports": {
            "task": "analytics.check_scheduled_reports",
            "schedule": 3600.0,
        },
        "rollup-billing-usage": {
            "task": "billing.rollup_usage",
            "schedule": 3600.0,
        },
        "process-pending-billing-events": {
            "task": "billing.process_pending_events",
            "schedule": 90.0,
        },
        # CRM Phase 1: scheduled Google Sheet lead sources. Each source has
        # its own daily time; this only claims the ones that are due.
        "dispatch-due-lead-sources": {
            "task": "lead_sources.dispatch_due",
            "schedule": 60.0,
        },
        "resume-stale-imports": {
            "task": "imports.resume_stale",
            "schedule": 60.0,
        },
        "resume-stale-verifications": {
            "task": "verification.resume_stale",
            "schedule": 60.0,
        },
        "resume-stale-enrichment": {
            "task": "enrichment.resume_stale",
            "schedule": 60.0,
        },
        "resume-stale-crm-jobs": {
            "task": "crm.resume_stale",
            "schedule": 60.0,
        },
        "icp-score-new-records": {
            "task": "icp.score_new_records",
            "schedule": 60.0,
        },
        # Sending health (M5): mailbox health score, IMAP failure alert,
        # domain DNS checks. All on the `metrics` queue via "metrics.*".
        "evaluate-mailbox-health": {
            "task": "metrics.evaluate_mailbox_health",
            "schedule": 3600.0,
        },
        "check-inbound-polling": {
            "task": "metrics.check_inbound_polling",
            "schedule": 300.0,
        },
        "check-sending-domains": {
            "task": "metrics.check_sending_domains",
            "schedule": crontab(minute=15, hour="*/6"),
        },
        "billing-dunning-check": {
            "task": "billing.dunning_check",
            "schedule": crontab(hour=3, minute=0),
        },
    },
)

celery_app.autodiscover_tasks(["app.workers"])

# Import task modules explicitly so a worker started with this app instance
# always has them registered even if autodiscovery misses a packaging edge.
from app.workers import (  # noqa: E402
    ai_tasks,  # noqa: F401
    analytics_tasks,  # noqa: F401
    billing_tasks,  # noqa: F401
    campaign_scheduler_tasks,  # noqa: F401
    crm_tasks,  # noqa: F401
    email_metrics_tasks,  # noqa: F401
    email_sending_tasks,  # noqa: F401
    email_tasks,  # noqa: F401
    enrichment_tasks,  # noqa: F401
    import_tasks,  # noqa: F401
    inbox_tasks,  # noqa: F401
    lead_source_tasks,  # noqa: F401
    meeting_tasks,  # noqa: F401
    monitoring_tasks,  # noqa: F401
    research_tasks,  # noqa: F401
    verification_tasks,  # noqa: F401
)
