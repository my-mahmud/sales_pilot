"""Read side of enrichment (fields with provenance, research, sources) and the
conflict review list."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.errors import ConflictError, NotFoundError
from app.models.ai.models import CompanyResearch
from app.models.crm.icp import EnrichmentResult, FieldConflict, ResearchSource
from app.models.crm.models import Company, Contact, Lead
from app.services.enrichment.provenance import record_manual_edit

_MODELS = {"lead": Lead, "contact": Contact, "company": Company}
_RESEARCH_KEYS = (
    "summary", "products_services", "target_customers", "business_model", "pain_points", "sales_opportunities",
    "competitors", "growth_signals", "funding_stage", "estimated_revenue", "recent_news",
)


async def current_fields(db: AsyncSession, record_type: str, record_id: uuid.UUID) -> list[EnrichmentResult]:
    rows = await db.scalars(
        select(EnrichmentResult)
        .where(EnrichmentResult.record_type == record_type, EnrichmentResult.record_id == record_id,
               EnrichmentResult.is_current.is_(True))
        .order_by(EnrichmentResult.field)
    )
    return list(rows)


async def enrichment_view(db: AsyncSession, organization_id: uuid.UUID, record_type: str, record_id: uuid.UUID) -> dict:
    model = _MODELS[record_type]
    record = await db.scalar(select(model).where(
        model.id == record_id, model.organization_id == organization_id, model.deleted_at.is_(None),
    ))
    if record is None:
        raise NotFoundError(f"{record_type.capitalize()} not found.")
    company_id = record.id if record_type == "company" else record.company_id
    company = await db.get(Company, company_id) if company_id else None
    research_row = await db.scalar(select(CompanyResearch).where(CompanyResearch.company_id == company_id)) if company_id else None
    research = None
    if research_row is not None:
        research = {k: getattr(research_row, k, None) for k in _RESEARCH_KEYS}
        research["technologies"] = research_row.technologies
        research["researched_at"] = research_row.researched_at
        research["data_quality"] = (research_row.raw_research or {}).get("data_quality")
        research["label"] = "ai_inferred"
    sources = list(await db.scalars(
        select(ResearchSource).where(ResearchSource.company_id == company_id).order_by(ResearchSource.fetched_at.desc()).limit(10)
    )) if company_id else []
    open_conflicts = await db.scalar(select(func.count()).select_from(FieldConflict).where(
        FieldConflict.organization_id == organization_id, FieldConflict.status == "open",
        FieldConflict.record_id.in_([record.id] + ([company_id] if company_id and record_type != "company" else [])),
    )) or 0
    return {
        "record": record,
        "company": company,
        "fields": [] if record_type == "company" else await current_fields(db, record_type, record.id),
        "company_fields": await current_fields(db, "company", company_id) if company_id else [],
        "research": research,
        "sources": sources,
        "open_conflicts": open_conflicts,
    }


async def list_conflicts(
    db: AsyncSession, organization_id: uuid.UUID, *, status: str = "open", page: int = 1, page_size: int = 50,
) -> tuple[list[tuple[FieldConflict, str | None]], int]:
    query = select(FieldConflict).where(FieldConflict.organization_id == organization_id, FieldConflict.status == status)
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    rows = list(await db.scalars(
        query.order_by(FieldConflict.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    ))
    labels: dict[uuid.UUID, str | None] = {}
    for record_type, model in _MODELS.items():
        ids = [c.record_id for c in rows if c.record_type == record_type]
        if not ids:
            continue
        for record in await db.scalars(select(model).where(model.id.in_(ids))):
            if record_type == "company":
                labels[record.id] = record.name
            else:
                name = " ".join(p for p in (record.first_name, record.last_name) if p)
                labels[record.id] = name or record.email
    return [(c, labels.get(c.record_id)) for c in rows], total


async def resolve_conflict(
    db: AsyncSession, organization_id: uuid.UUID, conflict_id: uuid.UUID, action: str, actor_id: uuid.UUID,
) -> FieldConflict:
    conflict = await db.scalar(select(FieldConflict).where(
        FieldConflict.id == conflict_id, FieldConflict.organization_id == organization_id,
    ))
    if conflict is None:
        raise NotFoundError("Conflict not found.")
    if conflict.status != "open":
        raise ConflictError(f"This conflict was already {conflict.status}.")
    now = datetime.now(timezone.utc)
    if action == "accept":
        model = _MODELS[conflict.record_type]
        record = await db.get(model, conflict.record_id)
        if record is None:
            raise NotFoundError("The record no longer exists.")
        value = (conflict.incoming_value or {}).get("v")
        setattr(record, conflict.field, value)
        # A person chose it, so it is now verified (closes this and other open conflicts on the field).
        await record_manual_edit(db, organization_id=organization_id, record_type=conflict.record_type,
                                 record_id=record.id, values={conflict.field: value}, actor_id=actor_id)
    conflict.status = "accepted" if action == "accept" else "rejected"
    conflict.resolved_by = actor_id
    conflict.resolved_at = now
    await db.flush()
    return conflict
