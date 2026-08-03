"""
Billing -> Plan Enforcement (Usage Limits & Feature Gating) tests.

Covers `EntitlementService` directly (limit/feature resolution, the
`ai_emails_per_day` atomic reserve/release under concurrency) and the route
wiring (`require_plan_limit`/`require_plan_feature` actually attached to the
routes prompt 17 lists) via HTTP. The AI-emails-per-day send-time wiring into
`EmailSendingService` is exercised once end-to-end through the real
research -> generate -> approve -> send pipeline (eager mode, LLM/SMTP
stubbed) to prove the reserve/release calls are actually wired in, not just
correct in isolation.
"""

import asyncio
import json
import re
import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient
from redis.asyncio import Redis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.exceptions.errors import PlanLimitExceededError
from app.models.ai.models import AIOutput
from app.models.identity.models import Role
from app.models.remaining_domains import Plan, PlanFeature, Subscription
from app.services.billing.entitlement_service import EntitlementService
from app.services.billing.usage_counters import _ai_email_key
from app.tests.ai_fakes import FakeChatModel
from app.tests.conftest import register_user, unique_email

pytestmark = pytest.mark.asyncio


# ─── Fixture builders ────────────────────────────────────────────────────────

# feature_key -> (free, pro, team, business), same cells as the migration's
# own seed table (int -> limit_value, "unlimited", "enabled"/"disabled").
_SPEC_FEATURES: dict[str, tuple] = {
    "users": (1, 1, 10, "unlimited"),
    "mailboxes": (1, 3, 3, "unlimited"),
    "leads": (100, "unlimited", "unlimited", "unlimited"),
    "campaigns": (1, "unlimited", "unlimited", "unlimited"),
    "ai_emails_per_day": (5, "unlimited", "unlimited", "unlimited"),
    "ai_research": ("disabled", "enabled", "enabled", "enabled"),
    "ai_personalization": ("disabled", "enabled", "enabled", "enabled"),
    "ai_followups": ("disabled", "enabled", "enabled", "enabled"),
    "calendar_integration": ("disabled", "enabled", "enabled", "enabled"),
}
_SLUGS = ("free", "pro", "team", "business")


def _decode(value) -> tuple[int | None, bool, bool]:
    if value == "unlimited":
        return None, True, True
    if value == "enabled":
        return None, False, True
    if value == "disabled":
        return None, False, False
    return int(value), False, True


async def _seed_full_plan_matrix(db: AsyncSession) -> dict[str, Plan]:
    """Seeds all 4 plans with the full pricing-grid feature matrix — the
    same shape `f2a6c9d3b8e1_billing_foundation`'s migration seeds in
    production, reconstructed here since tests build schema via
    `Base.metadata.create_all`, not by running migrations."""
    plans: dict[str, Plan] = {}
    for index, slug in enumerate(_SLUGS):
        plan = Plan(
            name=slug.title(), slug=slug, price_monthly=0, price_annual=0, currency="USD",
            is_active=True, sort_order=index,
        )
        db.add(plan)
        await db.flush()
        plans[slug] = plan

    for feature_key, values in _SPEC_FEATURES.items():
        for slug, value in zip(_SLUGS, values):
            limit_value, is_unlimited, is_enabled = _decode(value)
            db.add(PlanFeature(
                plan_id=plans[slug].id, feature_key=feature_key,
                limit_value=limit_value, is_unlimited=is_unlimited, is_enabled=is_enabled,
            ))
    await db.commit()
    return plans


async def _set_org_plan(db: AsyncSession, organization_id: uuid.UUID, plan: Plan) -> Subscription:
    subscription = await db.scalar(select(Subscription).where(Subscription.organization_id == organization_id))
    assert subscription is not None
    subscription.plan_id = plan.id
    await db.commit()
    return subscription


async def _invite_and_accept(client: AsyncClient, db: AsyncSession, *, organization_id: uuid.UUID, role_name: str = "member"):
    role = await db.scalar(select(Role).where(Role.organization_id == organization_id, Role.name == role_name))
    assert role is not None
    invite_response = await client.post(
        "/api/v1/organizations/invitations", json={"email": unique_email(role_name), "role_id": str(role.id)}
    )
    invite_response.raise_for_status()
    token = invite_response.json()["meta"]["debug_invitation_token"]

    member_client = AsyncClient(transport=client._transport, base_url="http://test")
    accept_response = await member_client.post(
        "/api/v1/organizations/invitations/accept",
        json={"token": token, "first_name": "New", "last_name": role_name.title(), "password": "Str0ng!Passw0rd"},
    )
    accept_response.raise_for_status()
    return member_client


async def _create_lead(client: AsyncClient, **overrides) -> dict:
    payload = {
        "first_name": "Grace", "last_name": "Hopper", "email": unique_email("lead"),
        "job_title": "VP Engineering", "company_name": "Acme Corp", **overrides,
    }
    response = await client.post("/api/v1/leads", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


# ─── EntitlementService: get_limit / check_limit / check_feature ───────────


async def test_get_limit_and_check_limit_use_the_orgs_current_plan(client: AsyncClient, db: AsyncSession) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    service = EntitlementService(db)
    assert await service.get_limit(organization_id, "leads") == 100  # Free plan default

    await _set_org_plan(db, organization_id, plans["pro"])
    assert await service.get_limit(organization_id, "leads") is None  # Pro: unlimited


async def test_check_limit_rejects_at_the_boundary_with_correct_meta(client: AsyncClient, db: AsyncSession) -> None:
    from app.repositories.lead_repository import LeadRepository

    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    leads = LeadRepository(db)
    for _ in range(100):
        await leads.create(organization_id=organization_id, created_by=None, email=unique_email("lead"))
    await db.commit()

    service = EntitlementService(db)
    with pytest.raises(PlanLimitExceededError) as excinfo:
        await service.check_limit(organization_id, "leads")
    assert excinfo.value.meta == {"feature_key": "leads", "limit": 100, "current": 100}


async def test_check_feature_rejects_free_and_allows_paid_plans(client: AsyncClient, db: AsyncSession) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    service = EntitlementService(db)

    for feature_key in ("ai_research", "ai_personalization", "ai_followups", "calendar_integration"):
        with pytest.raises(PlanLimitExceededError) as excinfo:
            await service.check_feature(organization_id, feature_key)
        assert excinfo.value.meta["limit"] == 0

        for slug in ("pro", "team", "business"):
            await _set_org_plan(db, organization_id, plans[slug])
            await service.check_feature(organization_id, feature_key)  # must not raise

        await _set_org_plan(db, organization_id, plans["free"])  # reset for the next feature_key


# ─── Leads limit: single create + bulk import ───────────────────────────────


async def test_free_org_rejected_at_101st_lead(client: AsyncClient, db: AsyncSession) -> None:
    from app.repositories.lead_repository import LeadRepository

    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    leads = LeadRepository(db)
    for _ in range(100):
        await leads.create(organization_id=organization_id, created_by=None, email=unique_email("lead"))
    await db.commit()

    response = await client.post("/api/v1/leads", json={"first_name": "Lead", "email": unique_email("lead")})
    assert response.status_code == 402, response.text
    body = response.json()
    assert body["meta"] == {"feature_key": "leads", "limit": 100, "current": 100}


async def test_bulk_import_rejected_when_it_would_cross_the_limit(client: AsyncClient, db: AsyncSession) -> None:
    from app.repositories.lead_repository import LeadRepository

    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    leads = LeadRepository(db)
    for _ in range(95):
        await leads.create(organization_id=organization_id, created_by=None, email=unique_email("lead"))
    await db.commit()

    csv_text = "name,email\n" + "\n".join(f"Row {i},{unique_email('import')}" for i in range(6))
    files = {"file": ("leads.csv", csv_text.encode(), "text/csv")}
    response = await client.post(
        "/api/v1/leads/import",
        data={"mode": "commit", "mapping": json.dumps({"name": "full_name", "email": "email"})},
        files=files,
    )
    assert response.status_code == 402, response.text
    assert response.json()["meta"]["feature_key"] == "leads"

    # Nothing from the rejected batch was partially committed.
    count_response = await client.get("/api/v1/leads", params={"page_size": 200})
    assert count_response.json()["meta"]["total"] == 95


# ─── Users limit ─────────────────────────────────────────────────────────────


async def test_free_org_cannot_invite_a_second_user(client: AsyncClient, db: AsyncSession) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = registration["data"]["organization_id"]
    role = await db.scalar(
        select(Role).where(Role.organization_id == uuid.UUID(organization_id), Role.name == "member")
    )

    response = await client.post(
        "/api/v1/organizations/invitations", json={"email": unique_email("second"), "role_id": str(role.id)}
    )
    assert response.status_code == 402, response.text
    assert response.json()["meta"] == {"feature_key": "users", "limit": 1, "current": 1}


async def test_team_org_allows_up_to_ten_users_rejects_the_eleventh(client: AsyncClient, db: AsyncSession) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _set_org_plan(db, organization_id, plans["team"])

    for _ in range(9):  # owner (1) + 9 accepted invites = 10, the plan limit
        await _invite_and_accept(client, db, organization_id=organization_id)

    role = await db.scalar(select(Role).where(Role.organization_id == organization_id, Role.name == "member"))
    response = await client.post(
        "/api/v1/organizations/invitations", json={"email": unique_email("eleventh"), "role_id": str(role.id)}
    )
    assert response.status_code == 402, response.text
    assert response.json()["meta"] == {"feature_key": "users", "limit": 10, "current": 10}


async def test_business_org_is_never_rejected_inviting_users(client: AsyncClient, db: AsyncSession) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    await _set_org_plan(db, organization_id, plans["business"])

    for _ in range(3):
        await _invite_and_accept(client, db, organization_id=organization_id)


# ─── Route wiring smoke tests (require_plan_feature) ───────────────────────


async def test_company_research_route_blocked_on_free_plan(client: AsyncClient, db: AsyncSession) -> None:
    await _seed_full_plan_matrix(db)
    await register_user(client)
    company = await client.post(
        "/api/v1/companies", json={"name": "Acme Corp", "website": "https://acme.example.com"}
    )
    assert company.status_code == 201, company.text

    response = await client.post(f"/api/v1/companies/{company.json()['data']['id']}/research")
    assert response.status_code == 402, response.text
    assert response.json()["meta"]["feature_key"] == "ai_research"


async def test_calendar_connect_route_blocked_on_free_plan(client: AsyncClient, db: AsyncSession) -> None:
    await _seed_full_plan_matrix(db)
    await register_user(client)

    response = await client.get("/api/v1/integrations/google-calendar/connect")
    assert response.status_code == 402, response.text
    assert response.json()["meta"]["feature_key"] == "calendar_integration"


async def test_generate_lead_email_route_blocked_on_free_plan(client: AsyncClient, db: AsyncSession) -> None:
    await _seed_full_plan_matrix(db)
    await register_user(client)
    lead = await _create_lead(client)

    response = await client.post(
        f"/api/v1/leads/{lead['id']}/emails/generate",
        json={"template_type": "cold_outreach", "tone": "friendly", "variant_count": 1},
    )
    assert response.status_code == 402, response.text
    assert response.json()["meta"]["feature_key"] == "ai_personalization"


async def test_campaign_create_route_blocked_at_free_plan_limit(client: AsyncClient, db: AsyncSession) -> None:
    await _seed_full_plan_matrix(db)
    await register_user(client)

    first = await client.post("/api/v1/campaigns", json={"name": "Q1 Outbound"})
    assert first.status_code == 201, first.text

    second = await client.post("/api/v1/campaigns", json={"name": "Q2 Outbound"})
    assert second.status_code == 402, second.text
    assert second.json()["meta"]["feature_key"] == "campaigns"


class _FakeSMTP:
    """Stands in for `smtplib.SMTP` so `create_mailbox`'s real connection
    test always succeeds — mirrors `test_sender_mailboxes.py`'s own fixture."""

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, username, password):
        pass

    def noop(self):
        pass

    def send_message(self, message):
        # Patching `smtplib.SMTP` is process-global, so this stub also
        # stands in for the transactional auth-email sender used by
        # `register_user()` in this test — it never actually sends
        # anything either way (see `test_sender_mailboxes.py`'s identical
        # fixture for the same rationale).
        pass


async def test_mailbox_create_route_blocked_at_free_plan_limit(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP", _FakeSMTP)
    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP_SSL", _FakeSMTP)
    await _seed_full_plan_matrix(db)
    await register_user(client)

    payload = {
        "name": "Primary", "host": "smtp.test.local", "port": 587, "username": "user@test.local",
        "password": "hunter2", "encryption_type": "starttls", "email_address": "user@test.local",
    }
    first = await client.post("/api/v1/settings/email-sender/mailboxes", json=payload)
    assert first.status_code == 201, first.text

    second = await client.post(
        "/api/v1/settings/email-sender/mailboxes",
        json={**payload, "name": "Secondary", "email_address": "user2@test.local"},
    )
    assert second.status_code == 402, second.text
    assert second.json()["meta"]["feature_key"] == "mailboxes"


# ─── ai_emails_per_day: EntitlementService reserve/release (direct) ────────


async def test_fifth_reservation_succeeds_sixth_is_rejected(client: AsyncClient, db: AsyncSession, redis: Redis) -> None:
    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    service = EntitlementService(db, redis)

    for _ in range(5):
        await service.reserve_ai_email_send(organization_id)

    with pytest.raises(PlanLimitExceededError) as excinfo:
        await service.reserve_ai_email_send(organization_id)
    assert excinfo.value.meta == {"feature_key": "ai_emails_per_day", "limit": 5, "current": 5}

    # The rejected 6th attempt must not have permanently consumed a slot.
    count = int(await redis.get(_ai_email_key(organization_id, _today_for_test())))
    assert count == 5


async def test_reservation_is_released_on_over_limit_rejection(client: AsyncClient, db: AsyncSession, redis: Redis) -> None:
    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    service = EntitlementService(db, redis)

    for _ in range(5):
        await service.reserve_ai_email_send(organization_id)
    with pytest.raises(PlanLimitExceededError):
        await service.reserve_ai_email_send(organization_id)

    # A released slot must be usable again once the reservation it belonged
    # to is explicitly released (mirrors what `EmailSendingService` does on a
    # failed send) — releasing one of the 5 real reservations frees a slot.
    await service.release_ai_email_reservation(organization_id)
    await service.reserve_ai_email_send(organization_id)  # must not raise


async def test_counter_resets_after_ttl_expires(client: AsyncClient, db: AsyncSession, redis: Redis) -> None:
    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    service = EntitlementService(db, redis)

    for _ in range(5):
        await service.reserve_ai_email_send(organization_id)
    with pytest.raises(PlanLimitExceededError):
        await service.reserve_ai_email_send(organization_id)

    # Simulate the window expiring — never wait a real day in a test.
    await redis.delete(_ai_email_key(organization_id, _today_for_test()))

    await service.reserve_ai_email_send(organization_id)  # must not raise; fresh window


async def test_concurrent_reservations_never_exceed_remaining_quota(
    client: AsyncClient, db: AsyncSession, redis: Redis
) -> None:
    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    for _ in range(3):  # 3 of 5 slots already used -> 2 remain
        await EntitlementService(db, redis).reserve_ai_email_send(organization_id)

    async def _attempt() -> bool:
        # Each concurrent attempt gets its own EntitlementService/db-session-
        # independent Redis call — the atomicity under test lives entirely in
        # Redis's INCR, not in any Python-level locking.
        try:
            await EntitlementService(db, redis).reserve_ai_email_send(organization_id)
            return True
        except PlanLimitExceededError:
            return False

    results = await asyncio.gather(*[_attempt() for _ in range(8)])
    assert sum(results) == 2  # exactly the 2 remaining slots, never more

    final_count = int(await redis.get(_ai_email_key(organization_id, _today_for_test())))
    assert final_count == 5  # never exceeds the plan limit despite 8 concurrent attempts


def _today_for_test() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ─── ai_emails_per_day: wired end-to-end through the real send path ────────


_RESEARCH_JSON = {
    "summary": "Acme Corp builds analytical engines.", "products_services": ["Analytical Engine Platform"],
    "target_customers": "Mid-market data teams", "business_model": "B2B SaaS", "technologies": ["Python"],
    "competitors": [], "recent_news": [], "pain_points": ["Manual reconciliation"], "sales_opportunities": [],
    "estimated_revenue": None, "funding_stage": None, "growth_signals": [],
}
_PROSPECT_JSON = {
    "buying_intent": "high", "priority_score": 80, "recommended_approach": "Lead with ROI.",
    "value_proposition": "Cut reconciliation time.", "predicted_objections": [], "likely_goals": [],
    "decision_authority": "decision_maker", "best_contact_time": "mornings",
}
_EMAIL_VARIANTS_JSON = [
    {
        "subject": "Cutting reconciliation time", "body_html": "<p>Hi Grace, quick note.</p>",
        "body_text": "Hi Grace, quick note.", "reasoning": "Specific pain point.",
    },
]


def _generation_responder(system_prompt: str, _user_prompt: str) -> str:
    if "strict editor" in system_prompt:
        return json.dumps({"passes": True, "feedback": None})
    if "sales development representative" in system_prompt:
        return json.dumps(_EMAIL_VARIANTS_JSON)
    if "sales strategist" in system_prompt:
        return json.dumps(_PROSPECT_JSON)
    return json.dumps(_RESEARCH_JSON)


class _StubSenderClient:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[dict] = []

    async def send(self, **kwargs):
        from app.services.email.sender_client import SendResult

        self.calls.append(kwargs)
        if self.fail:
            from app.exceptions.errors import EmailSendError

            raise EmailSendError("stubbed SMTP failure")
        return SendResult(external_message_id=f"<{uuid.uuid4().hex}@test>", raw_response={})


@pytest.fixture
def eager_generation(monkeypatch):
    stub = FakeChatModel(responder=_generation_responder)
    monkeypatch.setattr(get_settings(), "ai_execute_jobs_eagerly", True)
    monkeypatch.setattr("app.agents.base.get_chat_model", lambda *a, **k: stub)
    return stub


@pytest.fixture(autouse=True)
def mock_website_fetch(monkeypatch):
    async def _fake(self, company):
        return "", "llm_knowledge_only"

    monkeypatch.setattr(
        "app.services.ai.company_research_service.CompanyResearchService._gather_source_material", _fake
    )


@pytest.fixture(autouse=True)
def configured_sender(monkeypatch):
    monkeypatch.setattr(get_settings(), "outreach_smtp_host", "smtp.test.local")
    monkeypatch.setattr(get_settings(), "outreach_smtp_password", "test-password")
    monkeypatch.setattr(get_settings(), "outreach_smtp_username", "test-user")


def _stub_sender(monkeypatch, *, fail: bool = False) -> _StubSenderClient:
    stub = _StubSenderClient(fail=fail)
    monkeypatch.setattr("app.services.email.email_sending_service.get_sender_client", lambda *a, **k: stub)
    return stub


async def _create_approved_ai_email(client: AsyncClient, db: AsyncSession) -> tuple[dict, dict]:
    lead = await _create_lead(client)
    triggered = await client.post(f"/api/v1/leads/{lead['id']}/research")
    assert triggered.status_code == 200, triggered.text

    generated = await client.post(
        f"/api/v1/leads/{lead['id']}/emails/generate",
        json={"template_type": "cold_outreach", "tone": "friendly", "variant_count": 1},
    )
    assert generated.status_code == 200, generated.text
    job_id = generated.json()["data"]["id"]

    variant = await db.scalar(
        select(AIOutput).where(AIOutput.job_id == uuid.UUID(job_id), AIOutput.output_type == "email_variant")
    )
    assert variant is not None

    approved = await client.post(
        f"/api/v1/ai/outputs/{variant.id}/approve-email",
        json={"from_email": "sales@salespilot.app", "from_name": "SalesPilot Team"},
    )
    assert approved.status_code == 200, approved.text
    return lead, approved.json()["data"]


async def test_ai_generated_send_reserves_and_a_failed_send_releases_the_slot(
    client: AsyncClient, db: AsyncSession, redis: Redis, eager_generation, monkeypatch
) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    # Team: ai_personalization enabled (so generation isn't blocked) and
    # ai_emails_per_day unlimited — this test asserts the reserve/release
    # *mechanics* around a failed send, not the numeric cap (see the
    # dedicated cap test below for that).
    await _set_org_plan(db, organization_id, plans["team"])

    stub = _stub_sender(monkeypatch, fail=True)
    lead, email = await _create_approved_ai_email(client, db)

    key = _ai_email_key(organization_id, _today_for_test())
    before = int(await redis.get(key) or 0)

    response = await client.post(f"/api/v1/leads/{lead['id']}/emails/{email['id']}/send")
    assert response.status_code == 502, response.text  # EmailSendError propagates via the standard envelope
    assert len(stub.calls) == 1

    after = int(await redis.get(key) or 0)
    assert after == before  # the failed send's reservation was released, not left consumed


async def test_reaching_ai_emails_cap_blocks_the_send_with_upgrade_meta(
    client: AsyncClient, db: AsyncSession, redis: Redis, eager_generation, monkeypatch
) -> None:
    plans = await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])
    # Generate/approve under Team (ai_personalization enabled), then switch
    # to Free (ai_emails_per_day=5) before sending, with the counter already
    # at the cap — isolates the send-time enforcement from generation-time
    # gating, which is covered by its own tests above.
    await _set_org_plan(db, organization_id, plans["team"])
    stub = _stub_sender(monkeypatch)
    lead, email = await _create_approved_ai_email(client, db)

    await _set_org_plan(db, organization_id, plans["free"])
    key = _ai_email_key(organization_id, _today_for_test())
    await redis.set(key, 5, ex=86400)  # already at the Free plan's cap

    response = await client.post(f"/api/v1/leads/{lead['id']}/emails/{email['id']}/send")
    assert response.status_code == 402, response.text
    assert response.json()["meta"] == {"feature_key": "ai_emails_per_day", "limit": 5, "current": 5}
    assert len(stub.calls) == 0  # rejected before ever reaching the SMTP client


# ─── GET /billing/usage ─────────────────────────────────────────────────────


async def test_usage_endpoint_matches_actual_db_and_redis_state(client: AsyncClient, db: AsyncSession, redis: Redis) -> None:
    await _seed_full_plan_matrix(db)
    registration = await register_user(client)
    organization_id = uuid.UUID(registration["data"]["organization_id"])

    for _ in range(3):
        response = await client.post("/api/v1/leads", json={"first_name": "Lead", "email": unique_email("lead")})
        assert response.status_code == 201, response.text

    await EntitlementService(db, redis).reserve_ai_email_send(organization_id)
    await EntitlementService(db, redis).reserve_ai_email_send(organization_id)

    response = await client.get("/api/v1/billing/usage")
    assert response.status_code == 200, response.text
    data = response.json()["data"]

    assert data["plan_slug"] == "free"
    assert data["emails_sent_today"] == 2
    assert data["emails_remaining_today"] == 3

    features_by_key = {f["feature_key"]: f for f in data["features"]}
    assert features_by_key["leads"] == {"feature_key": "leads", "current": 3, "limit": 100, "is_unlimited": False}
    assert features_by_key["users"] == {"feature_key": "users", "current": 1, "limit": 1, "is_unlimited": False}
    assert features_by_key["ai_emails_per_day"]["current"] == 2
    assert features_by_key["ai_emails_per_day"]["limit"] == 5


# ─── workspaces: static scope-decision assertion ───────────────────────────


async def test_no_code_path_checks_the_workspaces_feature_key() -> None:
    """Static scope-decision assertion (see `EntitlementService`'s module
    docstring) — matches only actual method-call syntax (`.check_limit(`/
    `.check_feature(`), not the docstring prose there that explains the
    decision using the same words without a call receiver."""
    app_root = Path(__file__).resolve().parents[1]
    pattern = re.compile(r'\.check_(limit|feature)\([^)]*["\']workspaces["\']')
    offending: list[str] = []
    for path in app_root.rglob("*.py"):
        if path == Path(__file__).resolve():
            continue
        text = path.read_text(encoding="utf-8")
        if pattern.search(text):
            offending.append(str(path))
    assert offending == []
