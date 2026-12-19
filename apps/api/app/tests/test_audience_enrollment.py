"""
M3 — Audience -> campaign: the pre-flight report, enrollment by audience
(ids / filter / list), and the send-time verification gate that holds a
lead instead of emailing an unverified address.

The sender client is stubbed; nothing here touches a real network.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.campaigns.models import CampaignLead, CampaignStepRun, EmailTemplate
from app.models.communication.models import Email
from app.models.crm.models import Lead
from app.repositories.email_template_repository import EmailTemplateRepository
from app.services.campaigns.audience_rules import AudienceRules, verification_block_reason
from app.services.campaigns.campaign_scheduler_service import CampaignSchedulerService
from app.tests.conftest import register_user, unique_email

pytestmark = pytest.mark.asyncio


class _StubSenderClient:
    async def send(self, **kwargs):
        from app.services.email.sender_client import SendResult

        return SendResult(external_message_id=f"<{uuid.uuid4().hex}@test>", raw_response={})


@pytest.fixture(autouse=True)
def configured_sender(monkeypatch):
    monkeypatch.setattr(get_settings(), "outreach_smtp_host", "smtp.test.local")
    monkeypatch.setattr(get_settings(), "outreach_smtp_password", "test-password")
    monkeypatch.setattr(
        "app.services.email.email_sending_service.get_sender_client", lambda *a, **k: _StubSenderClient()
    )


def _org_id(registration: dict) -> uuid.UUID:
    return uuid.UUID(registration["data"]["organization_id"])


async def _lead(client: AsyncClient, db: AsyncSession, *, email: str | None = None, verdict: str | None = "valid",
                verified_days_ago: int = 1, **fields) -> dict:
    payload = {"first_name": "Grace", "last_name": "Hopper", "email": email or unique_email("lead"), **fields}
    response = await client.post("/api/v1/leads", json=payload)
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    row = await db.get(Lead, uuid.UUID(data["id"]))
    row.email_verification_status = verdict
    row.email_verified_at = (
        datetime.now(timezone.utc) - timedelta(days=verified_days_ago) if verdict else None
    )
    await db.commit()
    return data


async def _template(db: AsyncSession, organization_id: uuid.UUID) -> EmailTemplate:
    template = await EmailTemplateRepository(db).create(
        organization_id=organization_id, created_by=None, name="T", template_type="cold_outreach",
        tone="professional", subject="Hi {{ lead.first_name }}", body_html="<p>Hi</p>", body_text="Hi",
        is_active=True,
    )
    await db.commit()
    return template


async def _campaign(client: AsyncClient, db: AsyncSession, organization_id: uuid.UUID, **overrides) -> dict:
    payload = {
        "name": f"Campaign {uuid.uuid4().hex[:8]}", "send_start_hour": 0, "send_end_hour": 23,
        "requires_approval": False, "respect_send_window": False, **overrides,
    }
    response = await client.post("/api/v1/campaigns", json=payload)
    assert response.status_code == 201, response.text
    campaign = response.json()["data"]
    template = await _template(db, organization_id)
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    step = await client.post(
        f"/api/v1/sequences/{sequence['id']}/steps",
        json={"step_type": "email", "content_source": "template", "step_order": 1,
              "email_template_id": str(template.id)},
    )
    assert step.status_code == 201, step.text
    return campaign


# ─── Pure rule ───────────────────────────────────────────────────────────────────


def test_verification_rule_covers_each_verdict() -> None:
    now = datetime.now(timezone.utc)
    rules = AudienceRules()

    def lead(verdict, days=1):
        return Lead(email="a@b.com", email_verification_status=verdict,
                    email_verified_at=now - timedelta(days=days) if verdict else None)

    assert verification_block_reason(lead("valid"), rules, now=now) is None
    assert verification_block_reason(lead(None), rules, now=now) == "not_verified"
    assert verification_block_reason(lead("unknown"), rules, now=now) == "not_verified"
    assert verification_block_reason(lead("invalid"), rules, now=now) == "invalid"
    assert verification_block_reason(lead("risky"), rules, now=now) == "invalid"
    assert verification_block_reason(lead("catch_all"), rules, now=now) == "catch_all"
    assert verification_block_reason(lead("catch_all"), AudienceRules(allow_catch_all=True), now=now) is None
    assert verification_block_reason(lead("valid", days=45), rules, now=now) == "stale_verification"
    # Follow-ups skip the staleness check; turning the rule off skips everything.
    assert verification_block_reason(lead("valid", days=45), rules, now=now, check_staleness=False) is None
    assert verification_block_reason(lead(None), AudienceRules(require_verified=False), now=now) is None


# ─── Pre-flight ──────────────────────────────────────────────────────────────────


async def test_preflight_reports_one_reason_per_excluded_lead(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)
    campaign = await _campaign(client, db, org_id)

    ready = await _lead(client, db)
    unverified = await _lead(client, db, verdict=None)
    stale = await _lead(client, db, verified_days_ago=60)
    catch_all = await _lead(client, db, verdict="catch_all")
    invalid = await _lead(client, db, verdict="invalid")
    role = await _lead(client, db, email=f"info@{uuid.uuid4().hex[:8]}.com")
    unsubscribed = await _lead(client, db)
    await db.execute(
        Lead.__table__.update().where(Lead.id == uuid.UUID(unsubscribed["id"])).values(status="unsubscribed")
    )
    await db.commit()
    ids = [ready["id"], unverified["id"], stale["id"], catch_all["id"], invalid["id"], role["id"], unsubscribed["id"]]

    response = await client.post(
        f"/api/v1/campaigns/{campaign['id']}/enroll/preflight", json={"source": "ids", "lead_ids": ids}
    )
    assert response.status_code == 200, response.text
    report = response.json()["data"]
    counts = {group["reason"]: group["count"] for group in report["excluded"]}
    assert report["total_selected"] == 7
    assert report["ready_count"] == 1
    assert counts == {
        "not_verified": 1, "stale_verification": 1, "catch_all": 1, "invalid": 1,
        "role_address": 1, "suppressed": 1,
    }
    assert set(report["needs_verification_lead_ids"]) == {unverified["id"], stale["id"]}

    # "Include catch-all anyway" moves that lead to ready.
    loosened = await client.post(
        f"/api/v1/campaigns/{campaign['id']}/enroll/preflight",
        json={"source": "ids", "lead_ids": ids, "rules": {"allow_catch_all": True}},
    )
    assert loosened.json()["data"]["ready_count"] == 2


async def test_preflight_flags_active_elsewhere_and_recently_contacted(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)
    first = await _campaign(client, db, org_id)
    second = await _campaign(client, db, org_id)

    busy = await _lead(client, db)
    enrolled = await client.post(f"/api/v1/campaigns/{first['id']}/enroll", json={"lead_id": busy["id"]})
    assert enrolled.status_code == 201, enrolled.text

    emailed = await _lead(client, db)
    db.add(Email(
        organization_id=org_id, lead_id=uuid.UUID(emailed["id"]), from_email="me@example.com",
        to_email=emailed["email"], subject="Hello", body_html="<p>Hi</p>", current_status="sent",
        sent_at=datetime.now(timezone.utc) - timedelta(days=3),
    ))
    await db.commit()

    report = (await client.post(
        f"/api/v1/campaigns/{second['id']}/enroll/preflight",
        json={"source": "ids", "lead_ids": [busy["id"], emailed["id"]]},
    )).json()["data"]
    counts = {group["reason"]: group["count"] for group in report["excluded"]}
    assert counts == {"active_elsewhere": 1, "recently_contacted": 1}


# ─── Enrollment ──────────────────────────────────────────────────────────────────


async def test_enroll_audience_enrolls_only_ready_leads_and_saves_rules(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)
    campaign = await _campaign(client, db, org_id)
    ready = await _lead(client, db)
    catch_all = await _lead(client, db, verdict="catch_all")
    unverified = await _lead(client, db, verdict=None)

    response = await client.post(
        f"/api/v1/campaigns/{campaign['id']}/enroll/audience",
        json={"source": "ids", "lead_ids": [ready["id"], catch_all["id"], unverified["id"]],
              "rules": {"allow_catch_all": True}},
    )
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    assert result["enrolled_count"] == 2
    assert result["skipped_count"] == 1

    enrolled_ids = set(await db.scalars(
        select(CampaignLead.lead_id).where(CampaignLead.campaign_id == uuid.UUID(campaign["id"]))
    ))
    assert enrolled_ids == {uuid.UUID(ready["id"]), uuid.UUID(catch_all["id"])}

    stored = (await client.get(f"/api/v1/campaigns/{campaign['id']}")).json()["data"]["audience_rules"]
    assert stored["allow_catch_all"] is True and stored["require_verified"] is True


async def test_enroll_audience_from_a_contact_list(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)
    campaign = await _campaign(client, db, org_id)
    lead = await _lead(client, db)
    row = await db.get(Lead, uuid.UUID(lead["id"]))
    await db.refresh(row)
    if row.contact_id is None:
        pytest.skip("Leads created through the API have no contact in this build.")

    created = await client.post("/api/v1/lists", json={"name": f"List {uuid.uuid4().hex[:6]}"})
    assert created.status_code in (200, 201), created.text
    list_id = created.json()["data"]["id"]
    added = await client.post(f"/api/v1/lists/{list_id}/contacts", json={"contact_ids": [str(row.contact_id)]})
    assert added.status_code in (200, 201, 202), added.text

    report = (await client.post(
        f"/api/v1/campaigns/{campaign['id']}/enroll/preflight", json={"source": "list", "source_id": list_id}
    )).json()["data"]
    assert report["total_selected"] == 1
    assert report["ready_count"] == 1


# ─── Send-time gate ──────────────────────────────────────────────────────────────


async def _enroll_and_make_due(client: AsyncClient, db: AsyncSession, campaign: dict, lead: dict) -> uuid.UUID:
    activated = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert activated.status_code == 200, activated.text
    enrolled = await client.post(f"/api/v1/campaigns/{campaign['id']}/enroll", json={"lead_id": lead["id"]})
    assert enrolled.status_code == 201, enrolled.text
    campaign_lead_id = uuid.UUID(enrolled.json()["data"]["id"])
    row = await db.get(CampaignLead, campaign_lead_id)
    row.next_action_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()
    return campaign_lead_id


async def test_unverified_lead_is_held_not_sent(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)
    campaign = await _campaign(client, db, org_id)
    lead = await _lead(client, db, verdict=None)
    campaign_lead_id = await _enroll_and_make_due(client, db, campaign, lead)

    await CampaignSchedulerService(db).execute_step(campaign_lead_id)

    assert await db.scalar(select(Email).where(Email.lead_id == uuid.UUID(lead["id"]))) is None
    row = await db.scalar(
        select(CampaignLead).where(CampaignLead.id == campaign_lead_id).execution_options(populate_existing=True)
    )
    assert row.status == "paused"
    assert row.last_error.startswith("Held: ")
    run = await db.scalar(select(CampaignStepRun).where(CampaignStepRun.campaign_lead_id == campaign_lead_id))
    assert run.status == "scheduled"

    # Resume is refused while the address is still unverified...
    refused = await client.post(f"/api/v1/campaign-leads/{campaign_lead_id}/resume")
    assert refused.status_code == 400, refused.text

    # ...and "resume held" picks the lead back up once it is verified, then it sends.
    lead_row = await db.get(Lead, uuid.UUID(lead["id"]))
    lead_row.email_verification_status = "valid"
    lead_row.email_verified_at = datetime.now(timezone.utc)
    await db.commit()
    resumed = await client.post(f"/api/v1/campaigns/{campaign['id']}/leads/resume-held")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["data"] == {"resumed_count": 1, "still_held_count": 0}

    row = await db.scalar(
        select(CampaignLead).where(CampaignLead.id == campaign_lead_id).execution_options(populate_existing=True)
    )
    row.next_action_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()
    await CampaignSchedulerService(db).execute_step(campaign_lead_id)
    email = await db.scalar(select(Email).where(Email.lead_id == uuid.UUID(lead["id"])))
    assert email is not None and email.current_status == "sent"


async def test_verified_lead_sends_and_legacy_campaign_is_not_gated(client: AsyncClient, db: AsyncSession) -> None:
    registration = await register_user(client)
    org_id = _org_id(registration)

    campaign = await _campaign(client, db, org_id)
    verified = await _lead(client, db)
    campaign_lead_id = await _enroll_and_make_due(client, db, campaign, verified)
    await CampaignSchedulerService(db).execute_step(campaign_lead_id)
    email = await db.scalar(select(Email).where(Email.lead_id == uuid.UUID(verified["id"])))
    assert email is not None and email.current_status == "sent"

    # A campaign created before audience rules existed has none stored: no gate.
    legacy = await _campaign(client, db, org_id)
    from app.models.campaigns.models import Campaign

    legacy_row = await db.get(Campaign, uuid.UUID(legacy["id"]))
    legacy_row.settings = {k: v for k, v in (legacy_row.settings or {}).items() if k != "audience_rules"}
    await db.commit()
    unverified = await _lead(client, db, verdict=None)
    legacy_lead_id = await _enroll_and_make_due(client, db, legacy, unverified)
    await CampaignSchedulerService(db).execute_step(legacy_lead_id)
    email = await db.scalar(select(Email).where(Email.lead_id == uuid.UUID(unverified["id"])))
    assert email is not None and email.current_status == "sent"
