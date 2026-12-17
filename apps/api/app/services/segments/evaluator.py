"""
Live segment evaluation (SEG-06, SEG-07, SEG-10) and explain (SEG-08).

Every query starts from `visible_contacts(user)`: the caller's organization,
not deleted, not archived, and only if the caller may read contacts. When
owner-scoped visibility arrives it is added here once and every audience
(preview, list-from-segment, campaigns) follows.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from opentelemetry import metrics
from sqlalchemy import ColumnElement, Select, and_, case, false, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.exceptions.errors import NotFoundError
from app.models.crm.models import Contact
from app.models.identity.models import User
from app.services.rbac_service import RBACService
from app.services.segments.fields import PrimaryCompany, uses_company
from app.services.segments.rules import (
    Condition,
    Group,
    compile_condition,
    compile_rules,
    describe_condition,
    field_keys,
    summarize,
)

_meter = metrics.get_meter("salespilot.crm")
SEGMENT_EVALUATED = _meter.create_counter(
    "segment.evaluated", unit="{evaluation}", description="Segment evaluations (preview, explain, list add)"
)
SEGMENT_DURATION = _meter.create_histogram(
    "segment.evaluation.duration", unit="ms", description="Time to count and page a segment"
)


async def visible_contacts(db: AsyncSession, user: User) -> ColumnElement[bool]:
    """Contacts this user may see in audiences (SEG-10)."""
    allowed = await RBACService(db).has_permission(user.id, user.organization_id, "contacts", "read")
    if not allowed:
        return false()
    return and_(
        Contact.organization_id == user.organization_id,
        Contact.deleted_at.is_(None),
        Contact.archived_at.is_(None),
    )


def audience_query(
    organization_id: uuid.UUID, group: Group, visible: ColumnElement[bool], *columns: Any, now: datetime | None = None,
) -> Select:
    """SELECT <columns> FROM contacts [LEFT JOIN primary company] WHERE org AND visible AND rules."""
    query = select(*(columns or (Contact.id,))).select_from(Contact)
    if uses_company(field_keys(group)):
        query = query.outerjoin(
            PrimaryCompany, and_(PrimaryCompany.id == Contact.company_id, PrimaryCompany.deleted_at.is_(None))
        )
    return query.where(Contact.organization_id == organization_id, visible, compile_rules(group, organization_id, now=now))


@dataclass
class PreviewResult:
    count: int
    capped: bool
    cap: int
    contacts: list[Contact]
    duration_ms: float


async def preview(
    db: AsyncSession, user: User, group: Group, *, page: int = 1, page_size: int = 25, kind: str = "preview",
) -> PreviewResult:
    """Count (up to the row cap) and the first page, newest contacts first."""
    started = time.perf_counter()
    cap = get_settings().segment_max_rows
    visible = await visible_contacts(db, user)
    ids = audience_query(user.organization_id, group, visible, Contact.id)
    count = await db.scalar(select(func.count()).select_from(ids.limit(cap + 1).subquery())) or 0
    rows = list(await db.scalars(
        audience_query(user.organization_id, group, visible, Contact)
        .options(selectinload(Contact.company))
        .order_by(Contact.created_at.desc(), Contact.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ))
    duration = (time.perf_counter() - started) * 1000
    SEGMENT_EVALUATED.add(1, {"kind": kind})
    SEGMENT_DURATION.record(duration, {"kind": kind})
    return PreviewResult(count=min(count, cap), capped=count > cap, cap=cap, contacts=rows, duration_ms=round(duration, 1))


async def matches(db: AsyncSession, user: User, group: Group, contact_id: uuid.UUID) -> bool:
    visible = await visible_contacts(db, user)
    found = await db.scalar(audience_query(user.organization_id, group, visible, Contact.id).where(Contact.id == contact_id))
    return found is not None


# ─── Explain ───────────────────────────────────────────────────────────────────


async def explain(
    db: AsyncSession, user: User, group: Group, contact_id: uuid.UUID, names: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Which conditions this contact meets, with its actual values (SEG-08)."""
    visible = await visible_contacts(db, user)
    conditions: list[Condition] = []
    _collect(group, conditions)
    columns: list[Any] = [Contact.id]
    for index, cond in enumerate(conditions):
        expr = compile_condition(cond, user.organization_id)
        columns.append(case((expr, literal(True)), else_=literal(False)).label(f"m{index}"))
        if cond.spec.column is not None:
            columns.append(cond.spec.column().label(f"v{index}"))
    query = select(*columns).select_from(Contact)
    if uses_company(field_keys(group)):
        query = query.outerjoin(
            PrimaryCompany, and_(PrimaryCompany.id == Contact.company_id, PrimaryCompany.deleted_at.is_(None))
        )
    row = (await db.execute(
        query.where(Contact.organization_id == user.organization_id, visible, Contact.id == contact_id)
    )).mappings().first()
    if row is None:
        raise NotFoundError("Contact not found.")

    results = {id(cond): (bool(row[f"m{i}"]), row.get(f"v{i}")) for i, cond in enumerate(conditions)}
    tree = _explain_group(group, results, names or {})
    return {"contact_id": str(contact_id), "matches": tree["matched"], "summary": summarize(group, names), "result": tree}


def _collect(group: Group, out: list[Condition]) -> None:
    for child in group.children:
        if isinstance(child, Group):
            _collect(child, out)
        else:
            out.append(child)


def _plain(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _explain_group(group: Group, results: dict[int, tuple[bool, Any]], names: dict[str, str]) -> dict[str, Any]:
    children = []
    for child in group.children:
        if isinstance(child, Group):
            node = _explain_group(child, results, names)
        else:
            matched, actual = results[id(child)]
            node = {
                "type": "condition",
                "field": child.spec.key,
                "label": child.spec.label,
                "operator": child.operator,
                "value": [_plain(v) for v in child.value] if isinstance(child.value, list) else _plain(child.value),
                "text": describe_condition(child, names),
                "matched": matched,
                "actual": names.get(str(actual), _plain(actual)) if child.spec.type == "user" else _plain(actual),
            }
        children.append(node)
    # Empty groups constrain nothing (rules.py), so they count as met.
    effective = [c for c in children if c["type"] == "condition" or c.get("effective", True)]
    if not effective:
        matched = True
    elif group.op == "and":
        matched = all(c["matched"] for c in effective)
    else:
        matched = any(c["matched"] for c in effective)
    return {
        "type": "group",
        "op": group.op,
        "matched": matched,
        "effective": bool(effective),
        "children": children,
    }
