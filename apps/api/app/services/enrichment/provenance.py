"""
Field-level provenance and precedence (ENR-04, ENR-05, ENR-10).

Precedence: manual_verified > provider > rule > ai_inferred. A value already
on a record without a provenance row came from a person or an import, so it is
treated as manual_verified: enrichment never silently overwrites it. When a
lower-precedence value disagrees on a reviewable field, a conflict is opened.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.crm.icp import EnrichmentResult, FieldConflict

PRECEDENCE = {"manual_verified": 4, "provider": 3, "rule": 2, "ai_inferred": 1}
CONFLICT_FIELDS = {"industry", "country", "employee_count", "seniority", "department"}
ENRICHABLE_FIELDS = {
    "company": {"description", "industry", "employee_count", "country", "technologies"},
    "lead": {"industry", "employee_count", "country", "seniority", "department", "job_title"},
    "contact": {"seniority", "department", "job_title", "country"},
}


@dataclass
class FieldValue:
    field: str
    value: Any
    source_type: str
    provider: str | None = None
    source_url: str | None = None
    confidence: float | None = None


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def same_value(a: Any, b: Any) -> bool:
    if isinstance(a, str) and isinstance(b, str):
        return a.strip().lower() == b.strip().lower()
    if isinstance(a, (int, float)) and isinstance(b, (int, float)) and not isinstance(a, bool):
        if a == b:
            return True
        return abs(a - b) <= 0.1 * max(abs(a), abs(b))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return {str(x).strip().lower() for x in a} == {str(x).strip().lower() for x in b}
    return a == b


async def current_sources(
    db: AsyncSession, record_type: str, record_id: uuid.UUID, fields: set[str],
) -> dict[str, str]:
    rows = await db.scalars(
        select(EnrichmentResult).where(
            EnrichmentResult.record_type == record_type, EnrichmentResult.record_id == record_id,
            EnrichmentResult.field.in_(fields), EnrichmentResult.is_current.is_(True),
        )
    )
    return {row.field: row.source_type for row in rows}


async def _unset_current(db: AsyncSession, record_type: str, record_id: uuid.UUID, field: str) -> None:
    await db.execute(
        update(EnrichmentResult)
        .where(
            EnrichmentResult.record_type == record_type, EnrichmentResult.record_id == record_id,
            EnrichmentResult.field == field, EnrichmentResult.is_current.is_(True),
        )
        .values(is_current=False)
        .execution_options(synchronize_session=False)
    )


async def apply_values(
    db: AsyncSession,
    *,
    organization_id: uuid.UUID,
    record_type: str,
    record: Any,
    values: list[FieldValue],
    job_id: uuid.UUID | None,
) -> dict[str, int]:
    counts = {"written": 0, "unchanged": 0, "kept": 0, "conflicts": 0}
    values = [v for v in values if not _empty(v.value)]
    if not values:
        return counts
    sources = await current_sources(db, record_type, record.id, {v.field for v in values})
    now = datetime.now(timezone.utc)
    for v in values:
        existing = getattr(record, v.field)
        row = EnrichmentResult(
            organization_id=organization_id, record_type=record_type, record_id=record.id, field=v.field,
            value={"v": v.value}, source_type=v.source_type, provider=v.provider, source_url=v.source_url,
            confidence=v.confidence, retrieved_at=now, job_id=job_id, is_current=False,
        )
        if _empty(existing):
            await _unset_current(db, record_type, record.id, v.field)
            setattr(record, v.field, v.value)
            row.is_current = True
            counts["written"] += 1
        elif same_value(existing, v.value):
            counts["unchanged"] += 1
            if v.field not in sources:
                # Same value, no provenance yet (e.g. research filled the gap
                # itself): record where it came from.
                row.is_current = True
        else:
            current = sources.get(v.field, "manual_verified")
            if PRECEDENCE[v.source_type] > PRECEDENCE[current]:
                await _unset_current(db, record_type, record.id, v.field)
                setattr(record, v.field, v.value)
                row.is_current = True
                counts["written"] += 1
            else:
                counts["kept"] += 1
                if v.field in CONFLICT_FIELDS and await _open_conflict(
                    db, organization_id=organization_id, record_type=record_type, record_id=record.id,
                    field=v.field, current_value=existing, current_source=current, incoming=v, job_id=job_id,
                ):
                    counts["conflicts"] += 1
        db.add(row)
    await db.flush()
    return counts


async def _open_conflict(
    db: AsyncSession, *, organization_id: uuid.UUID, record_type: str, record_id: uuid.UUID, field: str,
    current_value: Any, current_source: str, incoming: FieldValue, job_id: uuid.UUID | None,
) -> bool:
    existing = await db.scalars(select(FieldConflict).where(
        FieldConflict.record_type == record_type, FieldConflict.record_id == record_id,
        FieldConflict.field == field, FieldConflict.status.in_(("open", "rejected")),
    ))
    for conflict in existing:
        if same_value((conflict.incoming_value or {}).get("v"), incoming.value):
            return False  # already open, or already rejected by a person
    db.add(FieldConflict(
        organization_id=organization_id, record_type=record_type, record_id=record_id, field=field,
        current_value={"v": current_value}, current_source=current_source, incoming_value={"v": incoming.value},
        incoming_source=incoming.source_type, incoming_provider=incoming.provider, job_id=job_id,
    ))
    return True


async def record_manual_edit(
    db: AsyncSession, *, organization_id: uuid.UUID, record_type: str, record_id: uuid.UUID,
    values: dict[str, Any], actor_id: uuid.UUID | None,
) -> None:
    """A person typed these values: they become manual_verified, and open
    conflicts on those fields are closed (the person decided)."""
    fields = ENRICHABLE_FIELDS.get(record_type, set()) & set(values)
    if not fields:
        return
    now = datetime.now(timezone.utc)
    for name in fields:
        await _unset_current(db, record_type, record_id, name)
        if not _empty(values[name]):
            db.add(EnrichmentResult(
                organization_id=organization_id, record_type=record_type, record_id=record_id, field=name,
                value={"v": _jsonable(values[name])}, source_type="manual_verified", provider="user",
                retrieved_at=now, is_current=True,
            ))
    await db.execute(
        update(FieldConflict)
        .where(
            FieldConflict.record_type == record_type, FieldConflict.record_id == record_id,
            FieldConflict.field.in_(fields), FieldConflict.status == "open",
        )
        .values(status="rejected", resolved_by=actor_id, resolved_at=now)
        .execution_options(synchronize_session=False)
    )
    await db.flush()


def _jsonable(value: Any) -> Any:
    if hasattr(value, "value"):
        return value.value
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    return value
