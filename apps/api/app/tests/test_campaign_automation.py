"""
Campaigns -> autonomous scheduling & execution tests.

Covers the behaviour that makes a campaign run end-to-end without a human in
the loop: exact-second scheduled starts in the campaign's own timezone,
sub-hour step intervals, full-automation send with no approval gate, the
retry policy on AI failure, the CampaignStepRun exactly-once guard,
pause/resume losing no schedule, cancellation being final, and per-mailbox
daily activity accounting.

The sender client and LLM client are always stubbed — this suite never hits
a real network, SMTP server, or LLM provider.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.campaigns.models import CampaignLead, CampaignStepRun, EmailTemplate
from app.models.communication.models import Email
from app.repositories.campaign_lead_repository import CampaignLeadRepository
from app.repositories.campaign_step_run_repository import CampaignStepRunRepository
from app.repositories.email_template_repository import EmailTemplateRepository
from app.services.campaigns.campaign_scheduler_service import CampaignSchedulerService
from app.services.campaigns.send_window import next_run_at
from app.tests.ai_fakes import FakeChatModel
from app.tests.conftest import register_user, unique_email

pytestmark = pytest.mark.asyncio


class _StubSenderClient:
    async def send(self, **kwargs):
        from app.services.email.sender_client import SendResult

        return SendResult(external_message_id=f"<{uuid.uuid4().hex}@test>", raw_response={})


def _generation_responder(system_prompt: str, _user_prompt: str) -> str:
    if "strict editor" in system_prompt:
        return json.dumps({"passes": True, "feedback": None})
    if "sales development representative" in system_prompt:
        return json.dumps([
            {"subject": "Quick question", "body_html": "<p>Hi</p>", "body_text": "Hi", "reasoning": "test"}
        ])
    if "sales strategist" in system_prompt:
        return json.dumps({
            "buying_intent": "high", "priority_score": 80, "recommended_approach": "Lead with ROI.",
            "value_proposition": "Cut costs.", "predicted_objections": [], "likely_goals": [],
            "decision_authority": "decision_maker", "best_contact_time": "mornings",
        })
    return json.dumps({
        "summary": "Acme builds widgets.", "products_services": ["Widgets"],
        "target_customers": "SMBs", "business_model": "B2B", "technologies": [],
        "competitors": [], "recent_news": [], "pain_points": [], "sales_opportunities": [],
        "estimated_revenue": None, "funding_stage": None, "growth_signals": [],
    })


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
    monkeypatch.setattr(
        "app.services.email.email_sending_service.get_sender_client", lambda *a, **k: _StubSenderClient()
    )


# ─── Helpers ────────────────────────────────────────────────────────────────────


def _org_id(registration: dict) -> str:
    return registration["data"]["organization_id"]


async def _create_lead(client: AsyncClient, **overrides) -> dict:
    payload = {
        "first_name": "Grace", "last_name": "Hopper", "email": unique_email("lead"),
        "job_title": "VP Engineering", "company_name": "Acme Corp", **overrides,
    }
    response = await client.post("/api/v1/leads", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _create_campaign(client: AsyncClient, **overrides) -> dict:
    """Defaults to a fully autonomous, always-on campaign: no approval gate
    and no send window, which is the configuration this module is about."""
    payload = {
        "name": f"Campaign {uuid.uuid4().hex[:8]}", "goal": "Book demos",
        "send_days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
        "send_start_hour": 0, "send_end_hour": 23, "daily_send_limit": 50,
        "requires_approval": False, "respect_send_window": False, 
        # These tests are about scheduling, not audience rules: the leads
        # they create are never verified.
        "audience_rules": {"require_verified": False}, **overrides,
    }
    response = await client.post("/api/v1/campaigns", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _create_template(db: AsyncSession, organization_id: str) -> EmailTemplate:
    template = await EmailTemplateRepository(db).create(
        organization_id=uuid.UUID(organization_id), created_by=None,
        name="Cold outreach template", template_type="cold_outreach", tone="professional",
        subject="Hi {{ lead.first_name }}", body_html="<p>Hi {{ lead.first_name }}</p>",
        body_text="Hi {{ lead.first_name }}", is_active=True,
    )
    await db.commit()
    return template


async def _create_email_step(client: AsyncClient, sequence_id: str, **overrides) -> dict:
    payload = {"step_type": "email", "content_source": "template", **overrides}
    response = await client.post(f"/api/v1/sequences/{sequence_id}/steps", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _make_due(db: AsyncSession, campaign_lead_id: str) -> CampaignLead:
    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    row.next_action_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()
    return row


async def _two_step_autonomous_campaign(
    client: AsyncClient, db: AsyncSession, org_id: str, **campaign_overrides
) -> tuple[dict, dict, str]:
    """Active, fully autonomous campaign whose step 2 fires 2m30s after
    step 1 — the shape the module docstring's example describes."""
    template = await _create_template(db, org_id)
    campaign = await _create_campaign(client, **campaign_overrides)
    sequence_response = await client.post(
        f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"}
    )
    sequence = sequence_response.json()["data"]
    await _create_email_step(
        client, sequence["id"], step_order=1, email_template_id=str(template.id), delay_days=0
    )
    await _create_email_step(
        client, sequence["id"], step_order=2, email_template_id=str(template.id),
        delay_minutes=2, delay_seconds=30,
    )
    activated = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert activated.status_code == 200, activated.text

    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    assert enrolled.status_code == 201, enrolled.text
    return campaign, lead, enrolled.json()["data"]["id"]


# ─── Scheduling: exact start time, timezone, sub-hour intervals ───────────────────


async def test_scheduled_start_drives_first_step_fire_time(client: AsyncClient, db: AsyncSession) -> None:
    """Activating a campaign with a future start instant schedules step 1 at
    that instant, not 'now' — second precision preserved end to end."""
    registration = await register_user(client)
    org_id = _org_id(registration)
    start_at = (datetime.now(timezone.utc) + timedelta(days=1)).replace(microsecond=0)

    template = await _create_template(db, org_id)
    campaign = await _create_campaign(client, scheduled_start_at=start_at.isoformat(), timezone="Asia/Dhaka")
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    await _create_email_step(client, sequence["id"], step_order=1, email_template_id=str(template.id))

    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    campaign_lead_id = uuid.UUID(enrolled.json()["data"]["id"])

    activated = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert activated.status_code == 200, activated.text
    assert activated.json()["data"]["scheduled_start_at"].startswith(start_at.isoformat()[:19])

    row = await db.get(CampaignLead, campaign_lead_id)
    await db.refresh(row)
    assert row.next_action_at == start_at


async def test_draft_campaign_does_not_schedule_until_activated(client: AsyncClient, db: AsyncSession) -> None:
    """Enrolling into a draft campaign must not start sending — the schedule
    is only set when someone activates it."""
    registration = await register_user(client)
    org_id = _org_id(registration)
    template = await _create_template(db, org_id)
    campaign = await _create_campaign(client)
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    await _create_email_step(client, sequence["id"], step_order=1, email_template_id=str(template.id))
    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    campaign_lead_id = uuid.UUID(enrolled.json()["data"]["id"])

    row = await db.get(CampaignLead, campaign_lead_id)
    assert row.next_action_at is None

    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    await db.refresh(row)
    assert row.next_action_at is not None


def test_next_run_at_bypasses_send_window_when_disabled() -> None:
    """A 22:41:07 candidate stays at 22:41:07 for an autonomous campaign, but
    is rolled into business hours for a windowed one."""
    candidate = datetime(2026, 8, 10, 22, 41, 7, tzinfo=timezone.utc)  # a Monday

    unchanged = next_run_at(
        candidate, send_days=["monday"], send_start_hour=9, send_end_hour=17,
        tz_name="UTC", respect_send_window=False,
    )
    assert unchanged == candidate

    rolled = next_run_at(
        candidate, send_days=["monday", "tuesday"], send_start_hour=9, send_end_hour=17,
        tz_name="UTC", respect_send_window=True,
    )
    assert rolled > candidate
    assert rolled.hour == 9


async def test_sub_hour_step_interval_schedules_next_step_precisely(
    client: AsyncClient, db: AsyncSession
) -> None:
    """Step 2 configured at 2m30s lands ~150s after step 1 sends, rather than
    being rounded to an hour or pushed into a send window."""
    registration = await register_user(client)
    campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    await _make_due(db, campaign_lead_id)

    before = datetime.now(timezone.utc)
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    await db.refresh(row)
    assert row.current_step_order == 1
    assert row.next_action_at is not None
    delta = (row.next_action_at - before).total_seconds()
    assert 145 <= delta <= 200, f"expected ~150s until step 2, got {delta}s"


# ─── Full automation: no approval gate ───────────────────────────────────────────


async def test_autonomous_step_generates_and_sends_without_approval(
    client: AsyncClient, db: AsyncSession, eager_generation
) -> None:
    """The headline behaviour: an AI-personalized step in a campaign with
    requires_approval=False researches, writes and sends with no human
    action — the email ends up SENT, never parked as a DRAFT."""
    await register_user(client)
    campaign = await _create_campaign(client, requires_approval=False)
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    await _create_email_step(client, sequence["id"], step_order=1, content_source="ai_personalized")
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    campaign_lead_id = enrolled.json()["data"]["id"]
    await _make_due(db, campaign_lead_id)

    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    email = await db.scalar(select(Email).where(Email.lead_id == uuid.UUID(lead["id"])))
    assert email is not None
    assert email.ai_generated is True
    assert email.current_status == "sent"
    assert email.sent_at is not None

    run = await db.scalar(select(CampaignStepRun).where(CampaignStepRun.email_id == email.id))
    assert run is not None
    assert run.status == "sent"
    assert run.ai_job_id is not None
    assert run.ai_status == "completed"
    # Every instant the monitor renders must actually be populated.
    assert run.started_at is not None
    assert run.generated_at is not None
    assert run.sent_at is not None


async def test_step_run_records_awaiting_approval_when_gate_is_on(
    client: AsyncClient, db: AsyncSession
) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)
    template = await _create_template(db, org_id)
    campaign = await _create_campaign(client, requires_approval=True)
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    await _create_email_step(client, sequence["id"], step_order=1, email_template_id=str(template.id))
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    campaign_lead_id = enrolled.json()["data"]["id"]
    await _make_due(db, campaign_lead_id)

    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    run = await db.scalar(
        select(CampaignStepRun).where(CampaignStepRun.campaign_lead_id == uuid.UUID(campaign_lead_id))
    )
    assert run.status == "awaiting_approval"


# ─── Exactly-once ────────────────────────────────────────────────────────────────


async def test_same_step_is_never_sent_twice(client: AsyncClient, db: AsyncSession) -> None:
    """A duplicate dispatch of the same step (redelivered Celery message,
    overlapping beat tick) must be a no-op, not a second email."""
    registration = await register_user(client)
    campaign, lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    await _make_due(db, campaign_lead_id)

    service = CampaignSchedulerService(db)
    await service.execute_step(uuid.UUID(campaign_lead_id))

    # Re-point the enrollment back at step 1 and re-dispatch, exactly as a
    # redelivered task would.
    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    first_run = await db.scalar(
        select(CampaignStepRun).where(
            CampaignStepRun.campaign_lead_id == uuid.UUID(campaign_lead_id),
            CampaignStepRun.step_order == 1,
        )
    )
    row.next_step_id = first_run.sequence_step_id
    row.next_action_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()

    await service.execute_step(uuid.UUID(campaign_lead_id))

    emails = (await db.scalars(select(Email).where(Email.lead_id == uuid.UUID(lead["id"])))).all()
    assert len(emails) == 1, "the already-sent step must not produce a second email"


# ─── Retry policy ────────────────────────────────────────────────────────────────


async def test_ai_failure_retries_then_moves_on_without_killing_the_campaign(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    """An AI step that cannot generate is retried per the campaign's policy
    and then abandoned — the lead advances to the next step rather than the
    whole sequence stalling."""
    registration = await register_user(client)
    campaign = await _create_campaign(client, requires_approval=False, max_retries=1, retry_delay_seconds=10)
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    await _create_email_step(client, sequence["id"], step_order=1, content_source="ai_personalized")
    template = await _create_template(db, _org_id(registration))
    await _create_email_step(
        client, sequence["id"], step_order=2, email_template_id=str(template.id), delay_minutes=1
    )
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    campaign_lead_id = enrolled.json()["data"]["id"]

    async def _always_fail(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(
        "app.services.ai.email_generation_service.EmailGenerationService.generate_email", _always_fail
    )

    service = CampaignSchedulerService(db)

    # Attempt 1 -> retry scheduled, still pointed at step 1.
    await _make_due(db, campaign_lead_id)
    await service.execute_step(uuid.UUID(campaign_lead_id))
    run = await db.scalar(
        select(CampaignStepRun).where(
            CampaignStepRun.campaign_lead_id == uuid.UUID(campaign_lead_id),
            CampaignStepRun.step_order == 1,
        )
    )
    await db.refresh(run)
    assert run.status == "scheduled"
    assert run.retry_count == 1
    assert "provider unavailable" in (run.error_message or "")

    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    await db.refresh(row)
    assert row.next_step_id == run.sequence_step_id  # still the same step
    assert row.next_action_at is not None

    # Attempt 2 exhausts max_retries=1 -> step abandoned, sequence continues.
    await _make_due(db, campaign_lead_id)
    await service.execute_step(uuid.UUID(campaign_lead_id))
    await db.refresh(run)
    assert run.status == "failed"
    assert run.retry_count == 2

    await db.refresh(row)
    assert row.status == "in_progress"
    assert row.current_step_order == 1
    assert row.next_step_id != run.sequence_step_id  # advanced to step 2


async def test_failed_step_run_can_be_retried_from_the_api(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await register_user(client)
    campaign = await _create_campaign(client, requires_approval=False, max_retries=0)
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    await _create_email_step(client, sequence["id"], step_order=1, content_source="ai_personalized")
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    lead = await _create_lead(client)
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    campaign_lead_id = enrolled.json()["data"]["id"]

    async def _always_fail(*args, **kwargs):
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(
        "app.services.ai.email_generation_service.EmailGenerationService.generate_email", _always_fail
    )
    await _make_due(db, campaign_lead_id)
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    run = await db.scalar(
        select(CampaignStepRun).where(CampaignStepRun.campaign_lead_id == uuid.UUID(campaign_lead_id))
    )
    await db.refresh(run)
    assert run.status == "failed"

    retried = await client.post(f"/api/v1/campaign-step-runs/{run.id}/retry")
    assert retried.status_code == 200, retried.text
    assert retried.json()["data"]["status"] == "scheduled"

    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    await db.refresh(row)
    assert row.next_step_id == run.sequence_step_id
    assert row.next_action_at is not None


# ─── Pause / resume / cancel ─────────────────────────────────────────────────────


async def test_pausing_keeps_the_schedule_and_resuming_continues_it(
    client: AsyncClient, db: AsyncSession
) -> None:
    """Pausing must not lose where each lead was. The claim query skips
    non-active campaigns, so `next_action_at` survives untouched."""
    registration = await register_user(client)
    campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    row = await _make_due(db, campaign_lead_id)
    scheduled_for = row.next_action_at

    paused = await client.post(f"/api/v1/campaigns/{campaign['id']}/pause")
    assert paused.status_code == 200, paused.text

    claimed = await CampaignLeadRepository(db).claim_due_batch(
        now=datetime.now(timezone.utc), batch_size=10
    )
    await db.commit()
    assert uuid.UUID(campaign_lead_id) not in claimed  # a paused campaign is never claimed

    await db.refresh(row)
    assert row.next_action_at == scheduled_for  # and the schedule is intact

    resumed = await client.post(f"/api/v1/campaigns/{campaign['id']}/resume")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["data"]["status"] == "active"

    claimed_after = await CampaignLeadRepository(db).claim_due_batch(
        now=datetime.now(timezone.utc), batch_size=10
    )
    await db.commit()
    assert uuid.UUID(campaign_lead_id) in claimed_after


async def test_cancelling_stops_everything_permanently(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    await _make_due(db, campaign_lead_id)

    cancelled = await client.post(f"/api/v1/campaigns/{campaign['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text

    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    await db.refresh(row)
    assert row.next_action_at is None

    run = await db.scalar(
        select(CampaignStepRun).where(CampaignStepRun.campaign_lead_id == uuid.UUID(campaign_lead_id))
    )
    await db.refresh(run)
    assert run.status == "cancelled"

    # A cancelled run is terminal: even a stray in-flight task cannot claim it.
    assert await CampaignStepRunRepository(db).claim(run) is False


# ─── Monitoring ──────────────────────────────────────────────────────────────────


async def test_activity_endpoint_reports_the_full_step_timeline(
    client: AsyncClient, db: AsyncSession
) -> None:
    registration = await register_user(client)
    campaign, lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    await _make_due(db, campaign_lead_id)
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    response = await client.get(f"/api/v1/campaigns/{campaign['id']}/activity")
    assert response.status_code == 200, response.text
    runs = response.json()["data"]
    # Step 1 (sent) plus the pre-created step 2 (scheduled) — the monitor
    # shows what is coming, not only what already happened.
    assert len(runs) == 2

    sent = next(run for run in runs if run["step_order"] == 1)
    assert sent["status"] == "sent"
    assert sent["lead"]["id"] == lead["id"]
    assert sent["scheduled_at"] is not None
    assert sent["started_at"] is not None
    assert sent["sent_at"] is not None
    assert sent["email_status"] == "sent"
    assert sent["retry_count"] == 0

    upcoming = next(run for run in runs if run["step_order"] == 2)
    assert upcoming["status"] == "scheduled"
    assert upcoming["scheduled_at"] is not None


async def test_dashboard_reports_pipeline_counts_and_next_action(
    client: AsyncClient, db: AsyncSession
) -> None:
    registration = await register_user(client)
    campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    await _make_due(db, campaign_lead_id)
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    response = await client.get(f"/api/v1/campaigns/{campaign['id']}/dashboard")
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["step_runs"]["sent"] == 1
    assert data["step_runs"]["scheduled"] == 1
    assert data["next_action_at"] is not None
    assert data["last_activity_at"] is not None
    assert data["is_running"] is False  # nothing mid-flight between ticks


async def test_activity_is_scoped_to_the_owning_organization(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )

    other_client = AsyncClient(transport=client._transport, base_url="http://test")
    try:
        await register_user(other_client)
        response = await other_client.get(f"/api/v1/campaigns/{campaign['id']}/activity")
        assert response.status_code == 404
    finally:
        await other_client.aclose()


# ─── Mailbox daily activity ──────────────────────────────────────────────────────


async def test_mailbox_daily_activity_counts_a_campaign_send(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    """A send that fell back to the org default mailbox is still attributed to
    it, so a single-mailbox org's activity view is not all zeroes."""
    from app.tests.test_sender_mailboxes import _FakeSMTP

    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP", _FakeSMTP)
    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP_SSL", _FakeSMTP)

    registration = await register_user(client)
    created = await client.post(
        "/api/v1/settings/email-sender/mailboxes",
        json={
            "name": "Sales", "email_address": "sales@example.com", "host": "smtp.example.com",
            "port": 587, "username": "sales@example.com", "password": "correct-horse",
            "encryption_type": "starttls", "daily_send_limit": 100,
            # A warmed mailbox: the limit read back is its own, not a ramp-up cap.
            "ramp_up_enabled": False,
        },
    )
    assert created.status_code == 201, created.text
    mailbox_id = created.json()["data"]["id"]

    _campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration)
    )
    await _make_due(db, campaign_lead_id)
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    response = await client.get("/api/v1/settings/email-sender/mailboxes/activity")
    assert response.status_code == 200, response.text
    rows = response.json()["data"]
    assert len(rows) == 1
    row = rows[0]
    assert row["mailbox_id"] == mailbox_id
    assert row["is_default"] is True
    assert row["sent_today"] == 1
    assert row["daily_limit"] == 100
    assert row["remaining"] == 99
    assert row["last_activity_at"] is not None


async def test_campaign_mailbox_routes_the_send_and_its_accounting(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    """With two mailboxes connected, a campaign pinned to the non-default one
    sends through it and its counters — not the default's — move."""
    from app.tests.test_sender_mailboxes import _FakeSMTP

    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP", _FakeSMTP)
    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP_SSL", _FakeSMTP)

    registration = await register_user(client)
    default_mailbox = (await client.post(
        "/api/v1/settings/email-sender/mailboxes",
        json={
            "name": "Default", "email_address": "default@example.com", "host": "smtp.example.com",
            "port": 587, "username": "default@example.com", "password": "correct-horse",
            "encryption_type": "starttls",
        },
    )).json()["data"]
    campaign_mailbox = (await client.post(
        "/api/v1/settings/email-sender/mailboxes",
        json={
            "name": "Outbound", "email_address": "outbound@example.com", "host": "smtp.example.com",
            "port": 587, "username": "outbound@example.com", "password": "correct-horse",
            "encryption_type": "starttls",
        },
    )).json()["data"]

    _campaign, _lead, campaign_lead_id = await _two_step_autonomous_campaign(
        client, db, _org_id(registration), sender_mailbox_id=campaign_mailbox["id"]
    )
    await _make_due(db, campaign_lead_id)
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))

    email = await db.scalar(select(Email).where(Email.current_status == "sent"))
    assert email is not None
    assert email.from_email == "outbound@example.com"
    assert (email.personalization_data or {})["sender_mailbox_id"] == campaign_mailbox["id"]

    activity = {row["mailbox_id"]: row for row in (
        await client.get("/api/v1/settings/email-sender/mailboxes/activity")
    ).json()["data"]}
    assert activity[campaign_mailbox["id"]]["sent_today"] == 1
    assert activity[default_mailbox["id"]]["sent_today"] == 0
