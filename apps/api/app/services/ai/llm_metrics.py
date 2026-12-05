"""Live LLM and AI-job metrics. The ai_jobs table stays the billing record;
these feed dashboards, SLOs and alerts.

Prometheus names (after OTLP translation): llm_tokens_total, llm_cost_usd_total,
llm_request_duration_seconds_*, llm_errors_total, ai_jobs_finished_total,
ai_job_e2e_duration_seconds_*, ai_jobs_stuck_recovered_total.
"""

from opentelemetry import metrics

# Safe at import time: binds to the real provider once setup_telemetry() runs.
_meter = metrics.get_meter("salespilot.llm")

LLM_TOKENS = _meter.create_counter(
    "llm.tokens", unit="{token}", description="LLM tokens by tenant, agent, step and direction")
LLM_COST = _meter.create_counter(
    "llm.cost.usd", unit="1", description="Estimated LLM cost in USD")
LLM_DURATION = _meter.create_histogram(
    "llm.request.duration", unit="s", description="Duration of one LLM call",
    explicit_bucket_boundaries_advisory=[0.25, 0.5, 1, 2, 4, 8, 15, 30, 60, 120])
LLM_ERRORS = _meter.create_counter(
    "llm.errors", unit="{error}", description="Failed LLM calls")

AI_JOBS_FINISHED = _meter.create_counter(
    "ai.jobs.finished", unit="{job}", description="AI jobs reaching a final state")
AI_JOB_E2E = _meter.create_histogram(
    "ai.job.e2e.duration", unit="s", description="From job creation to final state, queue wait included",
    explicit_bucket_boundaries_advisory=[5, 10, 20, 30, 45, 60, 90, 120, 180, 300, 600])
AI_JOBS_STUCK_RECOVERED = _meter.create_counter(
    "ai.jobs.stuck_recovered", unit="{job}", description="Jobs found stuck in running and marked failed")
