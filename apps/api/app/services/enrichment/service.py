"""
Enrichment and scoring jobs (single and bulk share one path).

A job lists records (leads or contacts), the ICP profiles to score against and
options. Each record is one item, committed on its own, so a crashed worker
resumes where it stopped and never researches or asks the AI twice for a done
record. mode="enrich" researches the company, applies fields with provenance,
derives seniority/department, then scores; mode="score" only scores.
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import ConflictError, NotFoundError, ValidationError
from app.models.ai.models import CompanyResearch
from app.models.crm.icp import EnrichmentJob, EnrichmentJobItem, IcpProfile, ResearchSource
from app.models.crm.models import Company, Contact, Lead
from app.models.enums import ActivityTypeEnum, AIJobStatusEnum
from app.models.identity.models import User
from app.repositories.activity_repository import ActivityRepository
from app.services.enrichment.mapper import company_values
from app.services.enrichment.provenance import FieldValue, apply_values, current_sources
from app.services.icp.engine import DecisionContext, ScoringEngine
from app.services.icp.service import RECORD_MODELS, IcpService

logger = logging.getLogger(__name__)

STALE_AFTER = timedelta(minutes=5)
MAX_JOB_ATTEMPTS = 10
_TERMINAL_AI = {AIJobStatusEnum.COMPLETED, AIJobStatusEnum.FAILED, AIJobStatusEnum.CANCELLED}
_COPY_FROM_COMPANY = ("industry", "employee_count", "country")


def _free_domains() -> frozenset[str]:
    from app.services.verification.providers.internal import FREE_PROVIDER_DOMAINS

    return FREE_PROVIDER_DOMAINS


def _domain_of(website: str | None, email: str | None) -> str | None:
    from app.services.company_service import _normalize_domain

    domain = _normalize_domain(website)
    if domain:
        return domain
    if email and "@" in email:
        host = email.rsplit("@", 1)[1].strip().lower()
        if host and host not in _free_domains():
            return host
    return None


class EnrichmentService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.icp = IcpService(db)
        self.activities = ActivityRepository(db)
        self._researched: set[uuid.UUID] = set()

    # ─── Queue ───────────────────────────────────────────────────────────

    async def queue(
        self,
        organization_id: uuid.UUID,
        *,
        actor: User | None,
        target_type: str,
        ids: list[uuid.UUID],
        profile_ids: list[uuid.UUID] | None,
        mode: str,
        force_research: bool = False,
        include_ai: bool = True,
        source: str = "manual",
        retry_of: uuid.UUID | None = None,
        dispatch: bool = True,
    ) -> EnrichmentJob:
        if target_type not in RECORD_MODELS:
            raise ValidationError(errors={"target_type": ["Must be lead or contact."]})
        if mode not in ("enrich", "score"):
            raise ValidationError(errors={"mode": ["Must be enrich or score."]})
        unique_ids = list(dict.fromkeys(ids))
        if not unique_ids:
            raise ValidationError(errors={"ids": ["Select at least one record."]})
        limit = get_settings().enrichment_bulk_max_records
        if len(unique_ids) > limit:
            raise ValidationError(f"At most {limit} records per job.", errors={"ids": [f"Max {limit}."]})

        model = RECORD_MODELS[target_type]
        found = set(await self.db.scalars(select(model.id).where(
            model.organization_id == organization_id, model.id.in_(unique_ids), model.deleted_at.is_(None),
        )))
        unique_ids = [i for i in unique_ids if i in found]
        if not unique_ids:
            raise NotFoundError("None of the selected records were found.")

        profiles: list[IcpProfile] = []
        for pid in dict.fromkeys(profile_ids or []):
            profile = await self.icp.require_profile(organization_id, pid)
            if profile.status != "active":
                raise ValidationError(f"ICP profile '{profile.name}' is archived.")
            profiles.append(profile)
        if mode == "score" and not profiles:
            default = await self.icp.default_profile(organization_id)
            if default is None:
                raise ValidationError("Create an ICP profile first.", errors={"profile_ids": ["No ICP profile."]})
            profiles = [default]

        job = EnrichmentJob(
            organization_id=organization_id, mode=mode, source=source, target_type=target_type,
            profile_ids=[str(p.id) for p in profiles],
            options={"force_research": bool(force_research), "include_ai": bool(include_ai)},
            status="queued", total=len(unique_ids), processed=0, counts={},
            requested_by=actor.id if actor else None, retry_of_job_id=retry_of,
        )
        self.db.add(job)
        await self.db.flush()
        self.db.add_all([
            EnrichmentJobItem(organization_id=organization_id, job_id=job.id, position=i, record_id=rid)
            for i, rid in enumerate(unique_ids)
        ])
        if mode == "enrich":
            await self.db.execute(
                update(model).where(model.id.in_(unique_ids)).values(enrichment_status="queued")
                .execution_options(synchronize_session=False)
            )
        await self.db.commit()
        if dispatch:
            await self.dispatch(job)
        return job

    async def dispatch(self, job: EnrichmentJob) -> None:
        if get_settings().enrichment_execute_eagerly:
            await self.process(job.id)
            await self.db.refresh(job)
            return
        from app.workers.enrichment_tasks import enqueue_job

        enqueue_job(job.id)

    # ─── Read / control ──────────────────────────────────────────────────

    async def require_job(self, organization_id: uuid.UUID, job_id: uuid.UUID) -> EnrichmentJob:
        job = await self.db.scalar(select(EnrichmentJob).where(
            EnrichmentJob.id == job_id, EnrichmentJob.organization_id == organization_id,
        ).execution_options(populate_existing=True))
        if job is None:
            raise NotFoundError("Enrichment job not found.")
        return job

    async def list_jobs(self, organization_id: uuid.UUID, *, limit: int = 20) -> list[EnrichmentJob]:
        rows = await self.db.scalars(
            select(EnrichmentJob).where(EnrichmentJob.organization_id == organization_id)
            .order_by(EnrichmentJob.created_at.desc()).limit(limit)
        )
        return list(rows)

    async def job_items(self, job: EnrichmentJob, *, status: str | None = None, page: int = 1, page_size: int = 50):
        query = select(EnrichmentJobItem).where(EnrichmentJobItem.job_id == job.id)
        if status:
            query = query.where(EnrichmentJobItem.status == status)
        total = await self.db.scalar(select(func.count()).select_from(query.subquery())) or 0
        rows = await self.db.scalars(
            query.order_by(EnrichmentJobItem.position).offset((page - 1) * page_size).limit(page_size)
        )
        return list(rows), total

    async def cancel(self, job: EnrichmentJob) -> EnrichmentJob:
        if job.status not in ("queued", "processing"):
            raise ConflictError(f"A {job.status} job cannot be cancelled.")
        job.status = "cancelled"
        job.completed_at = datetime.now(timezone.utc)
        model = RECORD_MODELS[job.target_type]
        pending = select(EnrichmentJobItem.record_id).where(
            EnrichmentJobItem.job_id == job.id, EnrichmentJobItem.status == "pending",
        )
        await self.db.execute(
            update(model).where(model.id.in_(pending), model.enrichment_status.in_(("queued", "processing")))
            .values(enrichment_status=None).execution_options(synchronize_session=False)
        )
        await self.db.commit()
        return job

    async def retry(self, job: EnrichmentJob, actor: User) -> EnrichmentJob:
        if job.status in ("queued", "processing"):
            raise ConflictError("The job is still running.")
        ids = list(await self.db.scalars(select(EnrichmentJobItem.record_id).where(
            EnrichmentJobItem.job_id == job.id, EnrichmentJobItem.status.in_(("failed", "partial")),
        ).order_by(EnrichmentJobItem.position)))
        if not ids:
            raise ValidationError("Nothing to retry: no failed or partial records.")
        return await self.queue(
            job.organization_id, actor=actor, target_type=job.target_type, ids=ids,
            profile_ids=[uuid.UUID(p) for p in job.profile_ids], mode=job.mode,
            force_research=bool(job.options.get("force_research")), include_ai=bool(job.options.get("include_ai", True)),
            source="retry", retry_of=job.id,
        )

    async def resumable(self) -> list[tuple[uuid.UUID, uuid.UUID]]:
        stale = datetime.now(timezone.utc) - STALE_AFTER
        rows = await self.db.execute(select(EnrichmentJob.id, EnrichmentJob.organization_id).where(
            EnrichmentJob.status.in_(("queued", "processing")),
            or_(EnrichmentJob.heartbeat_at.is_(None), EnrichmentJob.heartbeat_at < stale),
            EnrichmentJob.created_at < stale,
        ))
        return [(job_id, org) for job_id, org in rows.all()]

    # ─── Process ─────────────────────────────────────────────────────────

    async def _claim(self, job_id: uuid.UUID) -> EnrichmentJob | None:
        now = datetime.now(timezone.utc)
        claimed = await self.db.execute(
            update(EnrichmentJob)
            .where(
                EnrichmentJob.id == job_id,
                EnrichmentJob.status.in_(("queued", "processing")),
                or_(EnrichmentJob.status == "queued", EnrichmentJob.heartbeat_at.is_(None),
                    EnrichmentJob.heartbeat_at < now - STALE_AFTER),
            )
            .values(status="processing", heartbeat_at=now, attempt_count=EnrichmentJob.attempt_count + 1,
                    started_at=func.coalesce(EnrichmentJob.started_at, now))
            .returning(EnrichmentJob.id)
        )
        if claimed.scalar_one_or_none() is None:
            await self.db.rollback()
            return None
        await self.db.commit()
        job = await self.db.scalar(select(EnrichmentJob).where(EnrichmentJob.id == job_id)
                                   .execution_options(populate_existing=True))
        if job is not None and job.attempt_count > MAX_JOB_ATTEMPTS:
            job.status, job.error_message = "failed", "Gave up after repeated worker restarts."
            job.completed_at = datetime.now(timezone.utc)
            await self.db.commit()
            return None
        return job

    async def process(self, job_id: uuid.UUID) -> None:
        job = await self._claim(job_id)
        if job is None:
            return
        profiles = [p for p in await self.icp.list_profiles(job.organization_id) if str(p.id) in job.profile_ids]
        settings_row = await self.icp.get_settings(job.organization_id)
        await self.db.commit()
        actor = await self._actor(job)
        async with DecisionContext(self.db, job.organization_id, settings_row) as ctx:
            engine = ScoringEngine(self.db, ctx)
            while True:
                status = await self.db.scalar(select(EnrichmentJob.status).where(EnrichmentJob.id == job.id))
                if status == "cancelled":
                    return
                item = await self.db.scalar(
                    select(EnrichmentJobItem)
                    .where(EnrichmentJobItem.job_id == job.id, EnrichmentJobItem.status == "pending")
                    .order_by(EnrichmentJobItem.position).limit(1)
                )
                if item is None:
                    break
                cost_before = ctx.spent_now
                try:
                    item_status, detail, research_cost = await self._process_item(job, item, engine, profiles, actor)
                except Exception as exc:  # one bad record must not stop the job
                    logger.exception("enrichment item failed", extra={"job_id": str(job.id)})
                    await self.db.rollback()
                    item = await self.db.get(EnrichmentJobItem, item.id)
                    job = await self.db.get(EnrichmentJob, job.id)
                    item_status, detail, research_cost = "failed", {"error": type(exc).__name__}, 0.0
                    item.error_message = str(exc)[:500]
                    await self._set_record_status(job, item.record_id, "failed")
                item.status = item_status
                item.detail = detail
                job.processed += 1
                job.counts = {**(job.counts or {}), item_status: (job.counts or {}).get(item_status, 0) + 1}
                job.cost_usd = round(job.cost_usd + research_cost + (ctx.spent_now - cost_before), 8)
                job.heartbeat_at = datetime.now(timezone.utc)
                await self.db.commit()

            counts = job.counts or {}
            ok = counts.get("completed", 0) + counts.get("skipped", 0)
            if counts.get("failed", 0) == job.total and job.total:
                job.status = "failed"
            elif ok == job.total:
                job.status = "completed"
            else:
                job.status = "partial"
            if ctx.blocked:
                job.error_message = "; ".join(f"{name}: {msg}" for name, msg in ctx.blocked.items())[:500]
            job.completed_at = datetime.now(timezone.utc)
            await self.db.commit()

    async def _actor(self, job: EnrichmentJob) -> User:
        if job.requested_by:
            user = await self.db.get(User, job.requested_by)
            if user is not None:
                return user
        from app.services.system_actor import resolve_org_owner

        return await resolve_org_owner(self.db, job.organization_id)

    async def _set_record_status(self, job: EnrichmentJob, record_id: uuid.UUID, status: str) -> None:
        if job.mode != "enrich":
            return
        model = RECORD_MODELS[job.target_type]
        await self.db.execute(
            update(model).where(model.id == record_id).values(enrichment_status=status)
            .execution_options(synchronize_session=False)
        )

    async def _process_item(
        self, job: EnrichmentJob, item: EnrichmentJobItem, engine: ScoringEngine, profiles: list[IcpProfile],
        actor: User,
    ) -> tuple[str, dict, float]:
        model = RECORD_MODELS[job.target_type]
        record = await self.db.scalar(select(model).where(model.id == item.record_id, model.deleted_at.is_(None)))
        if record is None:
            return "skipped", {"reason": "record_deleted"}, 0.0
        detail: dict[str, Any] = {}
        status = "completed"
        research_cost = 0.0
        include_ai = bool(job.options.get("include_ai", True))
        if job.mode == "enrich":
            record.enrichment_status = "processing"
            await self.db.flush()
            status, enrich_detail, research_cost = await self._enrich(job, record, engine, actor, include_ai)
            detail.update(enrich_detail)
        scores = {}
        for profile in profiles:
            row = await engine.score(job.target_type, record, profile, include_ai=include_ai)
            scores[str(profile.id)] = {"score": row.score, "band": row.band, "status": row.status}
            if row.status == "partial" and include_ai and status == "completed":
                if any(b.get("reason") not in (None, "no_data", "must_have_failed") for b in row.breakdown
                       if b.get("type") == "ai_question" and b.get("value") is None):
                    status = "partial"
        detail["scores"] = scores
        return status, detail, research_cost

    # ─── Enrichment of one record ────────────────────────────────────────

    async def _ensure_company(self, job: EnrichmentJob, record: Lead | Contact) -> Company | None:
        if record.company_id:
            return await self.db.get(Company, record.company_id)
        website = record.website if isinstance(record, Lead) else None
        email = record.email
        name = record.company_name if isinstance(record, Lead) else None
        domain = _domain_of(website, email)
        company = None
        if domain:
            company = await self.db.scalar(select(Company).where(
                Company.organization_id == job.organization_id, Company.domain == domain, Company.deleted_at.is_(None),
            ))
        if company is None and name:
            company = await self.db.scalar(select(Company).where(
                Company.organization_id == job.organization_id, func.lower(Company.name) == name.strip().lower(),
                Company.deleted_at.is_(None),
            ).limit(1))
        if company is None and (domain or name):
            company = Company(
                organization_id=job.organization_id, name=(name or domain or "Unknown")[:255],
                website=website or (f"https://{domain}" if domain else None), domain=domain,
                created_by=job.requested_by,
            )
            self.db.add(company)
            await self.db.flush()
        if company is not None:
            if isinstance(record, Contact):
                # Keep contact_company_relationships in step (CRM Phase 4).
                from app.services.crm.relationship_service import RelationshipService

                await RelationshipService(self.db).apply_pointer_change(record, company.id, actor_id=job.requested_by)
            record.company_id = company.id
            await self.db.flush()
        return company

    async def _research(self, job: EnrichmentJob, company: Company, actor: User) -> tuple[CompanyResearch | None, float, str]:
        """Runs (or reuses) company research. Returns (row, cost, data_quality)."""
        from app.services.ai.company_research_service import CompanyResearchService
        from app.workers.research_tasks import _wait_for_terminal

        before = await self.db.scalar(select(CompanyResearch).where(CompanyResearch.company_id == company.id))
        before_job = before.ai_job_id if before else None
        force = bool(job.options.get("force_research")) and company.id not in self._researched
        service = CompanyResearchService(self.db)
        ai_job = await service.trigger_research(
            job.organization_id, company.id, actor=actor, force=force, auto_finalize=False,
        )
        self._researched.add(company.id)
        if ai_job.status not in _TERMINAL_AI:
            ai_job = await _wait_for_terminal(self.db, ai_job.id, job.organization_id)
            if ai_job is not None and ai_job.status in _TERMINAL_AI:
                ai_job = await service.finalize(ai_job, company, actor)
        row = await self.db.scalar(select(CompanyResearch).where(CompanyResearch.company_id == company.id)
                                   .execution_options(populate_existing=True))
        cost = 0.0
        if ai_job is not None and ai_job.id != before_job:
            cost = float(ai_job.cost_usd or 0.0)
        quality = ((row.raw_research or {}).get("data_quality") if row else None) or "llm_knowledge_only"
        if ai_job is None or ai_job.status != AIJobStatusEnum.COMPLETED or row is None:
            return None, cost, quality
        return row, cost, quality

    async def _enrich(
        self, job: EnrichmentJob, record: Lead | Contact, engine: ScoringEngine, actor: User, include_ai: bool,
    ) -> tuple[str, dict, float]:
        detail: dict[str, Any] = {}
        problems: list[str] = []
        cost = 0.0
        company = await self._ensure_company(job, record)
        if company is None:
            problems.append("no_company")
        else:
            detail["company_id"] = str(company.id)
            research, cost, quality = await self._research(job, company, actor)
            if research is None:
                problems.append("research_failed")
                company.enrichment_status = "failed"
            else:
                values = company_values(research.raw_research or {}, website=company.website,
                                        web_enriched=quality == "web_enriched")
                counts = await apply_values(self.db, organization_id=job.organization_id, record_type="company",
                                            record=company, values=values, job_id=job.id)
                detail["company_fields"] = counts
                detail["data_quality"] = quality
                if quality != "web_enriched":
                    problems.append("website_unavailable")
                already = await self.db.scalar(select(ResearchSource.id).where(
                    ResearchSource.company_id == company.id, ResearchSource.ai_job_id == research.ai_job_id,
                ))
                if already is None:
                    self.db.add(ResearchSource(
                        organization_id=job.organization_id, company_id=company.id,
                        url=company.website or f"llm://{company.name}"[:1024],
                        kind="website" if quality == "web_enriched" else "llm_knowledge",
                        fetched_at=research.researched_at, ai_job_id=research.ai_job_id,
                        used_for=[v.field for v in values],
                    ))
                company.enrichment_status = "partial" if quality != "web_enriched" else "completed"
                company.enriched_at = datetime.now(timezone.utc)
                if isinstance(record, Lead):
                    sources = await current_sources(self.db, "company", company.id, set(_COPY_FROM_COMPANY))
                    copied = [
                        FieldValue(f, getattr(company, f), sources.get(f, "provider"), "company")
                        for f in _COPY_FROM_COMPANY if getattr(company, f) is not None
                    ]
                    detail["lead_fields"] = await apply_values(
                        self.db, organization_id=job.organization_id, record_type="lead", record=record,
                        values=copied, job_id=job.id,
                    )

        if record.job_title:
            derived = await engine.classify_title(record, record_type=job.target_type, allow_ai=include_ai)
            values = [
                FieldValue(name, value, "rule" if source == "rule" else "ai_inferred",
                           "title_rules" if source == "rule" else source, None, confidence)
                for name, (value, source, confidence) in derived.items()
            ]
            if values:
                detail["title_fields"] = await apply_values(
                    self.db, organization_id=job.organization_id, record_type=job.target_type, record=record,
                    values=values, job_id=job.id,
                )
            if "seniority" not in derived:
                problems.append("seniority_unknown")

        if company is None and not record.job_title:
            status = "failed"
        elif "research_failed" in problems or "website_unavailable" in problems or (
            "no_company" in problems and record.job_title
        ):
            status = "partial"
        else:
            status = "completed"
        detail["problems"] = problems
        record.enrichment_status = status
        record.enriched_at = datetime.now(timezone.utc)
        # Lead or contact timeline (ACT-04).
        await self.activities.record(
            organization_id=job.organization_id, actor_id=job.requested_by,
            lead_id=record.id if isinstance(record, Lead) else None,
            contact_id=record.id if isinstance(record, Contact) else None,
            entity_type="enrichment_job", entity_id=job.id,
            idempotency_key=f"enrichment:{job.id}:{record.id}:{status}",
            activity_type=ActivityTypeEnum.ENRICHMENT_COMPLETED,
            summary=f"Enrichment {status}" + (f" ({', '.join(problems)})" if problems else ""),
            metadata={"job_id": str(job.id), "status": status},
        )
        await self.db.flush()
        return status, detail, cost
