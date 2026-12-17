"""
Scores one lead/contact against one ICP profile and stores the result.

Flow: build Subject → rule criteria (free) → must-have gate → AI questions
through the decision chain (Jev → LLM, org setting) with an answer cache and
a monthly budget → aggregate → upsert `icp_scores` → refresh the primary
score cached on the record (+ `lead_scores` history, `icp_match_score`).
"""

import asyncio
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.ai.models import CompanyResearch
from app.models.crm.icp import IcpDecision, IcpProfile, IcpScore, IcpSettings
from app.models.crm.models import Company, Contact, Lead, LeadScore
from app.models.enums import ActivityTypeEnum
from app.repositories.activity_repository import ActivityRepository
from app.security.crypto import decrypt_secret
from app.services.icp.decision.base import (
    Answer,
    DecisionBatch,
    DecisionError,
    DecisionModel,
    DecisionRateLimited,
    DecisionTemporaryError,
    DecisionUnavailable,
    Question,
)
from app.services.icp.decision.jev import JevModel
from app.services.icp.decision.llm import LLMDecisionModel
from app.services.icp.scoring import (
    AI_ANSWERS,
    CriterionResult,
    Subject,
    aggregate,
    ai_result,
    employee_count_of,
    rule_result,
    unknown_result,
)
from app.services.icp.titles import DEPARTMENTS, SENIORITY_LEVELS, department_from_title, seniority_from_title

CACHE_DAYS = 90
RETRY_BACKOFF_SECONDS = (1.0,)  # patched to () in tests
TITLE_MIN_CONFIDENCE = 0.6
MODEL_ORDERS = {"jev_then_llm": ("jev", "llm"), "llm_only": ("llm",), "jev_only": ("jev",)}

# Tests replace real models: {"jev": FakeDecisionModel(...), "llm": ...}
DECISION_OVERRIDES: dict[str, DecisionModel] = {}

Record = Lead | Contact


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(timezone.utc)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def cache_key(purpose: str, question: Question, extra: str, state: str) -> str:
    payload = json.dumps(
        [purpose, question.instructions, question.options, extra, state], ensure_ascii=False, sort_keys=True,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class AskResult:
    answers: dict[str, tuple[Answer, str]] = field(default_factory=dict)  # id → (answer, source)
    reasons: dict[str, str] = field(default_factory=dict)  # id → why unanswered
    cost_usd: float = 0.0
    models: set[str] = field(default_factory=set)


class DecisionContext:
    """Per request / job: model chain, blocked models, budget. Owns an httpx client."""

    def __init__(self, db: AsyncSession, organization_id: uuid.UUID, settings_row: IcpSettings | None) -> None:
        self.db = db
        self.organization_id = organization_id
        self.settings_row = settings_row
        self.order = MODEL_ORDERS.get(settings_row.model_order if settings_row else "jev_then_llm", ("jev", "llm"))
        self.blocked: dict[str, str] = {}
        self._models: dict[str, DecisionModel] = {}
        self._client: httpx.AsyncClient | None = None
        self.budget = settings_row.monthly_budget_usd if settings_row else None
        self._spent: float | None = None
        self.spent_now = 0.0

    async def __aenter__(self) -> "DecisionContext":
        self._client = httpx.AsyncClient()
        return self

    async def __aexit__(self, *exc) -> None:
        if self._client is not None:
            await self._client.aclose()

    async def model(self, name: str) -> DecisionModel:
        if name in DECISION_OVERRIDES:
            return DECISION_OVERRIDES[name]
        if name not in self._models:
            if name == "jev":
                row = self.settings_row
                key = decrypt_secret(row.jev_api_key_encrypted) if row and row.jev_api_key_encrypted else None
                key = key or get_settings().jev_api_key
                assert self._client is not None, "DecisionContext must be entered"
                self._models[name] = JevModel(
                    key, base_url=(row.jev_base_url if row else None) or get_settings().jev_base_url,
                    model=row.jev_model if row else "jev-latest", client=self._client,
                )
            else:
                self._models[name] = await LLMDecisionModel.for_organization(self.db, self.organization_id)
        return self._models[name]

    async def spent_this_month(self) -> float:
        if self._spent is None:
            self._spent = float(await self.db.scalar(
                select(func.coalesce(func.sum(IcpDecision.cost_usd), 0.0)).where(
                    IcpDecision.organization_id == self.organization_id,
                    IcpDecision.created_at >= month_start(),
                )
            ) or 0.0)
        return self._spent + self.spent_now

    async def over_budget(self) -> bool:
        return self.budget is not None and await self.spent_this_month() >= self.budget


class ScoringEngine:
    def __init__(self, db: AsyncSession, ctx: DecisionContext) -> None:
        self.db = db
        self.ctx = ctx
        self.activities = ActivityRepository(db)

    # ─── Subject ──────────────────────────────────────────────────────────

    async def _company(self, company_id: uuid.UUID | None) -> Company | None:
        return await self.db.get(Company, company_id) if company_id else None

    async def _research(self, company_id: uuid.UUID | None) -> dict:
        if not company_id:
            return {}
        row = await self.db.scalar(select(CompanyResearch).where(CompanyResearch.company_id == company_id))
        if row is None:
            return {}
        return {
            "summary": row.summary, "products_services": row.products_services,
            "target_customers": row.target_customers, "business_model": row.business_model,
        }

    async def build_subject(self, record_type: str, record: Record) -> Subject:
        company = await self._company(record.company_id)
        research = await self._research(record.company_id)
        title = record.job_title
        seniority = record.seniority or seniority_from_title(title)
        department = record.department or department_from_title(title)
        technologies = list(company.technologies or []) if company else []
        if record_type == "lead":
            lead: Lead = record  # type: ignore[assignment]
            return Subject(
                record_type="lead", record_id=lead.id,
                name=" ".join(p for p in (lead.first_name, lead.last_name) if p) or None,
                company_name=lead.company_name or (company.name if company else None),
                industry=lead.industry or (company.industry if company else None),
                employee_count=employee_count_of(
                    lead.employee_count if lead.employee_count is not None else (company.employee_count if company else None),
                    str(lead.company_size.value if hasattr(lead.company_size, "value") else lead.company_size)
                    if lead.company_size else (str(company.size_range) if company and company.size_range else None),
                ),
                revenue=lead.revenue if lead.revenue is not None else (company.annual_revenue if company else None),
                country=lead.country or (company.country if company else None),
                job_title=title, seniority=seniority, department=department, technologies=technologies,
                email_status=lead.email_verification_status, custom_fields=dict(lead.custom_fields or {}),
                description=lead.description or (company.description if company else None), research=research,
            )
        contact: Contact = record  # type: ignore[assignment]
        return Subject(
            record_type="contact", record_id=contact.id,
            name=" ".join(p for p in (contact.first_name, contact.last_name) if p) or None,
            company_name=company.name if company else None,
            industry=company.industry if company else None,
            employee_count=employee_count_of(
                company.employee_count if company else None,
                str(company.size_range) if company and company.size_range else None,
            ),
            revenue=company.annual_revenue if company else None,
            country=contact.country or (company.country if company else None),
            job_title=title, seniority=seniority, department=department, technologies=technologies,
            email_status=contact.email_verification_status, custom_fields=dict(contact.metadata_ or {}),
            description=company.description if company else None, research=research,
        )

    # ─── Decision chain with cache ────────────────────────────────────────

    async def _cached(self, keys: dict[str, str]) -> dict[str, IcpDecision]:
        if not keys:
            return {}
        rows = await self.db.scalars(
            select(IcpDecision)
            .where(
                IcpDecision.organization_id == self.ctx.organization_id,
                IcpDecision.cache_key.in_(list(keys.values())),
                IcpDecision.error.is_(None),
                IcpDecision.answer.is_not(None),
                IcpDecision.created_at >= datetime.now(timezone.utc) - timedelta(days=CACHE_DAYS),
            )
            .order_by(IcpDecision.created_at.desc())
        )
        latest: dict[str, IcpDecision] = {}
        for row in rows:
            latest.setdefault(row.cache_key, row)
        return {qid: latest[key] for qid, key in keys.items() if key in latest}

    async def _call(self, name: str, state: str, questions: list[Question]) -> DecisionBatch:
        model = await self.ctx.model(name)
        attempts = len(RETRY_BACKOFF_SECONDS) + 1
        for attempt in range(attempts):
            try:
                return await model.decide(state, questions)
            except (DecisionTemporaryError, DecisionRateLimited):
                if attempt == attempts - 1:
                    raise
                await asyncio.sleep(RETRY_BACKOFF_SECONDS[attempt])
        raise AssertionError("unreachable")

    async def ask(
        self,
        *,
        purpose: str,
        state: str,
        questions: list[Question],
        extra: str = "",
        allow_calls: bool = True,
        profile_id: uuid.UUID | None = None,
        record_type: str | None = None,
        record_id: uuid.UUID | None = None,
    ) -> AskResult:
        result = AskResult()
        keys = {q.id: cache_key(purpose, q, extra, state) for q in questions}
        for qid, row in (await self._cached(keys)).items():
            probabilities = {k: float(v) for k, v in (row.probabilities or {}).items()}
            result.answers[qid] = (Answer(choice=row.answer or "", probabilities=probabilities), "cache")
        pending = [q for q in questions if q.id not in result.answers]
        if not pending:
            return result
        if not allow_calls:
            for q in pending:
                result.reasons[q.id] = "ai_off"
            return result
        if await self.ctx.over_budget():
            for q in pending:
                result.reasons[q.id] = "budget_reached"
            return result

        last_reason = "no_model"
        for name in self.ctx.order:
            if not pending:
                break
            if name in self.ctx.blocked:
                last_reason = f"{name}_blocked"
                continue
            try:
                batch = await self._call(name, state, pending)
            except DecisionError as exc:
                if exc.block:
                    self.ctx.blocked[name] = exc.message
                last_reason = "not_configured" if isinstance(exc, DecisionUnavailable) else f"{name}_error"
                if not isinstance(exc, DecisionUnavailable):
                    self.db.add(IcpDecision(
                        organization_id=self.ctx.organization_id, cache_key="error", purpose=purpose,
                        profile_id=profile_id, record_type=record_type, record_id=record_id,
                        model=name, error=exc.message[:500],
                    ))
                continue
            answered = [q for q in pending if q.id in batch.answers]
            share = len(answered) or 1
            for q in answered:
                answer = batch.answers[q.id]
                self.db.add(IcpDecision(
                    organization_id=self.ctx.organization_id, cache_key=keys[q.id], purpose=purpose,
                    profile_id=profile_id, criterion_id=q.id if purpose == "criterion" else None,
                    record_type=record_type, record_id=record_id, model=batch.model[:80],
                    answer=answer.choice, probabilities=answer.probabilities, latency_ms=batch.latency_ms,
                    input_tokens=batch.input_tokens // share, output_tokens=batch.output_tokens // share,
                    cost_usd=batch.cost_usd / share,
                ))
                result.answers[q.id] = (answer, name)
            if not answered and batch.cost_usd:
                self.db.add(IcpDecision(
                    organization_id=self.ctx.organization_id, cache_key="error", purpose=purpose,
                    profile_id=profile_id, record_type=record_type, record_id=record_id,
                    model=batch.model[:80], input_tokens=batch.input_tokens, cost_usd=batch.cost_usd,
                    error="No valid answers in response.",
                ))
            result.cost_usd += batch.cost_usd
            self.ctx.spent_now += batch.cost_usd
            result.models.add(batch.model)
            pending = [q for q in pending if q.id not in batch.answers]
            last_reason = f"{name}_invalid_answer"
        for q in pending:
            result.reasons[q.id] = last_reason
        await self.db.flush()
        return result

    # ─── Titles ───────────────────────────────────────────────────────────

    async def classify_title(self, record: Record, *, record_type: str, allow_ai: bool) -> dict:
        """Returns {"seniority": (value, source, confidence), "department": (...)}
        for values that could be determined. Rules first, then the decision model."""
        out: dict[str, tuple[str, str, float | None]] = {}
        title = record.job_title
        if not title:
            return out
        for name, fn in (("seniority", seniority_from_title), ("department", department_from_title)):
            value = fn(title)
            if value:
                out[name] = (value, "rule", None)
        missing = [n for n in ("seniority", "department") if n not in out]
        if not missing or not allow_ai:
            return out
        options = {"seniority": SENIORITY_LEVELS, "department": DEPARTMENTS}
        questions = [
            Question(id=n, instructions=f"Which {n} does the job title \"{title}\" indicate?", options=options[n])
            for n in missing
        ]
        asked = await self.ask(
            purpose="title", state=f"Job title: {title}", questions=questions,
            record_type=record_type, record_id=record.id,
        )
        for name, (answer, source) in asked.answers.items():
            confidence = answer.probabilities.get(answer.choice, 0.0)
            if confidence >= TITLE_MIN_CONFIDENCE:
                out[name] = (answer.choice, "jev" if source == "jev" else "llm" if source == "llm" else "cache",
                             confidence)
        return out

    # ─── Scoring ──────────────────────────────────────────────────────────

    async def score(self, record_type: str, record: Record, profile: IcpProfile, *, include_ai: bool) -> IcpScore:
        subject = await self.build_subject(record_type, record)
        criteria = list(profile.criteria or [])
        results: dict[str, CriterionResult] = {}
        for criterion in criteria:
            if criterion["type"] != "ai_question":
                results[criterion["id"]] = rule_result(criterion, subject)
        disqualified = any(r.must_have and r.result == "no_match" for r in results.values())

        ai_criteria = [c for c in criteria if c["type"] == "ai_question"]
        cost = 0.0
        models: set[str] = set()
        if ai_criteria:
            if disqualified:
                for c in ai_criteria:
                    results[c["id"]] = unknown_result(c, "must_have_failed", skipped=True)
            else:
                ideal = (profile.ideal_text or "").strip()
                questions = [
                    Question(
                        id=c["id"],
                        instructions=c["rule"]["question"] + (f"\n\nOur ideal customer: {ideal}" if ideal else ""),
                        options=AI_ANSWERS,
                    )
                    for c in ai_criteria
                ]
                asked = await self.ask(
                    purpose="criterion", state=subject.ai_state(), questions=questions, extra=ideal,
                    allow_calls=include_ai, profile_id=profile.id, record_type=record_type, record_id=record.id,
                )
                cost, models = asked.cost_usd, asked.models
                for c in ai_criteria:
                    if c["id"] in asked.answers:
                        answer, source = asked.answers[c["id"]]
                        results[c["id"]] = ai_result(c, answer.choice, answer.probabilities, source)
                    else:
                        results[c["id"]] = unknown_result(c, asked.reasons.get(c["id"], "unanswered"))

        ordered = [results[c["id"]] for c in criteria]
        outcome = aggregate(ordered, profile.bands)
        now = datetime.now(timezone.utc)

        row = await self.db.scalar(select(IcpScore).where(
            IcpScore.record_type == record_type, IcpScore.record_id == record.id, IcpScore.profile_id == profile.id,
        ))
        previous_band = row.band if row else None
        if row is None:
            row = IcpScore(
                organization_id=profile.organization_id, record_type=record_type, record_id=record.id,
                profile_id=profile.id, profile_version=profile.version, status=outcome.status, scored_at=now,
            )
            self.db.add(row)
        row.profile_version = profile.version
        row.score = outcome.score
        row.band = outcome.band
        row.coverage = outcome.coverage
        row.disqualified = outcome.disqualified
        row.status = outcome.status
        row.breakdown = [r.as_dict() for r in ordered]
        row.models_used = sorted(models) or None
        row.cost_usd = round(cost, 8)
        row.scored_at = now
        await self.db.flush()

        await self.refresh_primary(record_type, record)
        if record_type == "lead":
            self.db.add(LeadScore(
                lead_id=record.id, overall_score=outcome.score or 0.0, icp_score=outcome.score,
                fit_score=outcome.score, factors={
                    "profile_id": str(profile.id), "profile_name": profile.name, "band": outcome.band,
                    "coverage": outcome.coverage, "breakdown": row.breakdown,
                },
                reasoning=f"ICP '{profile.name}' v{profile.version}", scored_at=now,
                model_version=f"icp:v{profile.version}",
            ))
        # Timeline event when the band changes (lead or contact, ACT-04).
        if previous_band != outcome.band and outcome.band:
            await self.activities.record(
                organization_id=profile.organization_id, actor_id=None,
                lead_id=record.id if record_type == "lead" else None,
                contact_id=record.id if record_type == "contact" else None,
                activity_type=ActivityTypeEnum.ICP_SCORE_CALCULATED,
                summary=f"ICP '{profile.name}': {outcome.score:g} ({outcome.band})",
                metadata={"profile_id": str(profile.id), "score": outcome.score, "band": outcome.band},
            )
        await self.db.flush()
        return row

    async def refresh_primary(self, record_type: str, record: Record) -> None:
        rows = (await self.db.execute(
            select(IcpScore, IcpProfile.is_default)
            .join(IcpProfile, IcpProfile.id == IcpScore.profile_id)
            .where(
                IcpScore.record_type == record_type, IcpScore.record_id == record.id,
                IcpProfile.status == "active", IcpProfile.deleted_at.is_(None),
            )
        )).all()
        primary: IcpScore | None = None
        for score, is_default in rows:
            if is_default:
                primary = score
                break
        if primary is None:
            scored = [s for s, _ in rows if s.score is not None]
            primary = max(scored, key=lambda s: s.score, default=None) if scored else None
        record.icp_score = primary.score if primary else None
        record.icp_band = primary.band if primary else None
        record.icp_profile_id = primary.profile_id if primary else None
        if record_type == "lead":
            record.icp_match_score = (primary.score / 100) if primary and primary.score is not None else None  # type: ignore[union-attr]
