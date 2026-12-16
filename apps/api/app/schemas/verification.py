"""Email verification API shapes (phase-02 section 8)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.crm.verification import (
    EmailVerificationJob,
    EmailVerificationResult,
    EmailVerificationRun,
)
from app.services.verification.registry import PROVIDER_INFO

ProviderName = Literal["internal", "reacher", "zerobounce", "neverbounce", "hunter"]
ExternalProviderName = Literal["reacher", "zerobounce", "neverbounce", "hunter"]
StopRuleName = Literal["stop_on_definitive", "stop_on_fail", "run_all"]
PipelineModeName = Literal["default", "single", "custom"]


# ─── Requests ──────────────────────────────────────────────────────────────────


class PipelineRequest(BaseModel):
    """How to check. default = org pipeline; single = exactly one provider;
    custom = 1-4 providers in this order. Basic checks always run first."""

    mode: PipelineModeName = "default"
    steps: list[ExternalProviderName] = Field(default_factory=list, max_length=4)
    stop_rule: StopRuleName | None = None
    force: bool = Field(default=False, description="Ignore fresh cached results (needs verification.manage)")


class BulkVerifyRequest(PipelineRequest):
    ids: list[str] = Field(min_length=1, max_length=10_000)


class EstimateRequest(PipelineRequest):
    target_type: Literal["lead", "contact"]
    ids: list[str] = Field(min_length=1, max_length=10_000)


class SettingsUpdateRequest(BaseModel):
    default_steps: list[ExternalProviderName] | None = Field(default=None, max_length=4)
    default_stop_rule: StopRuleName | None = None
    freshness_days: int | None = Field(default=None, ge=1, le=365)
    allow_custom_pipeline: bool | None = None


class ProviderUpdateRequest(BaseModel):
    """Only fields sent are changed. api_key: a value replaces it, "" removes
    it, omitted keeps it. For Reacher, api_key is the shared secret."""

    enabled: bool | None = None
    api_key: str | None = Field(default=None, max_length=500)
    base_url: str | None = Field(default=None, max_length=512)
    monthly_quota: int | None = Field(default=None, ge=0)
    cost_per_check: float | None = Field(default=None, ge=0)
    clear_monthly_quota: bool = False


# ─── Responses ─────────────────────────────────────────────────────────────────


class ResolvedPipeline(BaseModel):
    mode: str
    steps: list[str]
    stop_rule: str
    force: bool
    dropped: list[str] = []


class ProviderStatusResponse(BaseModel):
    name: str
    label: str
    kind: str
    description: str
    needs_api_key: bool
    needs_base_url: bool
    configured: bool
    enabled: bool
    available: bool
    credential_source: str | None
    has_org_api_key: bool
    base_url: str | None
    monthly_quota: int | None
    cost_per_check: float | None
    used_this_month: int
    quota_remaining: int | None
    last_test_at: datetime | None
    last_test_ok: bool | None
    last_test_message: str | None
    last_credits: int | None


class ProviderTestResponse(BaseModel):
    ok: bool
    message: str
    credits: int | None


class SettingsResponse(BaseModel):
    default_steps: list[str]
    default_stop_rule: str
    freshness_days: int
    allow_custom_pipeline: bool


class EstimateProviderLine(BaseModel):
    provider: str
    label: str
    kind: str
    to_check: int
    cached: int
    worst_case_credits: int
    credits_left: int | None
    quota_remaining: int | None
    warning: str | None


class EstimateResponse(BaseModel):
    emails: int
    no_email: int
    pipeline: ResolvedPipeline
    providers: list[EstimateProviderLine]


class StepResponse(BaseModel):
    step_index: int
    provider: str
    label: str
    outcome: str
    status: str | None
    provider_status: str | None
    sub_status: str | None
    flags: dict[str, Any] | None
    latency_ms: int | None
    credits_used: int
    cached: bool
    skip_reason: str | None
    error_message: str | None
    checked_at: datetime | None


class RunResponse(BaseModel):
    id: str
    email: str
    contact_id: str | None
    lead_id: str | None
    job_id: str | None
    source: str
    status: str
    pipeline: ResolvedPipeline
    final_status: str | None
    decided_by: str | None
    conflict: bool
    credits_total: int
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    steps: list[StepResponse]


class EmailVerificationSummary(BaseModel):
    """Current verdict + recent runs, for a lead or contact page."""

    email: str | None
    status: str | None
    verified_at: datetime | None
    verified_by: str | None
    latest_run: RunResponse | None
    history: list[RunResponse]


class JobResponse(BaseModel):
    id: str
    target_type: str
    status: str
    total: int
    processed: int
    skipped_no_email: int
    counts: dict[str, int]
    credits: dict[str, int]
    pipeline: ResolvedPipeline
    stop_reason: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class UsageLine(BaseModel):
    month: str
    provider: str
    label: str
    checks: int
    cached: int
    credits: int
    estimated_cost: float | None
    by_status: dict[str, int]


# ─── Serializers ───────────────────────────────────────────────────────────────


def _label(provider: str) -> str:
    info = PROVIDER_INFO.get(provider)
    return info.label if info else provider


def serialize_pipeline(pipeline: dict) -> ResolvedPipeline:
    return ResolvedPipeline(
        mode=pipeline.get("mode", "default"), steps=list(pipeline.get("steps", [])),
        stop_rule=pipeline.get("stop_rule", "stop_on_definitive"), force=bool(pipeline.get("force")),
        dropped=list(pipeline.get("dropped", [])),
    )


def serialize_step(result: EmailVerificationResult) -> StepResponse:
    return StepResponse(
        step_index=result.step_index, provider=result.provider, label=_label(result.provider),
        outcome=result.outcome, status=result.status, provider_status=result.provider_status,
        sub_status=result.sub_status, flags=result.flags, latency_ms=result.latency_ms,
        credits_used=result.credits_used or 0, cached=result.cached_from_result_id is not None,
        skip_reason=result.skip_reason, error_message=result.error_message, checked_at=result.checked_at,
    )


def serialize_run(run: EmailVerificationRun, results: list[EmailVerificationResult] | None = None) -> RunResponse:
    steps = results if results is not None else list(run.results)
    return RunResponse(
        id=str(run.id), email=run.email,
        contact_id=str(run.contact_id) if run.contact_id else None,
        lead_id=str(run.lead_id) if run.lead_id else None,
        job_id=str(run.job_id) if run.job_id else None,
        source=run.source, status=run.status, pipeline=serialize_pipeline(run.pipeline),
        final_status=run.final_status, decided_by=run.decided_by, conflict=run.conflict,
        credits_total=run.credits_total or 0, error_message=run.error_message,
        created_at=run.created_at, started_at=run.started_at, finished_at=run.finished_at,
        steps=[serialize_step(r) for r in sorted(steps, key=lambda r: r.step_index)],
    )


def serialize_job(job: EmailVerificationJob) -> JobResponse:
    return JobResponse(
        id=str(job.id), target_type=job.target_type, status=job.status, total=job.total,
        processed=job.processed, skipped_no_email=job.skipped_no_email,
        counts={k: int(v) for k, v in (job.counts or {}).items()},
        credits={k: int(v) for k, v in (job.credits or {}).items()},
        pipeline=serialize_pipeline(job.pipeline), stop_reason=job.stop_reason, error_message=job.error_message,
        created_at=job.created_at, started_at=job.started_at, completed_at=job.completed_at,
    )
