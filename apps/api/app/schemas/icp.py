"""Schemas for enrichment + ICP scoring (phase-03 section 8)."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.models.crm.icp import EnrichmentJob, EnrichmentJobItem, FieldConflict, IcpProfile, IcpScore, IcpSettings

RecordType = Literal["lead", "contact"]
JobMode = Literal["enrich", "score"]


# ─── Requests ────────────────────────────────────────────────────────────────


class CriterionIn(BaseModel):
    id: str | None = Field(default=None, max_length=40)
    type: str
    label: str | None = Field(default=None, max_length=120)
    weight: float = 5
    must_have: bool = False
    rule: dict[str, Any] = Field(default_factory=dict)


class ProfileCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    ideal_text: str | None = Field(default=None, max_length=4000)
    criteria: list[CriterionIn] = Field(default_factory=list)
    bands: dict[str, float] | None = None
    is_default: bool = False


class ProfileUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    ideal_text: str | None = Field(default=None, max_length=4000)
    criteria: list[CriterionIn] | None = None
    bands: dict[str, float] | None = None
    is_default: bool | None = None


class PreviewRequest(BaseModel):
    name: str | None = None
    ideal_text: str | None = Field(default=None, max_length=4000)
    criteria: list[CriterionIn] = Field(default_factory=list)
    bands: dict[str, float] | None = None
    record_type: RecordType = "lead"
    record_ids: list[str] | None = Field(default=None, max_length=20)


class IcpSettingsUpdateRequest(BaseModel):
    auto_score_new: bool | None = None
    ai_on_new: bool | None = None
    model_order: Literal["jev_then_llm", "llm_only", "jev_only"] | None = None
    monthly_budget_usd: float | None = Field(default=None, ge=0)
    clear_monthly_budget: bool = False
    jev_api_key: str | None = Field(default=None, max_length=500, description='"" clears the saved key')
    jev_base_url: str | None = Field(default=None, max_length=255)
    jev_model: str | None = Field(default=None, max_length=60)


class EnrichOptions(BaseModel):
    profile_ids: list[str] = Field(default_factory=list, max_length=10)
    mode: JobMode = "enrich"
    force_research: bool = False
    include_ai: bool = True


class BulkEnrichRequest(EnrichOptions):
    ids: list[str] = Field(min_length=1, max_length=10_000)


class EnrichmentEstimateRequest(EnrichOptions):
    target_type: RecordType = "lead"
    ids: list[str] = Field(min_length=1, max_length=10_000)


class ConflictResolveRequest(BaseModel):
    action: Literal["accept", "reject"]


# ─── Responses ───────────────────────────────────────────────────────────────


class ProfileResponse(BaseModel):
    id: str
    name: str
    description: str | None
    ideal_text: str | None
    criteria: list[dict]
    bands: dict
    is_default: bool
    status: str
    version: int
    scored_records: int = 0
    average_score: float | None = None
    created_at: datetime
    updated_at: datetime


class ProfileSaveResponse(BaseModel):
    profile: ProfileResponse
    version_changed: bool
    records_to_rescore: int


class IcpSettingsResponse(BaseModel):
    auto_score_new: bool
    ai_on_new: bool
    model_order: str
    monthly_budget_usd: float | None
    spent_this_month_usd: float
    jev_configured: bool
    jev_key_source: str | None
    jev_base_url: str | None
    jev_model: str
    jev_last_test_at: datetime | None
    jev_last_test_ok: bool | None
    jev_last_test_error: str | None
    llm_model: str


class ScoreResponse(BaseModel):
    profile_id: str
    profile_name: str
    is_default: bool
    profile_version: int
    current_version: int
    stale: bool
    score: float | None
    band: str | None
    coverage: float
    disqualified: bool
    status: str
    breakdown: list[dict]
    models_used: list[str] | None
    cost_usd: float
    scored_at: datetime


class JobResponse(BaseModel):
    id: str
    mode: str
    source: str
    target_type: str
    profile_ids: list[str]
    options: dict
    status: str
    total: int
    processed: int
    counts: dict
    cost_usd: float
    retry_of_job_id: str | None
    error_message: str | None
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class JobItemResponse(BaseModel):
    record_id: str
    position: int
    status: str
    detail: dict | None
    error_message: str | None


class UsageLine(BaseModel):
    month: str
    model: str
    answers: int
    errors: int
    input_tokens: int
    cost_usd: float


class FieldProvenance(BaseModel):
    field: str
    value: Any
    source_type: str
    provider: str | None
    source_url: str | None
    confidence: float | None
    retrieved_at: datetime


class ResearchSourceResponse(BaseModel):
    url: str
    kind: str
    fetched_at: datetime
    used_for: list[str] | None


class EnrichmentViewResponse(BaseModel):
    record_type: str
    record_id: str
    enrichment_status: str | None
    enriched_at: datetime | None
    company_id: str | None
    company_name: str | None
    fields: list[FieldProvenance]
    company_fields: list[FieldProvenance]
    research: dict | None
    sources: list[ResearchSourceResponse]
    open_conflicts: int


class ConflictResponse(BaseModel):
    id: str
    record_type: str
    record_id: str
    record_label: str | None
    field: str
    current_value: Any
    current_source: str
    incoming_value: Any
    incoming_source: str
    incoming_provider: str | None
    status: str
    created_at: datetime
    resolved_at: datetime | None


# ─── Serializers ─────────────────────────────────────────────────────────────


def serialize_profile(profile: IcpProfile, stats: dict | None = None) -> ProfileResponse:
    stats = stats or {}
    return ProfileResponse(
        id=str(profile.id), name=profile.name, description=profile.description, ideal_text=profile.ideal_text,
        criteria=list(profile.criteria or []), bands=dict(profile.bands or {}), is_default=profile.is_default,
        status=profile.status, version=profile.version, scored_records=stats.get("scored", 0),
        average_score=stats.get("average"), created_at=profile.created_at, updated_at=profile.updated_at,
    )


def serialize_score(score: IcpScore, profile: IcpProfile) -> ScoreResponse:
    return ScoreResponse(
        profile_id=str(profile.id), profile_name=profile.name, is_default=profile.is_default,
        profile_version=score.profile_version, current_version=profile.version,
        stale=score.profile_version != profile.version, score=score.score, band=score.band,
        coverage=score.coverage, disqualified=score.disqualified, status=score.status,
        breakdown=list(score.breakdown or []), models_used=score.models_used, cost_usd=score.cost_usd,
        scored_at=score.scored_at,
    )


def serialize_job(job: EnrichmentJob) -> JobResponse:
    return JobResponse(
        id=str(job.id), mode=job.mode, source=job.source, target_type=job.target_type,
        profile_ids=list(job.profile_ids or []), options=dict(job.options or {}), status=job.status, total=job.total,
        processed=job.processed, counts=dict(job.counts or {}), cost_usd=round(job.cost_usd or 0.0, 6),
        retry_of_job_id=str(job.retry_of_job_id) if job.retry_of_job_id else None, error_message=job.error_message,
        created_at=job.created_at, started_at=job.started_at, completed_at=job.completed_at,
    )


def serialize_item(item: EnrichmentJobItem) -> JobItemResponse:
    return JobItemResponse(
        record_id=str(item.record_id), position=item.position, status=item.status, detail=item.detail,
        error_message=item.error_message,
    )


def serialize_settings(row: IcpSettings, *, configured: bool, key_source: str | None, spent: float,
                       llm_model: str) -> IcpSettingsResponse:
    return IcpSettingsResponse(
        auto_score_new=row.auto_score_new, ai_on_new=row.ai_on_new, model_order=row.model_order,
        monthly_budget_usd=row.monthly_budget_usd, spent_this_month_usd=round(spent, 6), jev_configured=configured,
        jev_key_source=key_source, jev_base_url=row.jev_base_url, jev_model=row.jev_model,
        jev_last_test_at=row.jev_last_test_at, jev_last_test_ok=row.jev_last_test_ok,
        jev_last_test_error=row.jev_last_test_error, llm_model=llm_model,
    )


def serialize_conflict(conflict: FieldConflict, label: str | None = None) -> ConflictResponse:
    return ConflictResponse(
        id=str(conflict.id), record_type=conflict.record_type, record_id=str(conflict.record_id), record_label=label,
        field=conflict.field, current_value=(conflict.current_value or {}).get("v"),
        current_source=conflict.current_source, incoming_value=(conflict.incoming_value or {}).get("v"),
        incoming_source=conflict.incoming_source, incoming_provider=conflict.incoming_provider,
        status=conflict.status, created_at=conflict.created_at, resolved_at=conflict.resolved_at,
    )
