"""
Auto scoring triggers.

* A field an ICP criterion reads changed on a lead/contact/company → rescore
  that record against every active profile it already has a score for
  (debounced per record so a bulk edit scores once).
* A new record → scored against the default ICP by the periodic sweep
  (`score_new_records`), when the org setting `auto_score_new` is on.
* An email verification verdict changed → records with that address rescore.

Rescoring after a data change asks AI questions again only when the previous
score had AI answers (the cache makes unchanged inputs free).
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.crm.icp import IcpProfile, IcpScore
from app.models.crm.models import Contact, Lead
from app.services.icp.engine import DecisionContext, ScoringEngine
from app.services.icp.service import RECORD_MODELS, IcpService
from app.services.icp.titles import department_from_title, seniority_from_title

logger = logging.getLogger(__name__)

SCORING_FIELDS = {
    "lead": {"industry", "employee_count", "company_size", "revenue", "country", "job_title", "custom_fields",
             "company_id", "description", "seniority", "department", "company_name"},
    "contact": {"job_title", "department", "country", "company_id", "seniority", "metadata_"},
    "company": {"industry", "employee_count", "size_range", "annual_revenue", "country", "technologies",
                "description", "name"},
}
NEW_RECORD_WINDOW = timedelta(days=7)
SWEEP_BATCH = 500


def apply_title_rules(record: Lead | Contact, changed: set[str]) -> None:
    """Free and immediate: keep rule-derived seniority/department in step with
    the title unless a person set them in the same edit."""
    if "job_title" not in changed:
        return
    if "seniority" not in changed:
        record.seniority = seniority_from_title(record.job_title)
    if "department" not in changed and getattr(record, "department", None) is None:
        record.department = department_from_title(record.job_title)


async def records_changed(
    db: AsyncSession, organization_id: uuid.UUID, record_type: str, record_ids: list[uuid.UUID], changed: set[str],
) -> None:
    """Call after the change is committed."""
    if not record_ids or not (changed & SCORING_FIELDS.get(record_type, set())):
        return
    if record_type == "company":
        leads = list(await db.scalars(select(Lead.id).where(Lead.company_id.in_(record_ids), Lead.deleted_at.is_(None))))
        contacts = list(await db.scalars(select(Contact.id).where(Contact.company_id.in_(record_ids), Contact.deleted_at.is_(None))))
        await schedule_rescore(db, organization_id, "lead", leads)
        await schedule_rescore(db, organization_id, "contact", contacts)
        return
    await schedule_rescore(db, organization_id, record_type, record_ids)


async def email_status_changed(db: AsyncSession, organization_id: uuid.UUID, email: str) -> None:
    normalized = email.strip().lower()
    leads = list(await db.scalars(select(Lead.id).where(
        Lead.organization_id == organization_id, func.lower(func.trim(Lead.email)) == normalized,
    )))
    contacts = list(await db.scalars(select(Contact.id).where(
        Contact.organization_id == organization_id, Contact.email_normalized == normalized,
    )))
    await schedule_rescore(db, organization_id, "lead", leads)
    await schedule_rescore(db, organization_id, "contact", contacts)


async def schedule_rescore(db: AsyncSession, organization_id: uuid.UUID, record_type: str, ids: list[uuid.UUID]) -> None:
    if not ids:
        return
    if get_settings().enrichment_execute_eagerly:
        await rescore_records(db, organization_id, record_type, ids)
        return
    from app.workers.enrichment_tasks import enqueue_debounced_rescore

    try:
        await enqueue_debounced_rescore(organization_id, record_type, ids)
    except Exception:  # never fail the user's edit because scoring could not be queued
        logger.exception("could not queue ICP rescore")


async def rescore_records(db: AsyncSession, organization_id: uuid.UUID, record_type: str, ids: list[uuid.UUID]) -> int:
    """Rescores against profiles the record already has a score for (plus the
    default profile when auto scoring is on). Returns records scored."""
    service = IcpService(db)
    settings_row = await service.get_settings(organization_id)
    profiles = {p.id: p for p in await service.list_profiles(organization_id)}
    if not profiles:
        return 0
    default = next((p for p in profiles.values() if p.is_default), None)
    model = RECORD_MODELS[record_type]
    records = list(await db.scalars(select(model).where(
        model.organization_id == organization_id, model.id.in_(ids), model.deleted_at.is_(None),
    )))
    existing = (await db.execute(select(IcpScore).where(
        IcpScore.record_type == record_type, IcpScore.record_id.in_([r.id for r in records]),
    ))).scalars().all()
    by_record: dict[uuid.UUID, dict[uuid.UUID, IcpScore]] = {}
    for score in existing:
        by_record.setdefault(score.record_id, {})[score.profile_id] = score
    scored = 0
    async with DecisionContext(db, organization_id, settings_row) as ctx:
        engine = ScoringEngine(db, ctx)
        for record in records:
            previous = by_record.get(record.id, {})
            targets = [profiles[pid] for pid in previous if pid in profiles]
            if default is not None and default.id not in previous and settings_row.auto_score_new:
                targets.append(default)
            for profile in targets:
                old = previous.get(profile.id)
                had_ai = bool(old and any(
                    b.get("type") == "ai_question" and b.get("source") not in (None, "none") for b in old.breakdown
                ))
                include_ai = had_ai or (old is None and settings_row.ai_on_new)
                await engine.score(record_type, record, profile, include_ai=include_ai)
            if targets:
                scored += 1
            await db.commit()
    return scored


async def score_new_records(db: AsyncSession, organization_id: uuid.UUID) -> int:
    """Periodic sweep: recent records without a score for the default ICP."""
    service = IcpService(db)
    settings_row = await service.get_settings(organization_id)
    await db.commit()
    if not settings_row.auto_score_new:
        return 0
    default = await service.default_profile(organization_id)
    if default is None:
        return 0
    since = datetime.now(timezone.utc) - NEW_RECORD_WINDOW
    total = 0
    for record_type, model in RECORD_MODELS.items():
        has_score = exists().where(
            IcpScore.record_type == record_type, IcpScore.record_id == model.id, IcpScore.profile_id == default.id,
        )
        ids = list(await db.scalars(
            select(model.id).where(
                model.organization_id == organization_id, model.deleted_at.is_(None),
                model.created_at >= since, ~has_score,
            ).order_by(model.created_at).limit(SWEEP_BATCH)
        ))
        if ids:
            total += await rescore_records(db, organization_id, record_type, ids)
    return total


async def organizations_with_profiles(db: AsyncSession) -> list[uuid.UUID]:
    rows = await db.scalars(select(IcpProfile.organization_id).where(
        IcpProfile.status == "active", IcpProfile.is_default.is_(True), IcpProfile.deleted_at.is_(None),
    ).distinct())
    return list(rows)
