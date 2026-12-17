"""CRM Phase 3: enrichment, multiple ICP profiles and hybrid auto scoring
(prompts/phases/phase-03-enrichment-icp.md).

Unit: title rules, every criterion type, aggregation (weights, coverage,
must-have cap, bands), AI expected value, Jev and LLM response mapping.
API: several ICPs per org, choose ICPs per job, rules + AI questions through
Jev → LLM fallback with caching and budget, auto scoring on create/edit and
profile change, enrichment with provenance/precedence/conflicts, preview,
estimate, usage, jobs (cancel, retry, crash resume), permissions, tenancy.
The research LLM, website fetch and decision models are always faked."""

import json
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.crm.icp import EnrichmentResult, IcpDecision, IcpScore, IcpSettings
from app.models.crm.models import Company, Lead, LeadScore
from app.services.enrichment.service import EnrichmentService
from app.services.icp import engine as engine_module
from app.services.icp.decision.base import (
    DecisionAuthError,
    DecisionBadResponse,
    DecisionQuotaError,
    DecisionRateLimited,
    DecisionTemporaryError,
    Question,
)
from app.services.icp.decision.fake import FakeDecisionModel
from app.services.icp.decision.jev import map_jev_response
from app.services.icp.decision.llm import parse_llm_answers
from app.services.icp.scoring import (
    CriterionResult,
    Subject,
    aggregate,
    ai_result,
    evaluate_rule,
    normalize_criteria,
)
from app.services.icp.titles import department_from_title, seniority_from_title
from app.tests.ai_fakes import FakeChatModel
from app.tests.conftest import register_user, unique_email
from app.tests.test_rbac import _invite_and_accept

BANDS = {"A": 80, "B": 60, "C": 40}

RESEARCH_JSON = {
    "summary": "Acme builds data pipelines for mid-market finance teams.",
    "products_services": ["Pipeline platform"],
    "target_customers": "Mid-market finance teams",
    "business_model": "B2B SaaS",
    "technologies": ["Python", "Snowflake"],
    "industry": "SaaS",
    "employee_count_estimate": 120,
    "headquarters_country": "United States",
}


# ─── Unit ──────────────────────────────────────────────────────────────────────


def test_title_rules() -> None:
    assert (seniority_from_title("CTO"), department_from_title("CTO")) == ("c_level", "engineering")
    assert (seniority_from_title("VP Engineering"), department_from_title("VP Engineering")) == ("vp", "engineering")
    assert (seniority_from_title("Head of Growth"), department_from_title("Head of Growth")) == ("head", "marketing")
    assert seniority_from_title("Co-Founder & CEO") == "owner"
    assert seniority_from_title("Senior Account Executive") == "senior"
    assert seniority_from_title("Software Engineer") == "entry"
    assert seniority_from_title("Marketing Intern") == "intern"
    assert seniority_from_title("Barista") is None and seniority_from_title(None) is None


def _crit(kind: str, rule: dict, weight: float = 5, must_have: bool = False) -> dict:
    return normalize_criteria([{"type": kind, "rule": rule, "weight": weight, "must_have": must_have}])[0]


def _subject(**kw) -> Subject:
    return Subject(record_type="lead", record_id=uuid.uuid4(), **kw)


def test_rule_evaluation_per_type() -> None:
    s = _subject(industry="B2B SaaS", employee_count=120, revenue=5_000_000, country="USA", job_title="VP Sales",
                 seniority="vp", department="sales", technologies=["Salesforce", "AWS"], email_status="catch_all",
                 custom_fields={"plan": "pro", "seats": "40"})
    assert evaluate_rule(_crit("industry", {"values": ["saas"]}), s)[0] == "match"
    assert evaluate_rule(_crit("industry", {"mode": "none", "values": ["saas"]}), s)[0] == "no_match"
    assert evaluate_rule(_crit("company_size", {"min": 50, "max": 500}), s)[0] == "match"
    assert evaluate_rule(_crit("company_size", {"min": 140}), s)[0] == "partial"  # within 25 % below
    assert evaluate_rule(_crit("company_size", {"max": 50}), s)[0] == "no_match"
    assert evaluate_rule(_crit("revenue", {"min": 1_000_000}), s)[0] == "match"
    assert evaluate_rule(_crit("geography", {"values": ["United States", "UK"]}), s)[0] == "match"
    assert evaluate_rule(_crit("geography", {"mode": "none", "values": ["us"]}), s)[0] == "no_match"
    assert evaluate_rule(_crit("seniority", {"values": ["vp", "c_level"]}), s)[0] == "match"
    assert evaluate_rule(_crit("department", {"values": ["engineering"]}), s)[0] == "no_match"
    assert evaluate_rule(_crit("job_title", {"values": ["sales"]}), s)[0] == "match"
    assert evaluate_rule(_crit("job_title", {"mode": "none", "values": ["intern"]}), s)[0] == "match"
    assert evaluate_rule(_crit("technology", {"mode": "all", "values": ["salesforce", "hubspot"]}), s)[0] == "partial"
    assert evaluate_rule(_crit("technology", {"mode": "none", "values": ["aws"]}), s)[0] == "no_match"
    assert evaluate_rule(_crit("email_quality", {}), s)[0] == "partial"
    assert evaluate_rule(_crit("custom_field", {"key": "plan", "values": ["Pro"]}), s)[0] == "match"
    assert evaluate_rule(_crit("custom_field", {"key": "seats", "op": "range", "min": 10, "max": 50}), s)[0] == "match"
    empty = _subject()
    for kind, rule in (("industry", {"values": ["x"]}), ("company_size", {"min": 1}), ("seniority", {"values": ["vp"]}),
                       ("technology", {"values": ["x"]}), ("email_quality", {})):
        assert evaluate_rule(_crit(kind, rule), empty)[0] == "unknown", kind


def test_criteria_validation() -> None:
    with pytest.raises(Exception) as exc:
        normalize_criteria([{"type": "seniority", "rule": {"values": ["boss"]}}])
    assert "criteria.0" in str(exc.value.errors)  # type: ignore[attr-defined]
    with pytest.raises(Exception):
        normalize_criteria([{"type": "company_size", "rule": {"min": 10, "max": 5}}])
    with pytest.raises(Exception):
        normalize_criteria([{"type": "ai_question", "rule": {"question": "x"}}] * 6)
    with pytest.raises(Exception):
        normalize_criteria([{"type": "nope", "rule": {}}])
    ids = {c["id"] for c in normalize_criteria([{"type": "industry", "rule": {"values": ["a"]}}] * 2)}
    assert len(ids) == 2


def _r(result: str, weight: float, must: bool = False, kind: str = "industry") -> CriterionResult:
    value = {"match": 1.0, "partial": 0.5, "no_match": 0.0}.get(result)
    return CriterionResult("x", kind, "x", weight, must, result, value)


def test_aggregate_weights_coverage_must_have_and_bands() -> None:
    o = aggregate([_r("match", 8), _r("partial", 4), _r("no_match", 4), _r("unknown", 4)], BANDS)
    assert (o.score, o.coverage, o.band, o.status) == (62.5, 0.8, "B", "scored")
    o = aggregate([_r("match", 8), _r("no_match", 4, must=True)], BANDS)
    assert (o.score, o.band, o.disqualified) == (30.0, "D", True)
    o = aggregate([_r("match", 2), _r("unknown", 8)], BANDS)
    assert (o.status, o.band) == ("insufficient_data", None)
    o = aggregate([_r("match", 5), CriterionResult("q", "ai_question", "q", 5, False, "unknown")], BANDS)
    assert o.status == "partial"  # AI question not answered yet


def test_ai_expected_value_and_low_confidence() -> None:
    criterion = _crit("ai_question", {"question": "Do they sell B2B?"})
    r = ai_result(criterion, "strong", {"strong": 0.8, "partial": 0.2, "none": 0.0}, "jev")
    assert (r.value, r.result, r.low_confidence) == (0.9, "match", False)
    r = ai_result(criterion, "partial", {"strong": 0.4, "partial": 0.35, "none": 0.25}, "llm")
    assert r.low_confidence and r.result == "partial"


QUESTIONS = [Question(id="q1", instructions="B2B?", options={"strong": "", "partial": "", "none": ""})]


def test_jev_response_mapping() -> None:
    body = {"model": "jev-1.14.0", "usage": {"input_tokens": 1000000, "output_tokens": 5},
            "answers": {"q1": {"type": "choice", "choice": "strong", "confidence": 0.8,
                               "probabilities": {"strong": 0.8, "partial": 0.15, "none": 0.05}}}}
    batch = map_jev_response(200, body, QUESTIONS)
    assert batch.answers["q1"].choice == "strong" and batch.model == "jev:jev-1.14.0"
    assert batch.cost_usd == pytest.approx(0.042)
    bad = {"answers": {"q1": {"choice": "maybe", "probabilities": {}}}}
    assert map_jev_response(200, bad, QUESTIONS).missing == ["q1"]
    for status, error in ((401, DecisionAuthError), (402, DecisionQuotaError), (429, DecisionRateLimited),
                          (529, DecisionTemporaryError), (503, DecisionTemporaryError), (422, DecisionBadResponse)):
        with pytest.raises(error):
            map_jev_response(status, {"detail": "x"}, QUESTIONS)


def test_llm_answer_parsing() -> None:
    answers, missing = parse_llm_answers(
        '```json\n{"answers": {"q1": {"choice": "partial", "probabilities": {"strong": 0.2, "partial": 0.7, "none": 0.1}}}}\n```',
        QUESTIONS,
    )
    assert answers["q1"].choice == "partial" and not missing
    _, missing = parse_llm_answers('{"answers": {"q1": {"choice": "yes"}}}', QUESTIONS)
    assert missing == ["q1"]
    with pytest.raises(DecisionBadResponse):
        parse_llm_answers("not json", QUESTIONS)


# ─── API fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture
def env(monkeypatch):
    """Eager jobs, faked research LLM + website, faked Jev and LLM decision models."""
    settings = get_settings()
    monkeypatch.setattr(settings, "enrichment_execute_eagerly", True)
    monkeypatch.setattr(settings, "ai_execute_jobs_eagerly", True)
    research = {"json": dict(RESEARCH_JSON), "web": True}
    stub = FakeChatModel(responder=lambda _s, _u: json.dumps(research["json"]))
    monkeypatch.setattr("app.agents.base.get_chat_model", lambda *a, **k: stub)

    async def _fetch(self, company):
        if not research["web"] or not company.website:
            return "", "llm_knowledge_only"
        return "Acme homepage: data pipelines for finance teams.", "web_enriched"

    monkeypatch.setattr(
        "app.services.ai.company_research_service.CompanyResearchService._gather_source_material", _fetch
    )
    monkeypatch.setattr(engine_module, "RETRY_BACKOFF_SECONDS", ())
    models = {"jev": FakeDecisionModel("jev", cost_per_call=0.0001), "llm": FakeDecisionModel("llm", cost_per_call=0.002)}
    engine_module.DECISION_OVERRIDES.update(models)
    yield {"research": research, "stub": stub, **models}
    engine_module.DECISION_OVERRIDES.clear()


async def _profile(client: AsyncClient, name: str, criteria: list[dict], **extra) -> dict:
    response = await client.post("/api/v1/icp-profiles", json={"name": name, "criteria": criteria, **extra})
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _lead(client: AsyncClient, **fields) -> dict:
    payload = {"first_name": "Ada", "email": unique_email("lead"), **fields}
    response = await client.post("/api/v1/leads", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _get_lead(client: AsyncClient, lead_id: str) -> dict:
    return (await client.get(f"/api/v1/leads/{lead_id}")).json()["data"]


async def _scores(client: AsyncClient, lead_id: str) -> dict[str, dict]:
    response = await client.get(f"/api/v1/leads/{lead_id}/icp-scores")
    assert response.status_code == 200, response.text
    return {s["profile_name"]: s for s in response.json()["data"]}


async def _score(client: AsyncClient, ids: list[str], profile_ids: list[str], **options) -> dict:
    response = await client.post("/api/v1/leads/bulk/enrich",
                                 json={"ids": ids, "profile_ids": profile_ids, "mode": "score", **options})
    assert response.status_code == 202, response.text
    return response.json()["data"]


SAAS = [
    {"type": "industry", "rule": {"values": ["SaaS"]}, "weight": 8},
    {"type": "company_size", "rule": {"min": 50, "max": 500}, "weight": 6},
    {"type": "geography", "rule": {"values": ["United States", "United Kingdom"]}, "weight": 4},
    {"type": "seniority", "rule": {"values": ["c_level", "vp"]}, "weight": 8, "must_have": True},
]
AGENCY = [
    {"type": "industry", "rule": {"values": ["Agency", "Marketing"]}, "weight": 8},
    {"type": "geography", "rule": {"values": ["Germany", "France"]}, "weight": 6},
]


# ─── API: profiles and rule scoring ────────────────────────────────────────────


async def test_multiple_profiles_scores_per_profile_primary_and_filters(client: AsyncClient, env) -> None:
    await register_user(client)
    saas = await _profile(client, "Mid-market SaaS", SAAS)
    agency = await _profile(client, "EU agencies", AGENCY)
    assert saas["is_default"] and not agency["is_default"]

    fit = await _lead(client, industry="SaaS", employee_count=120, country="USA", job_title="VP Engineering")
    misfit = await _lead(client, industry="Retail", employee_count=5, country="Brazil", job_title="Intern")
    # Auto scoring on create already scored both against the default ICP (rules only).
    assert (await _get_lead(client, fit["id"]))["icp_score"] == 100.0

    job = await _score(client, [fit["id"], misfit["id"]], [saas["id"], agency["id"]])
    assert (job["status"], job["processed"]) == ("completed", 2)
    scores = await _scores(client, fit["id"])
    assert scores["Mid-market SaaS"]["score"] == 100.0 and scores["Mid-market SaaS"]["band"] == "A"
    assert scores["EU agencies"]["score"] == 0.0
    detail = await _get_lead(client, fit["id"])
    assert (detail["icp_score"], detail["icp_band"], detail["icp_profile_id"]) == (100.0, "A", saas["id"])
    assert detail["seniority"] == "vp" and detail["department"] == "engineering"

    bad = await _scores(client, misfit["id"])
    assert bad["Mid-market SaaS"]["disqualified"] and bad["Mid-market SaaS"]["score"] == 0.0

    listed = (await client.get("/api/v1/leads", params={"icp_band": ["A"]})).json()["data"]
    assert [lead["id"] for lead in listed] == [fit["id"]]
    by_profile = (await client.get("/api/v1/leads", params={"icp_profile_id": agency["id"], "icp_score_min": 1})).json()
    assert by_profile["meta"]["total"] == 0
    ordered = (await client.get("/api/v1/leads", params={"sort_by": "icp_score", "sort_desc": True})).json()["data"]
    assert ordered[0]["id"] == fit["id"]
    assert (await client.get("/api/v1/leads", params={"seniority": ["vp"]})).json()["meta"]["total"] == 1


async def test_profile_edit_bumps_version_and_rescore(client: AsyncClient, env) -> None:
    await register_user(client)
    profile = await _profile(client, "SaaS", SAAS)
    lead = await _lead(client, industry="SaaS", employee_count=120, country="Germany", job_title="CTO")
    assert (await _scores(client, lead["id"]))["SaaS"]["score"] == pytest.approx(84.6, abs=0.1)

    criteria = [*SAAS[:2], {"type": "geography", "rule": {"values": ["Germany"]}, "weight": 4}, SAAS[3]]
    saved = (await client.put(f"/api/v1/icp-profiles/{profile['id']}", json={"criteria": criteria})).json()["data"]
    assert saved["version_changed"] and saved["profile"]["version"] == 2 and saved["records_to_rescore"] == 1
    assert (await _scores(client, lead["id"]))["SaaS"]["stale"]

    response = await client.post(f"/api/v1/icp-profiles/{profile['id']}/rescore")
    assert response.status_code == 202 and response.json()["data"][0]["status"] == "completed"
    after = (await _scores(client, lead["id"]))["SaaS"]
    assert (after["score"], after["stale"], after["profile_version"]) == (100.0, False, 2)
    # Renaming only does not create a new version.
    renamed = (await client.put(f"/api/v1/icp-profiles/{profile['id']}", json={"name": "SaaS 2"})).json()["data"]
    assert not renamed["version_changed"]


async def test_auto_rescore_on_edit_and_history(client: AsyncClient, db: AsyncSession, env) -> None:
    await register_user(client)
    await _profile(client, "SaaS", SAAS)
    lead = await _lead(client, industry="Retail", employee_count=120, country="USA", job_title="CEO")
    assert (await _get_lead(client, lead["id"]))["icp_score"] == pytest.approx(69.2, abs=0.1)
    response = await client.patch(f"/api/v1/leads/{lead['id']}", json={"industry": "SaaS"})
    assert response.status_code == 200, response.text
    assert (await _get_lead(client, lead["id"]))["icp_score"] == 100.0
    history = await db.scalar(select(func.count()).select_from(LeadScore).where(LeadScore.lead_id == uuid.UUID(lead["id"])))
    assert history >= 2
    lead_row = await db.get(Lead, uuid.UUID(lead["id"]))
    await db.refresh(lead_row)
    assert lead_row.icp_match_score == 1.0
    # The edit is a person's value: provenance manual_verified.
    row = await db.scalar(select(EnrichmentResult).where(
        EnrichmentResult.record_id == lead_row.id, EnrichmentResult.field == "industry", EnrichmentResult.is_current.is_(True),
    ))
    assert row is not None and row.source_type == "manual_verified"


async def test_auto_score_off_and_preview_does_not_write(client: AsyncClient, db: AsyncSession, env) -> None:
    await register_user(client)
    assert (await client.put("/api/v1/icp/settings", json={"auto_score_new": False})).status_code == 200
    profile = await _profile(client, "SaaS", SAAS)
    lead = await _lead(client, industry="SaaS", employee_count=120, country="USA", job_title="CTO")
    assert (await _get_lead(client, lead["id"]))["icp_score"] is None

    draft = {"criteria": [{"type": "industry", "rule": {"values": ["SaaS"]}, "weight": 5}], "record_type": "lead"}
    response = await client.post(f"/api/v1/icp-profiles/preview?profile_id={profile['id']}", json=draft)
    assert response.status_code == 200, response.text
    row = response.json()["data"][0]
    assert (row["score"], row["saved_score"]) == (100.0, None)
    assert await db.scalar(select(func.count()).select_from(IcpScore)) == 0


# ─── API: AI questions (Jev → LLM) ─────────────────────────────────────────────


AI_PROFILE = [
    {"type": "industry", "rule": {"values": ["SaaS"]}, "weight": 5},
    {"type": "ai_question", "rule": {"question": "Do they sell to B2B finance teams?"}, "weight": 5},
]


async def test_ai_question_via_jev_cached_on_rescore(client: AsyncClient, db: AsyncSession, env) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE, ideal_text="Mid-market finance software buyers")
    env["jev"].script["*"] = {"strong": 0.8, "partial": 0.2, "none": 0.0}
    lead = await _lead(client, industry="SaaS", job_title="CFO")
    job = await _score(client, [lead["id"]], [profile["id"]])
    score = (await _scores(client, lead["id"]))["AI"]
    assert score["score"] == 95.0 and score["status"] == "scored"
    ai = score["breakdown"][1]
    assert (ai["source"], ai["result"], ai["confidence"]) == ("jev", "match", 0.8)
    assert len(env["jev"].calls) == 1 and not env["llm"].calls
    assert job["cost_usd"] == pytest.approx(0.0001)

    await _score(client, [lead["id"]], [profile["id"]])
    assert len(env["jev"].calls) == 1  # unchanged input → cached answer
    assert (await _scores(client, lead["id"]))["AI"]["breakdown"][1]["source"] == "cache"

    usage = (await client.get("/api/v1/icp/usage")).json()["data"]
    assert usage[0]["model"] == "jev" and usage[0]["answers"] == 1


async def test_jev_failure_falls_back_to_llm_and_blocks_jev(client: AsyncClient, env) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE)
    env["jev"].script["*"] = DecisionAuthError("Jev rejected the API key.")
    env["llm"].script["*"] = "partial"
    ids = [(await _lead(client, industry="SaaS", company_name=f"Co {i}"))["id"] for i in range(3)]
    job = await _score(client, ids, [profile["id"]])
    assert job["status"] == "completed" and "jev: Jev rejected" in job["error_message"]
    assert len(env["jev"].calls) == 1 and len(env["llm"].calls) == 3
    breakdown = (await _scores(client, ids[0]))["AI"]["breakdown"][1]
    assert (breakdown["source"], breakdown["result"]) == ("llm", "partial")


async def test_all_models_failing_leave_question_unknown(client: AsyncClient, env) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE)
    env["jev"].script["*"] = DecisionTemporaryError("overloaded")
    env["llm"].script["*"] = DecisionBadResponse("garbled")
    lead = await _lead(client, industry="SaaS")
    job = await _score(client, [lead["id"]], [profile["id"]])
    score = (await _scores(client, lead["id"]))["AI"]
    assert score["status"] == "partial" and score["breakdown"][1]["result"] == "unknown"
    assert score["breakdown"][1]["reason"] == "llm_error"
    assert job["status"] == "partial"


async def test_must_have_failure_skips_ai_and_llm_only_order(client: AsyncClient, env) -> None:
    await register_user(client)
    criteria = [{"type": "seniority", "rule": {"values": ["c_level"]}, "weight": 5, "must_have": True}, AI_PROFILE[1]]
    profile = await _profile(client, "Exec", criteria)
    lead = await _lead(client, job_title="Marketing Intern")
    await _score(client, [lead["id"]], [profile["id"]])
    score = (await _scores(client, lead["id"]))["Exec"]
    assert score["disqualified"] and score["breakdown"][1]["result"] == "skipped"
    assert not env["jev"].calls and not env["llm"].calls

    assert (await client.put("/api/v1/icp/settings", json={"model_order": "llm_only"})).status_code == 200
    env["llm"].script["*"] = "strong"
    ceo = await _lead(client, job_title="CEO")
    await _score(client, [ceo["id"]], [profile["id"]])
    assert not env["jev"].calls and len(env["llm"].calls) == 1


async def test_budget_reached_stops_ai_calls(client: AsyncClient, env) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE)
    assert (await client.put("/api/v1/icp/settings", json={"monthly_budget_usd": 0.00015})).status_code == 200
    env["jev"].script["*"] = "strong"
    ids = [(await _lead(client, industry="SaaS", company_name=f"B{i}"))["id"] for i in range(3)]
    await _score(client, ids, [profile["id"]])
    assert len(env["jev"].calls) == 2  # 0.0001 + 0.0001 crosses 0.00015, third is refused
    reasons = [(await _scores(client, i))["AI"]["breakdown"][1]["reason"] for i in ids]
    assert reasons[2] == "budget_reached"


async def test_include_ai_false_scores_rules_only(client: AsyncClient, env) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE)
    lead = await _lead(client, industry="SaaS")
    await _score(client, [lead["id"]], [profile["id"]], include_ai=False)
    score = (await _scores(client, lead["id"]))["AI"]
    assert score["breakdown"][1]["reason"] == "ai_off" and score["status"] == "partial"
    assert not env["jev"].calls


# ─── API: enrichment ───────────────────────────────────────────────────────────


async def test_enrich_creates_company_research_provenance_and_scores(client: AsyncClient, db: AsyncSession, env) -> None:
    await register_user(client)
    profile = await _profile(client, "SaaS", SAAS)
    lead = await _lead(client, company_name="Acme", website="https://acme.example.com", job_title="VP Finance")
    response = await client.post(f"/api/v1/leads/{lead['id']}/enrich", json={"profile_ids": [profile["id"]]})
    assert response.status_code == 202, response.text
    job = response.json()["data"]
    assert job["status"] == "completed", job

    detail = await _get_lead(client, lead["id"])
    assert (detail["industry"], detail["employee_count"], detail["country"]) == ("SaaS", 120, "United States")
    assert detail["enrichment_status"] == "completed" and detail["icp_score"] == 100.0

    view = (await client.get(f"/api/v1/leads/{lead['id']}/enrichment")).json()["data"]
    company_fields = {f["field"]: f for f in view["company_fields"]}
    assert company_fields["industry"]["source_type"] == "ai_inferred"
    assert company_fields["industry"]["source_url"] == "https://acme.example.com"
    lead_fields = {f["field"]: f for f in view["fields"]}
    assert lead_fields["seniority"]["source_type"] == "rule"
    assert view["research"]["label"] == "ai_inferred" and view["sources"][0]["kind"] == "website"

    company = await db.scalar(select(Company).where(Company.id == uuid.UUID(view["company_id"])))
    assert company.domain == "acme.example.com" and company.technologies == ["Python", "Snowflake"]

    # Second enrichment reuses fresh research: no new research LLM call.
    calls = len(env["stub"].calls)
    await client.post(f"/api/v1/leads/{lead['id']}/enrich", json={"profile_ids": [profile["id"]]})
    assert len(env["stub"].calls) == calls


async def test_manual_values_win_and_open_conflict(client: AsyncClient, db: AsyncSession, env) -> None:
    await register_user(client)
    company = (await client.post("/api/v1/companies", json={
        "name": "Acme", "website": "https://acme.example.com", "industry": "Fintech",
    })).json()["data"]
    lead = await _lead(client, company_name="Acme", website="https://acme.example.com")
    response = await client.post(f"/api/v1/leads/{lead['id']}/enrich", json={})
    assert response.json()["data"]["status"] == "completed"
    row = await db.get(Company, uuid.UUID(company["id"]))
    await db.refresh(row)
    assert row.industry == "Fintech" and row.employee_count == 120  # empty field filled, typed value kept

    conflicts = (await client.get("/api/v1/enrichment/conflicts")).json()["data"]
    assert [(c["field"], c["current_value"], c["incoming_value"]) for c in conflicts] == [("industry", "Fintech", "SaaS")]
    resolved = await client.put(f"/api/v1/enrichment/conflicts/{conflicts[0]['id']}", json={"action": "accept"})
    assert resolved.status_code == 200 and resolved.json()["data"]["status"] == "accepted"
    await db.refresh(row)
    assert row.industry == "SaaS"
    again = await client.put(f"/api/v1/enrichment/conflicts/{conflicts[0]['id']}", json={"action": "reject"})
    assert again.status_code == 409

    # Re-enriching does not reopen a conflict a person already decided.
    await client.post(f"/api/v1/leads/{lead['id']}/enrich", json={"force_research": True})
    assert (await client.get("/api/v1/enrichment/conflicts")).json()["data"] == []


async def test_website_unavailable_is_partial_and_retry_only_partial(client: AsyncClient, env) -> None:
    await register_user(client)
    env["research"]["web"] = False
    good = await _lead(client, job_title="CEO")  # no company → title only → partial
    other = await _lead(client, company_name="Blocked", website="https://blocked.example.com", job_title="CTO")
    job = (await client.post("/api/v1/leads/bulk/enrich", json={"ids": [good["id"], other["id"]]})).json()["data"]
    assert job["status"] == "partial" and job["counts"] == {"partial": 2}
    results = (await client.get(f"/api/v1/enrichment/jobs/{job['id']}/results")).json()["data"]
    assert "website_unavailable" in results[1]["detail"]["problems"]

    env["research"]["web"] = True
    retry = await client.post(f"/api/v1/enrichment/jobs/{job['id']}/retry")
    assert retry.status_code == 202 and retry.json()["data"]["total"] == 2
    assert retry.json()["data"]["retry_of_job_id"] == job["id"]
    assert (await client.post(f"/api/v1/enrichment/jobs/{job['id']}/cancel")).status_code == 409


async def test_estimate(client: AsyncClient, env) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE)
    ids = [(await _lead(client, company_name=f"E{i}", industry="SaaS"))["id"] for i in range(3)]
    response = await client.post("/api/v1/enrichment/estimate", json={
        "target_type": "lead", "ids": ids, "profile_ids": [profile["id"]], "mode": "enrich",
    })
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert (data["records"], data["research_calls"], data["ai_questions"]) == (3, 3, 3)
    assert data["cost"]["scoring_jev_usd"] > 0 and data["jev_configured"] is True


async def test_crash_mid_job_resumes_without_repeating_done_records(client: AsyncClient, db: AsyncSession, env, monkeypatch) -> None:
    await register_user(client)
    profile = await _profile(client, "AI", AI_PROFILE)
    env["jev"].script["*"] = "strong"
    ids = [(await _lead(client, industry="SaaS", company_name=f"C{i}"))["id"] for i in range(3)]
    env["jev"].calls.clear()
    monkeypatch.setattr(EnrichmentService, "dispatch", lambda self, job: _noop())
    job = (await _score(client, ids, [profile["id"]]))
    assert job["status"] == "queued"

    class WorkerKilled(BaseException):
        pass

    original = engine_module.ScoringEngine.score
    seen = {"n": 0}

    async def flaky(self, record_type, record, prof, *, include_ai):
        seen["n"] += 1
        if seen["n"] == 2:
            raise WorkerKilled()
        return await original(self, record_type, record, prof, include_ai=include_ai)

    monkeypatch.setattr(engine_module.ScoringEngine, "score", flaky)
    with pytest.raises(WorkerKilled):
        await EnrichmentService(db).process(uuid.UUID(job["id"]))
    await db.rollback()
    monkeypatch.setattr(engine_module.ScoringEngine, "score", original)
    # The worker died; a new delivery after the heartbeat goes stale resumes.
    from datetime import datetime, timedelta, timezone

    from app.models.crm.icp import EnrichmentJob

    row = await db.get(EnrichmentJob, uuid.UUID(job["id"]))
    row.heartbeat_at = datetime.now(timezone.utc) - timedelta(minutes=10)
    await db.commit()
    await EnrichmentService(db).process(uuid.UUID(job["id"]))
    done = (await client.get(f"/api/v1/enrichment/jobs/{job['id']}")).json()["data"]
    assert (done["status"], done["processed"]) == ("completed", 3)
    assert len(env["jev"].calls) == 3  # first record was not asked twice


async def _noop() -> None:
    return None


# ─── API: settings, permissions, tenancy ───────────────────────────────────────


async def test_jev_key_encrypted_never_returned(client: AsyncClient, db: AsyncSession, env) -> None:
    body = await register_user(client)
    engine_module.DECISION_OVERRIDES.clear()  # real configured-ness
    response = await client.put("/api/v1/icp/settings", json={"jev_api_key": "ts-secret-123"})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["jev_configured"] and data["jev_key_source"] == "organization"
    assert "ts-secret-123" not in response.text
    row = await db.scalar(select(IcpSettings).where(IcpSettings.organization_id == uuid.UUID(body["data"]["organization_id"])))
    assert row.jev_api_key_encrypted and "ts-secret-123" not in row.jev_api_key_encrypted
    cleared = (await client.put("/api/v1/icp/settings", json={"jev_api_key": ""})).json()["data"]
    assert not cleared["jev_configured"]


async def test_permissions_and_tenant_isolation(client: AsyncClient, db: AsyncSession, env) -> None:
    body = await register_user(client)
    org_id = body["data"]["organization_id"]
    profile = await _profile(client, "SaaS", SAAS)
    lead = await _lead(client, industry="SaaS")
    other = await _lead(client, industry="SaaS")

    sales = await _invite_and_accept(client, db, owner_organization_id=org_id, role_name="sales")
    assert (await sales.get("/api/v1/icp-profiles")).status_code == 200
    assert (await sales.post("/api/v1/icp-profiles", json={"name": "x"})).status_code == 403
    assert (await sales.put("/api/v1/icp/settings", json={"ai_on_new": True})).status_code == 403
    single = await sales.post(f"/api/v1/leads/{lead['id']}/enrich", json={"mode": "score"})
    assert single.status_code == 202, single.text
    bulk = await sales.post("/api/v1/leads/bulk/enrich", json={"ids": [lead["id"], other["id"]], "mode": "score"})
    assert bulk.status_code == 403
    await sales.aclose()

    stranger = AsyncClient(transport=client._transport, base_url="http://test")
    await register_user(stranger)
    assert (await stranger.get(f"/api/v1/icp-profiles/{profile['id']}")).status_code == 404
    assert (await stranger.post("/api/v1/leads/bulk/enrich", json={"ids": [lead["id"]], "mode": "score"})).status_code in (404, 422)
    assert (await stranger.get(f"/api/v1/leads/{lead['id']}/icp-scores")).json()["data"] == []
    await stranger.aclose()


async def test_seniority_picked_on_create_beats_title_rules(client: AsyncClient, db: AsyncSession, env) -> None:
    await register_user(client)
    picked = await client.post("/api/v1/leads", json={
        "first_name": "Pia", "email": unique_email(), "job_title": "Software Engineer", "seniority": "director",
    })
    assert picked.status_code == 201, picked.text
    assert picked.json()["data"]["seniority"] == "director"
    row = await db.scalar(select(EnrichmentResult).where(
        EnrichmentResult.record_id == uuid.UUID(picked.json()["data"]["id"]), EnrichmentResult.field == "seniority",
    ))
    assert row is not None and row.source_type == "manual_verified"

    derived = await client.post("/api/v1/leads", json={"first_name": "Rex", "email": unique_email(), "job_title": "CTO"})
    assert derived.json()["data"]["seniority"] == "c_level"
