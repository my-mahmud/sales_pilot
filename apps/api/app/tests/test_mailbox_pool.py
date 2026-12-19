"""
M4 safe sending: campaign mailbox pool, sticky mailbox per lead, ramp-up
cap, per-mailbox pacing, List-Unsubscribe headers and the launch checklist.

The SMTP connection test (run when a mailbox is saved) is faked with
`_FakeSMTP`, and the sender client is a recorder, so nothing leaves the
machine. `conftest.py` turns the checklist and pacing off for the other
suites; this one turns them back on where it tests them.
"""

import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.campaigns.models import CampaignLead, CampaignStepRun, EmailTemplate
from app.models.communication.models import Email
from app.models.crm.models import Lead
from app.models.remaining_domains import Integration
from app.repositories.email_template_repository import EmailTemplateRepository
from app.services.campaigns.campaign_scheduler_service import CampaignSchedulerService
from app.services.campaigns.launch_checklist import has_opt_out_line
from app.services.email.mailbox_ramp_up import effective_daily_limit, ramp_up_cap
from app.services.email.sender_client import SendResult, _build_message
from app.tests.conftest import register_user, unique_email
from app.tests.test_sender_mailboxes import _FakeSMTP

pytestmark = pytest.mark.asyncio

OPT_OUT_BODY = (
    "<p>Hi {{ lead.first_name }}, quick idea for {{ lead.company_name }}.</p>"
    "<p>Not relevant? Reply 'no' and I won't follow up.</p>"
)


class _RecordingSender:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, **kwargs):
        self.sent.append(kwargs)
        return SendResult(external_message_id=f"<{uuid.uuid4().hex}@test>", raw_response={})


@pytest.fixture
def sender(monkeypatch) -> _RecordingSender:
    recorder = _RecordingSender()
    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP", _FakeSMTP)
    monkeypatch.setattr("app.services.email.sender_client.smtplib.SMTP_SSL", _FakeSMTP)
    monkeypatch.setattr("app.services.email.email_sending_service.get_sender_client", lambda *a, **k: recorder)
    return recorder


@pytest.fixture
def checklist_on(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "campaign_launch_checklist_enabled", True)
    # The checklist's DNS item looks domains up; answer with a healthy setup
    # instead of going to the network.
    from app.tests.test_monitoring import healthy_dns

    healthy_dns(monkeypatch)


# ─── Helpers ────────────────────────────────────────────────────────────────────


async def _mailbox(client: AsyncClient, name: str, **overrides) -> dict:
    address = f"{name.lower()}-{uuid.uuid4().hex[:6]}@example.com"
    response = await client.post(
        "/api/v1/settings/email-sender/mailboxes",
        json={
            "name": name, "email_address": address, "host": "smtp.example.com", "port": 587,
            "username": address, "password": "correct-horse", "encryption_type": "starttls",
            # Fresh test mailboxes would fail the launch checklist's warm-up
            # item; these tests are about the pool, not warm-up.
            "warmup_confirmed": True, **overrides,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _template(db: AsyncSession, organization_id: str, body_html: str = OPT_OUT_BODY) -> EmailTemplate:
    template = await EmailTemplateRepository(db).create(
        organization_id=uuid.UUID(organization_id), created_by=None, name="Cold",
        template_type="cold_outreach", tone="professional", subject="Idea for {{ lead.company_name }}",
        body_html=body_html, body_text=None, is_active=True,
    )
    await db.commit()
    return template


async def _campaign_with_sequence(client: AsyncClient, template: EmailTemplate, *, steps: int = 2) -> dict:
    response = await client.post(
        "/api/v1/campaigns",
        json={
            "name": f"Pool {uuid.uuid4().hex[:6]}", "requires_approval": False, "respect_send_window": False,
            "daily_send_limit": 500, "audience_rules": {"require_verified": False},
        },
    )
    assert response.status_code == 201, response.text
    campaign = response.json()["data"]
    sequence = (await client.post(f"/api/v1/campaigns/{campaign['id']}/sequences", json={"name": "Main"})).json()["data"]
    for order in range(1, steps + 1):
        step = await client.post(
            f"/api/v1/sequences/{sequence['id']}/steps",
            json={
                "step_type": "email", "content_source": "template", "step_order": order,
                "email_template_id": str(template.id), "delay_days": 0 if order == 1 else 2,
            },
        )
        assert step.status_code == 201, step.text
    return campaign


async def _enroll(client: AsyncClient, campaign_id: str, count: int) -> list[str]:
    ids = []
    for index in range(count):
        lead = await client.post(
            "/api/v1/leads",
            json={"first_name": f"Lead{index}", "last_name": "Test", "email": unique_email("pool"), "company_name": "Acme"},
        )
        assert lead.status_code == 201, lead.text
        enrolled = await client.post(f"/api/v1/campaigns/{campaign_id}/enroll", json={"lead_id": lead.json()["data"]["id"]})
        assert enrolled.status_code == 201, enrolled.text
        ids.append(enrolled.json()["data"]["id"])
    return ids


async def _set_pool(client: AsyncClient, campaign_id: str, *mailbox_ids: str) -> dict:
    response = await client.put(
        f"/api/v1/campaigns/{campaign_id}/mailboxes",
        json={"mailboxes": [{"mailbox_id": mailbox_id, "weight": 1} for mailbox_id in mailbox_ids]},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _run_due(db: AsyncSession, campaign_lead_id: str) -> CampaignLead:
    row = await db.get(CampaignLead, uuid.UUID(campaign_lead_id))
    row.next_action_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    await db.commit()
    await CampaignSchedulerService(db).execute_step(uuid.UUID(campaign_lead_id))
    await db.refresh(row)
    return row


async def _sent_mailboxes(db: AsyncSession, campaign_lead_id: str) -> list[str]:
    rows = await db.scalars(
        select(Email).where(Email.campaign_lead_id == uuid.UUID(campaign_lead_id), Email.sent_at.is_not(None))
        .order_by(Email.sent_at)
    )
    return [(email.personalization_data or {}).get("sender_mailbox_id") for email in rows]


# ─── Pool: split + sticky ───────────────────────────────────────────────────────


async def test_two_mailbox_pool_splits_leads_and_keeps_each_lead_on_one_mailbox(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender, checklist_on
) -> None:
    registration = await register_user(client)
    first = await _mailbox(client, "Alpha")
    second = await _mailbox(client, "Bravo")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=2)
    pool = await _set_pool(client, campaign["id"], first["id"], second["id"])
    assert pool["source"] == "pool" and len(pool["mailboxes"]) == 2

    enrollment_ids = await _enroll(client, campaign["id"], 4)
    activated = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert activated.status_code == 200, activated.text

    for enrollment_id in enrollment_ids:
        await _run_due(db, enrollment_id)
    assignments = {}
    for enrollment_id in enrollment_ids:
        row = await db.get(CampaignLead, uuid.UUID(enrollment_id))
        assignments[enrollment_id] = str(row.assigned_mailbox_id)
    assert sorted(assignments.values()).count(first["id"]) == 2
    assert sorted(assignments.values()).count(second["id"]) == 2

    # Step 2 goes out from the same mailbox as step 1, for every lead.
    for enrollment_id in enrollment_ids:
        await _run_due(db, enrollment_id)
    for enrollment_id in enrollment_ids:
        assert await _sent_mailboxes(db, enrollment_id) == [assignments[enrollment_id]] * 2

    # From address matches the pinned mailbox, and every send carries the
    # unsubscribe headers.
    addresses = {first["id"]: first["email_address"], second["id"]: second["email_address"]}
    assert len(sender.sent) == 8
    for message in sender.sent:
        assert message["from_email"] in addresses.values()
        headers = message["headers"]
        assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        assert "/api/v1/unsubscribe/" in headers["List-Unsubscribe"]
        assert f"<mailto:{message['from_email']}?subject=unsubscribe>" in headers["List-Unsubscribe"]

    pool = (await client.get(f"/api/v1/campaigns/{campaign['id']}/mailboxes")).json()["data"]
    assert {row["mailbox_id"]: row["assigned_leads"] for row in pool["mailboxes"]} == {first["id"]: 2, second["id"]: 2}
    assert {row["mailbox_id"]: row["sent_today"] for row in pool["mailboxes"]} == {first["id"]: 4, second["id"]: 4}

    leads = (await client.get(f"/api/v1/campaigns/{campaign['id']}/leads")).json()["data"]
    assert {row["id"]: row["assigned_mailbox_id"] for row in leads} == assignments


async def test_sticky_lead_waits_for_its_own_full_mailbox_instead_of_switching(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender, monkeypatch
) -> None:
    registration = await register_user(client)
    first = await _mailbox(client, "Alpha")
    second = await _mailbox(client, "Bravo")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=2)
    await _set_pool(client, campaign["id"], first["id"], second["id"])
    [enrollment_id] = await _enroll(client, campaign["id"], 1)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    await _run_due(db, enrollment_id)
    row = await db.get(CampaignLead, uuid.UUID(enrollment_id))
    pinned = str(row.assigned_mailbox_id)

    # Ramp-up allows one email a day: the pinned mailbox is now full.
    monkeypatch.setattr(get_settings(), "mailbox_ramp_up_schedule", [1])
    row = await _run_due(db, enrollment_id)

    assert str(row.assigned_mailbox_id) == pinned
    assert row.status == "in_progress"
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    assert row.next_action_at >= tomorrow
    run = await db.scalar(
        select(CampaignStepRun).where(
            CampaignStepRun.campaign_lead_id == row.id, CampaignStepRun.sequence_step_id == row.next_step_id
        )
    )
    assert run.status == "scheduled" and run.retry_count == 0
    assert "cap" in run.error_message
    assert await _sent_mailboxes(db, enrollment_id) == [pinned]


async def test_new_lead_defers_to_tomorrow_when_every_pool_mailbox_is_full(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "mailbox_ramp_up_schedule", [1])
    registration = await register_user(client)
    only = await _mailbox(client, "Alpha")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await _set_pool(client, campaign["id"], only["id"])
    first_id, second_id = await _enroll(client, campaign["id"], 2)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    assert (await _run_due(db, first_id)).status == "completed"
    second = await _run_due(db, second_id)
    assert second.status == "enrolled"
    assert second.assigned_mailbox_id is None  # never sent, so never pinned
    tomorrow = (datetime.now(timezone.utc) + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    assert second.next_action_at >= tomorrow
    failed = await db.scalar(select(Email).where(Email.campaign_lead_id == uuid.UUID(second_id)))
    assert failed is None  # deferred before any email was produced
    assert len(sender.sent) == 1


async def test_lead_pinned_to_a_paused_mailbox_is_held(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender
) -> None:
    registration = await register_user(client)
    first = await _mailbox(client, "Alpha")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=2)
    await _set_pool(client, campaign["id"], first["id"])
    [enrollment_id] = await _enroll(client, campaign["id"], 1)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    await _run_due(db, enrollment_id)

    paused = await client.patch(f"/api/v1/settings/email-sender/mailboxes/{first['id']}", json={"is_active": False})
    assert paused.status_code == 200, paused.text
    row = await _run_due(db, enrollment_id)
    assert row.status == "paused"
    assert row.last_error.startswith("Held: ")
    assert len(sender.sent) == 1


async def test_campaign_without_pool_falls_back_to_its_single_sender_mailbox(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender
) -> None:
    registration = await register_user(client)
    await _mailbox(client, "Default")
    dedicated = await _mailbox(client, "Dedicated")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await client.patch(f"/api/v1/campaigns/{campaign['id']}", json={"sender_mailbox_id": dedicated["id"]})
    [enrollment_id] = await _enroll(client, campaign["id"], 1)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    row = await _run_due(db, enrollment_id)
    assert str(row.assigned_mailbox_id) == dedicated["id"]
    assert await _sent_mailboxes(db, enrollment_id) == [dedicated["id"]]
    pool = (await client.get(f"/api/v1/campaigns/{campaign['id']}/mailboxes")).json()["data"]
    assert pool["source"] == "campaign_mailbox"


async def test_pool_rejects_unknown_mailbox(client: AsyncClient, db: AsyncSession, sender: _RecordingSender) -> None:
    registration = await register_user(client)
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    response = await client.put(
        f"/api/v1/campaigns/{campaign['id']}/mailboxes",
        json={"mailboxes": [{"mailbox_id": str(uuid.uuid4()), "weight": 1}]},
    )
    assert response.status_code == 400, response.text


# ─── Pacing ─────────────────────────────────────────────────────────────────────


async def test_pacing_spaces_sends_from_one_mailbox_by_two_to_eight_minutes(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender, monkeypatch
) -> None:
    monkeypatch.setattr(get_settings(), "campaign_pacing_min_seconds", 120)
    monkeypatch.setattr(get_settings(), "campaign_pacing_max_seconds", 480)
    registration = await register_user(client)
    only = await _mailbox(client, "Alpha")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await _set_pool(client, campaign["id"], only["id"])
    first_id, second_id = await _enroll(client, campaign["id"], 2)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    before = datetime.now(timezone.utc)
    assert (await _run_due(db, first_id)).status == "completed"
    second = await _run_due(db, second_id)

    assert second.status == "enrolled"
    assert before + timedelta(seconds=115) <= second.next_action_at <= datetime.now(timezone.utc) + timedelta(seconds=485)
    run = await db.scalar(select(CampaignStepRun).where(CampaignStepRun.campaign_lead_id == second.id))
    assert run.status == "scheduled" and run.retry_count == 0
    assert run.error_message.startswith("Pacing")
    assert len(sender.sent) == 1

    # Once the slot comes round, the second lead sends.
    mailbox = await db.get(Integration, uuid.UUID(only["id"]))
    await db.refresh(mailbox)
    mailbox.config = {**mailbox.config, "next_send_at": (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()}
    await db.commit()
    assert (await _run_due(db, second_id)).status == "completed"
    assert len(sender.sent) == 2


# ─── Ramp-up ────────────────────────────────────────────────────────────────────


def _fake_mailbox(*, age_days: int, **config) -> SimpleNamespace:
    return SimpleNamespace(config=config, created_at=datetime.now(timezone.utc) - timedelta(days=age_days))


def test_ramp_up_climbs_week_by_week_then_hands_over_to_the_daily_limit() -> None:
    assert ramp_up_cap(_fake_mailbox(age_days=0)) == 10
    assert ramp_up_cap(_fake_mailbox(age_days=8)) == 20
    assert ramp_up_cap(_fake_mailbox(age_days=15)) == 35
    assert ramp_up_cap(_fake_mailbox(age_days=22)) == 50
    assert ramp_up_cap(_fake_mailbox(age_days=29)) is None
    assert effective_daily_limit(_fake_mailbox(age_days=0, daily_send_limit=40)) == 10
    assert effective_daily_limit(_fake_mailbox(age_days=29, daily_send_limit=40)) == 40
    assert effective_daily_limit(_fake_mailbox(age_days=0, daily_send_limit=5)) == 5
    assert effective_daily_limit(_fake_mailbox(age_days=0, daily_send_limit=40, ramp_up_enabled=False)) == 40


async def test_mailbox_api_reports_ramp_up_and_can_switch_it_off(client: AsyncClient, sender: _RecordingSender) -> None:
    await register_user(client)
    mailbox = await _mailbox(client, "Alpha", daily_send_limit=80)
    assert mailbox["ramp_up_enabled"] is True
    assert mailbox["ramp_up_daily_cap"] == 10
    assert mailbox["effective_daily_limit"] == 10

    updated = await client.patch(
        f"/api/v1/settings/email-sender/mailboxes/{mailbox['id']}", json={"ramp_up_enabled": False}
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["ramp_up_enabled"] is False and data["ramp_up_daily_cap"] is None
    assert data["effective_daily_limit"] == 80


# ─── List-Unsubscribe ───────────────────────────────────────────────────────────


def test_list_unsubscribe_headers_reach_the_wire_message() -> None:
    message = _build_message(
        from_email="a@example.com", from_name="A", to_email="b@example.com", to_name=None, reply_to=None,
        subject="Hi", body_html="<p>Hi</p>", body_text="Hi", message_id="<1@test>",
        headers={
            "List-Unsubscribe": "<https://api.example.com/api/v1/unsubscribe/t>, <mailto:a@example.com?subject=unsubscribe>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            "From": "attacker@example.com",  # structural headers can't be overridden
        },
    )
    assert message["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert message["List-Unsubscribe"].startswith("<https://api.example.com/api/v1/unsubscribe/t>")
    assert message.get_all("From") == ["A <a@example.com>"]


async def test_one_click_unsubscribe_from_the_header_url_suppresses_the_lead(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender
) -> None:
    registration = await register_user(client)
    only = await _mailbox(client, "Alpha")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await _set_pool(client, campaign["id"], only["id"])
    [enrollment_id] = await _enroll(client, campaign["id"], 1)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    row = await _run_due(db, enrollment_id)

    header = sender.sent[0]["headers"]["List-Unsubscribe"]
    https_url = header.split(",")[0].strip().strip("<>")
    # What Gmail/Yahoo do on their own "Unsubscribe" button (RFC 8058).
    response = await client.post(
        urlparse(https_url).path, content="List-Unsubscribe=One-Click",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    assert response.status_code == 200, response.text
    lead = await db.get(Lead, row.lead_id)
    await db.refresh(lead)
    assert lead.status == "unsubscribed"


# ─── Launch checklist ───────────────────────────────────────────────────────────


def test_opt_out_line_detection() -> None:
    assert has_opt_out_line("<p>Not relevant? Reply 'no' and I won't follow up.</p>")
    assert has_opt_out_line(None, "If you'd rather not hear from me, just say so and I'll stop emailing.")
    assert has_opt_out_line("Click here to unsubscribe")
    assert not has_opt_out_line("<p>Hi there, do you have 15 minutes on Tuesday?</p>", None)


async def test_launch_checklist_blocks_activation_until_it_passes(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender, checklist_on
) -> None:
    registration = await register_user(client)
    org_id = registration["data"]["organization_id"]
    template = await _template(db, org_id, body_html="<p>Hi {{ lead.first_name }}, 15 minutes on Tuesday?</p>")
    campaign = await _campaign_with_sequence(client, template, steps=1)

    checklist = (await client.get(f"/api/v1/campaigns/{campaign['id']}/launch-checklist")).json()["data"]
    assert checklist["ready"] is False
    assert {item["key"]: item["passed"] for item in checklist["items"]} == {
        "mailboxes": False, "dns": True, "warmup": True, "opt_out_line": False, "enrolled_leads": False,
    }
    refused = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert refused.status_code == 400, refused.text
    assert (await client.get(f"/api/v1/campaigns/{campaign['id']}")).json()["data"]["status"] == "draft"

    # Fix each item.
    mailbox = await _mailbox(client, "Alpha")
    await _set_pool(client, campaign["id"], mailbox["id"])
    template.body_html = OPT_OUT_BODY
    await db.commit()
    await _enroll(client, campaign["id"], 1)

    checklist = (await client.get(f"/api/v1/campaigns/{campaign['id']}/launch-checklist")).json()["data"]
    assert checklist["ready"] is True, checklist
    activated = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert activated.status_code == 200, activated.text


async def test_paused_pool_mailbox_fails_the_checklist(
    client: AsyncClient, db: AsyncSession, sender: _RecordingSender, checklist_on
) -> None:
    registration = await register_user(client)
    active = await _mailbox(client, "Alpha")
    paused = await _mailbox(client, "Bravo")
    await client.patch(f"/api/v1/settings/email-sender/mailboxes/{paused['id']}", json={"is_active": False})
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await _set_pool(client, campaign["id"], active["id"], paused["id"])
    await _enroll(client, campaign["id"], 1)

    checklist = (await client.get(f"/api/v1/campaigns/{campaign['id']}/launch-checklist")).json()["data"]
    mailboxes = next(item for item in checklist["items"] if item["key"] == "mailboxes")
    assert mailboxes["passed"] is False
    assert paused["email_address"] in mailboxes["detail"]
    assert (await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")).status_code == 400
