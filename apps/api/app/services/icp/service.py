"""ICP profiles, scoring settings, preview, estimate and usage."""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import ConflictError, NotFoundError, ValidationError
from app.models.ai.models import AIJob, CompanyResearch
from app.models.crm.icp import IcpDecision, IcpProfile, IcpScore, IcpSettings
from app.models.crm.models import Contact, Lead
from app.models.enums import AIAgentTypeEnum, LLMProviderEnum
from app.models.identity.models import User
from app.repositories.ai_agent_repository import AIAgentRepository
from app.security.crypto import encrypt_secret
from app.services.ai.pricing import compute_cost_usd
from app.services.icp.decision.base import DecisionError
from app.services.icp.decision.jev import JEV_INPUT_USD_PER_MTOK, JevModel, test_connection
from app.services.icp.engine import DECISION_OVERRIDES, DecisionContext, ScoringEngine, month_start
from app.services.icp.scoring import normalize_bands, normalize_criteria

TOKENS_PER_AI_QUESTION = 1500
OUTPUT_TOKENS_PER_AI_QUESTION = 60
DEFAULT_RESEARCH_COST_USD = 0.005
PREVIEW_LIMIT = 20
RECORD_MODELS = {"lead": Lead, "contact": Contact}


class IcpService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    # ─── Settings ────────────────────────────────────────────────────────

    async def get_settings(self, organization_id: uuid.UUID) -> IcpSettings:
        row = await self.db.scalar(select(IcpSettings).where(IcpSettings.organization_id == organization_id))
        if row is None:
            row = IcpSettings(organization_id=organization_id)
            self.db.add(row)
            await self.db.flush()
            await self.db.refresh(row)
        return row

    async def update_settings(self, organization_id: uuid.UUID, changes: dict[str, Any]) -> IcpSettings:
        row = await self.get_settings(organization_id)
        if "model_order" in changes and changes["model_order"] not in ("jev_then_llm", "llm_only", "jev_only"):
            raise ValidationError(errors={"model_order": ["Must be jev_then_llm, llm_only or jev_only."]})
        if "jev_base_url" in changes and changes["jev_base_url"] and not str(changes["jev_base_url"]).startswith(("http://", "https://")):
            raise ValidationError(errors={"jev_base_url": ["Must start with http:// or https://"]})
        if "jev_api_key" in changes:
            key = (changes.pop("jev_api_key") or "").strip()
            row.jev_api_key_encrypted = encrypt_secret(key) if key else None
            row.jev_last_test_at = row.jev_last_test_ok = row.jev_last_test_error = None
        if changes.pop("clear_monthly_budget", False):
            row.monthly_budget_usd = None
            changes.pop("monthly_budget_usd", None)
        for key in ("auto_score_new", "ai_on_new", "model_order", "monthly_budget_usd", "jev_base_url", "jev_model"):
            if key in changes and changes[key] is not None:
                setattr(row, key, changes[key])
        await self.db.flush()
        return row

    def jev_configured(self, row: IcpSettings) -> bool:
        return bool(row.jev_api_key_encrypted or get_settings().jev_api_key or "jev" in DECISION_OVERRIDES)

    def jev_key_source(self, row: IcpSettings) -> str | None:
        if row.jev_api_key_encrypted:
            return "organization"
        if get_settings().jev_api_key:
            return "environment"
        return None

    async def test_jev(self, organization_id: uuid.UUID) -> IcpSettings:
        row = await self.get_settings(organization_id)
        now = datetime.now(timezone.utc)
        async with DecisionContext(self.db, organization_id, row) as ctx:
            try:
                model = await ctx.model("jev")
                if isinstance(model, JevModel):
                    await test_connection(model)
                else:
                    from app.services.icp.decision.base import Question

                    await model.decide("Hello", [Question(id="ping", instructions="Greeting?", options={"yes": "", "no": ""})])
                row.jev_last_test_ok, row.jev_last_test_error = True, None
            except DecisionError as exc:
                row.jev_last_test_ok, row.jev_last_test_error = False, exc.message[:500]
            except httpx.HTTPError as exc:  # pragma: no cover - mapped inside the adapter
                row.jev_last_test_ok, row.jev_last_test_error = False, type(exc).__name__
        row.jev_last_test_at = now
        await self.db.flush()
        return row

    async def llm_model_label(self, organization_id: uuid.UUID) -> str:
        agent = await AIAgentRepository(self.db).get_by_type(organization_id, AIAgentTypeEnum.ICP_SCORING.value)
        settings = get_settings()
        if agent is not None:
            return f"{agent.provider.value if hasattr(agent.provider, 'value') else agent.provider}/{agent.model_name}"
        return f"{settings.ai_default_provider}/{settings.ai_default_model} (platform default)"

    # ─── Profiles ────────────────────────────────────────────────────────

    async def list_profiles(self, organization_id: uuid.UUID, *, include_archived: bool = False) -> list[IcpProfile]:
        query = select(IcpProfile).where(IcpProfile.organization_id == organization_id, IcpProfile.deleted_at.is_(None))
        if not include_archived:
            query = query.where(IcpProfile.status == "active")
        rows = await self.db.scalars(query.order_by(IcpProfile.is_default.desc(), IcpProfile.created_at))
        return list(rows)

    async def require_profile(self, organization_id: uuid.UUID, profile_id: uuid.UUID) -> IcpProfile:
        profile = await self.db.scalar(select(IcpProfile).where(
            IcpProfile.id == profile_id, IcpProfile.organization_id == organization_id, IcpProfile.deleted_at.is_(None),
        ))
        if profile is None:
            raise NotFoundError("ICP profile not found.")
        return profile

    async def default_profile(self, organization_id: uuid.UUID) -> IcpProfile | None:
        return await self.db.scalar(select(IcpProfile).where(
            IcpProfile.organization_id == organization_id, IcpProfile.is_default.is_(True),
            IcpProfile.status == "active", IcpProfile.deleted_at.is_(None),
        ))

    async def _unset_default(self, organization_id: uuid.UUID, keep: uuid.UUID | None = None) -> None:
        for profile in await self.list_profiles(organization_id):
            if profile.is_default and profile.id != keep:
                profile.is_default = False
        await self.db.flush()

    async def _check_name(self, organization_id: uuid.UUID, name: str, exclude: uuid.UUID | None = None) -> str:
        cleaned = (name or "").strip()
        if not cleaned:
            raise ValidationError(errors={"name": ["A name is required."]})
        for profile in await self.list_profiles(organization_id, include_archived=True):
            if profile.name.lower() == cleaned.lower() and profile.id != exclude:
                raise ConflictError("An ICP profile with this name already exists.", errors={"name": ["Already in use."]})
        return cleaned[:120]

    async def create_profile(self, organization_id: uuid.UUID, data: dict, actor: User) -> IcpProfile:
        name = await self._check_name(organization_id, data.get("name", ""))
        profile = IcpProfile(
            organization_id=organization_id, name=name, description=data.get("description"),
            ideal_text=(data.get("ideal_text") or None), criteria=normalize_criteria(data.get("criteria") or []),
            bands=normalize_bands(data.get("bands") or {"A": 80, "B": 60, "C": 40}), version=1,
            created_by=actor.id, status="active",
        )
        existing_default = await self.default_profile(organization_id)
        make_default = bool(data.get("is_default")) or existing_default is None
        if make_default and existing_default is not None:
            await self._unset_default(organization_id)
        profile.is_default = make_default
        self.db.add(profile)
        await self.db.flush()
        return profile

    async def update_profile(self, profile: IcpProfile, data: dict) -> tuple[IcpProfile, bool]:
        """Returns (profile, version_changed)."""
        changed = False
        if "name" in data and data["name"] is not None:
            profile.name = await self._check_name(profile.organization_id, data["name"], exclude=profile.id)
        if "description" in data:
            profile.description = data["description"]
        if "ideal_text" in data and (data["ideal_text"] or None) != profile.ideal_text:
            profile.ideal_text = data["ideal_text"] or None
            changed = True
        if "criteria" in data and data["criteria"] is not None:
            criteria = normalize_criteria(data["criteria"])
            if criteria != profile.criteria:
                profile.criteria = criteria
                changed = True
        if "bands" in data and data["bands"] is not None:
            bands = normalize_bands(data["bands"])
            if bands != profile.bands:
                profile.bands = bands
                changed = True
        if data.get("is_default") is True and not profile.is_default:
            if profile.status != "active":
                raise ValidationError("An archived profile cannot be the default.")
            await self._unset_default(profile.organization_id, keep=profile.id)
            profile.is_default = True
        if changed:
            profile.version += 1
        await self.db.flush()
        return profile, changed

    async def archive_profile(self, profile: IcpProfile) -> IcpProfile:
        was_default = profile.is_default
        profile.status = "archived"
        profile.is_default = False
        await self.db.flush()
        if was_default:
            remaining = await self.list_profiles(profile.organization_id)
            if remaining:
                remaining[0].is_default = True
        await self.db.flush()
        return profile

    async def restore_profile(self, profile: IcpProfile) -> IcpProfile:
        profile.status = "active"
        if await self.default_profile(profile.organization_id) is None:
            profile.is_default = True
        await self.db.flush()
        return profile

    async def profile_stats(self, organization_id: uuid.UUID) -> dict[uuid.UUID, dict]:
        rows = await self.db.execute(
            select(IcpScore.profile_id, func.count(), func.avg(IcpScore.score))
            .where(IcpScore.organization_id == organization_id)
            .group_by(IcpScore.profile_id)
        )
        return {pid: {"scored": count, "average": round(avg, 1) if avg is not None else None} for pid, count, avg in rows}

    # ─── Preview (no writes) ─────────────────────────────────────────────

    async def preview(
        self, organization_id: uuid.UUID, draft: dict, *, record_type: str, record_ids: list[uuid.UUID] | None,
        saved: IcpProfile | None = None,
    ) -> list[dict]:
        """Scores up to 20 records with an unsaved draft. Rules + cached AI
        answers only, no AI calls, nothing stored."""
        model = RECORD_MODELS[record_type]
        query = select(model).where(model.organization_id == organization_id, model.deleted_at.is_(None))
        if record_ids:
            query = query.where(model.id.in_(record_ids[:PREVIEW_LIMIT]))
        else:
            query = query.order_by(model.created_at.desc())
        records = list(await self.db.scalars(query.limit(PREVIEW_LIMIT)))
        temp = IcpProfile(
            id=saved.id if saved else uuid.uuid4(), organization_id=organization_id, name=draft.get("name") or "Draft",
            ideal_text=draft.get("ideal_text") or None, criteria=normalize_criteria(draft.get("criteria") or []),
            bands=normalize_bands(draft.get("bands") or {"A": 80, "B": 60, "C": 40}), version=0,
        )
        settings_row = await self.get_settings(organization_id)
        out: list[dict] = []
        # Nothing below writes: rules + cache lookups only.
        async with DecisionContext(self.db, organization_id, settings_row) as ctx:
            engine = ScoringEngine(self.db, ctx)
            saved_scores = {}
            if saved is not None:
                saved_scores = {
                    s.record_id: s.score for s in await self.db.scalars(select(IcpScore).where(
                        IcpScore.profile_id == saved.id, IcpScore.record_id.in_([r.id for r in records]),
                    ))
                }
            for record in records:
                subject = await engine.build_subject(record_type, record)
                results = await _preview_results(engine, temp, subject, record_type, record)
                from app.services.icp.scoring import aggregate

                outcome = aggregate(results, temp.bands)
                out.append({
                    "record_id": str(record.id), "name": subject.name, "company_name": subject.company_name,
                    "score": outcome.score, "band": outcome.band, "coverage": outcome.coverage,
                    "disqualified": outcome.disqualified, "status": outcome.status,
                    "saved_score": saved_scores.get(record.id), "breakdown": [r.as_dict() for r in results],
                })
        return out

    # ─── Estimate ────────────────────────────────────────────────────────

    async def estimate(
        self, organization_id: uuid.UUID, *, target_type: str, ids: list[uuid.UUID], profile_ids: list[uuid.UUID],
        mode: str, include_ai: bool, force_research: bool,
    ) -> dict:
        model = RECORD_MODELS[target_type]
        records = list(await self.db.scalars(select(model).where(
            model.organization_id == organization_id, model.id.in_(ids), model.deleted_at.is_(None),
        )))
        profiles = [await self.require_profile(organization_id, pid) for pid in profile_ids]
        company_ids = {r.company_id for r in records if r.company_id}
        without_company = sum(1 for r in records if not r.company_id)

        research_calls = fresh = 0
        if mode == "enrich":
            staleness = timedelta(days=get_settings().research_staleness_days)
            if company_ids and not force_research:
                fresh = await self.db.scalar(select(func.count()).select_from(CompanyResearch).where(
                    CompanyResearch.company_id.in_(company_ids),
                    CompanyResearch.researched_at >= datetime.now(timezone.utc) - staleness,
                )) or 0
            research_calls = len(company_ids) - fresh + without_company

        ai_per_record = sum(sum(1 for c in p.criteria if c["type"] == "ai_question") for p in profiles)
        ai_questions = ai_per_record * len(records) if include_ai else 0
        likely_cached = 0
        if include_ai and ai_questions and mode == "score" and records:
            for profile in profiles:
                rows = await self.db.scalars(select(IcpScore).where(
                    IcpScore.profile_id == profile.id, IcpScore.profile_version == profile.version,
                    IcpScore.record_id.in_([r.id for r in records]),
                ))
                for row in rows:
                    likely_cached += sum(1 for b in row.breakdown if b.get("type") == "ai_question" and b.get("value") is not None)
        to_ask = max(ai_questions - likely_cached, 0)

        avg_research = await self.db.scalar(select(func.avg(AIJob.cost_usd)).where(
            AIJob.organization_id == organization_id, AIJob.job_type == "research_company",
            AIJob.cost_usd.is_not(None), AIJob.created_at >= datetime.now(timezone.utc) - timedelta(days=90),
        ))
        research_unit = float(avg_research) if avg_research else DEFAULT_RESEARCH_COST_USD
        jev_unit = TOKENS_PER_AI_QUESTION / 1_000_000 * JEV_INPUT_USD_PER_MTOK
        llm_unit = await self._llm_unit_cost(organization_id)

        settings_row = await self.get_settings(organization_id)
        spent = float(await self.db.scalar(select(func.coalesce(func.sum(IcpDecision.cost_usd), 0.0)).where(
            IcpDecision.organization_id == organization_id, IcpDecision.created_at >= month_start(),
        )) or 0.0)
        return {
            "records": len(records),
            "companies": len(company_ids),
            "records_without_company": without_company,
            "fresh_research": fresh,
            "research_calls": research_calls,
            "ai_questions": ai_questions,
            "ai_questions_cached": min(likely_cached, ai_questions),
            "ai_questions_to_ask": to_ask,
            "cost": {
                "research_usd": round(research_calls * research_unit, 4),
                "scoring_jev_usd": round(to_ask * jev_unit, 6),
                "scoring_llm_usd": round(to_ask * llm_unit, 6),
            },
            "jev_configured": self.jev_configured(settings_row),
            "model_order": settings_row.model_order,
            "monthly_budget_usd": settings_row.monthly_budget_usd,
            "spent_this_month_usd": round(spent, 6),
        }

    async def _llm_unit_cost(self, organization_id: uuid.UUID) -> float:
        agent = await AIAgentRepository(self.db).get_by_type(organization_id, AIAgentTypeEnum.ICP_SCORING.value)
        settings = get_settings()
        provider = agent.provider if agent else LLMProviderEnum(settings.ai_default_provider)
        model_name = agent.model_name if agent else settings.ai_default_model
        return compute_cost_usd(provider, model_name, TOKENS_PER_AI_QUESTION, OUTPUT_TOKENS_PER_AI_QUESTION)

    # ─── Usage ───────────────────────────────────────────────────────────

    async def usage(self, organization_id: uuid.UUID, *, months: int = 6) -> list[dict]:
        since = month_start() - timedelta(days=31 * (months - 1))
        month = func.date_trunc("month", IcpDecision.created_at)
        family = func.split_part(IcpDecision.model, ":", 1)
        rows = await self.db.execute(
            select(
                month, family, func.count(), func.count(IcpDecision.error),
                func.coalesce(func.sum(IcpDecision.input_tokens), 0), func.coalesce(func.sum(IcpDecision.cost_usd), 0.0),
            )
            .where(IcpDecision.organization_id == organization_id, IcpDecision.created_at >= since)
            .group_by(month, family)
            .order_by(month.desc(), family)
        )
        return [
            {"month": m.strftime("%Y-%m"), "model": fam, "answers": total - errors, "errors": errors,
             "input_tokens": int(tokens), "cost_usd": round(float(cost), 6)}
            for m, fam, total, errors, tokens, cost in rows
        ]

    # ─── Scores ──────────────────────────────────────────────────────────

    async def scores_for(self, organization_id: uuid.UUID, record_type: str, record_id: uuid.UUID) -> list[tuple[IcpScore, IcpProfile]]:
        rows = await self.db.execute(
            select(IcpScore, IcpProfile)
            .join(IcpProfile, IcpProfile.id == IcpScore.profile_id)
            .where(
                IcpScore.organization_id == organization_id, IcpScore.record_type == record_type,
                IcpScore.record_id == record_id, IcpProfile.deleted_at.is_(None),
            )
            .order_by(IcpProfile.is_default.desc(), IcpScore.score.desc().nulls_last())
        )
        return [(s, p) for s, p in rows.all()]


async def _preview_results(engine: ScoringEngine, profile: IcpProfile, subject, record_type: str, record) -> list:
    from app.services.icp.decision.base import Question
    from app.services.icp.scoring import AI_ANSWERS, ai_result, rule_result, unknown_result

    results = []
    rules = {c["id"]: rule_result(c, subject) for c in profile.criteria if c["type"] != "ai_question"}
    disqualified = any(r.must_have and r.result == "no_match" for r in rules.values())
    ideal = (profile.ideal_text or "").strip()
    ai = [c for c in profile.criteria if c["type"] == "ai_question"]
    asked = None
    if ai and not disqualified:
        questions = [
            Question(id=c["id"], instructions=c["rule"]["question"] + (f"\n\nOur ideal customer: {ideal}" if ideal else ""),
                     options=AI_ANSWERS)
            for c in ai
        ]
        asked = await engine.ask(purpose="criterion", state=subject.ai_state(), questions=questions, extra=ideal,
                                 allow_calls=False)
    for criterion in profile.criteria:
        if criterion["type"] != "ai_question":
            results.append(rules[criterion["id"]])
        elif disqualified:
            results.append(unknown_result(criterion, "must_have_failed", skipped=True))
        elif asked and criterion["id"] in asked.answers:
            answer, source = asked.answers[criterion["id"]]
            results.append(ai_result(criterion, answer.choice, answer.probabilities, source))
        else:
            results.append(unknown_result(criterion, "not_asked_in_preview"))
    return results
