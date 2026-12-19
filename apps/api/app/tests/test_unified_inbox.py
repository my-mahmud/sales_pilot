"""
M2 — the Unified Inbox: tabs, counts, reply from the app, done / snooze,
and linking an unmatched thread to a lead.

Reuses the stubs from `test_inbound_replies.py` (SMTP recorder, LLM stub, no
Celery), so nothing touches a network.
"""

import uuid
from datetime import datetime, timedelta, timezone

from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaigns.models import CampaignLead
from app.models.communication.models import Conversation, Email
from app.models.crm.models import Lead
from app.models.identity.models import Organization
from app.services.communication.inbound_email_service import InboundEmailService
from app.services.communication.inbound_parser import parse_raw_message
from app.tests.conftest import register_user
from app.tests.test_inbound_kinds import _gmail_dsn
from app.tests.test_inbound_replies import (  # noqa: F401 — fixtures are picked up by name
    _RecordingSenderClient,
    _compose_and_send,
    _create_lead,
    _raw_reply,
    configured_sender,
    eager_ai,
    no_background_dispatch,
)


async def _thread_with_reply(client: AsyncClient, db: AsyncSession, *, body="Sounds great, let's talk!"):
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))
    reply_id = f"<{uuid.uuid4().hex}@prospectco.com>"
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id, message_id=reply_id, body=body),
            delivered_to=original.from_email,
        )
    )
    await db.refresh(message)
    return lead, original, message, reply_id


async def _tab(client: AsyncClient, tab: str, **params) -> list[dict]:
    response = await client.get("/api/v1/inbox/conversations", params={"tab": tab, **params})
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _counts(client: AsyncClient) -> dict:
    response = await client.get("/api/v1/inbox/counts")
    assert response.status_code == 200, response.text
    return response.json()["data"]


# ─── Tabs and counts ──────────────────────────────────────────────────────────


async def test_reply_lands_in_needs_reply_and_counts(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    _lead, _original, message, _ = await _thread_with_reply(client, db)

    needs_reply = await _tab(client, "needs_reply")
    assert [c["id"] for c in needs_reply] == [str(message.conversation_id)]
    assert needs_reply[0]["needs_reply"] is True
    assert needs_reply[0]["latest_kind"] == "reply"

    counts = await _counts(client)
    assert counts["needs_reply"] == 1
    assert counts["all"] == 1
    assert counts["bounces"] == 0


async def test_bounce_thread_is_in_bounces_not_needs_reply(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))
    await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(_gmail_dsn(original_message_id=original.external_message_id),
                          delivered_to=original.from_email)
    )

    assert await _tab(client, "needs_reply") == []
    assert await _tab(client, "all") == []
    bounces = await _tab(client, "bounces")
    assert len(bounces) == 1 and bounces[0]["latest_kind"] == "bounce"


async def test_unmatched_tab(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    await db.execute(update(Organization).values(domain="salespilot.app"))
    await db.commit()
    await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            (
                "From: Someone New <someone@newco.example>\r\nTo: sales@salespilot.app\r\n"
                "Subject: Question about pricing\r\nMessage-ID: <h2@newco.example>\r\n\r\nWhat does it cost?"
            ).encode(),
            delivered_to="sales@salespilot.app",
        )
    )
    unmatched = await _tab(client, "unmatched")
    assert len(unmatched) == 1
    assert (await _counts(client))["unmatched"] == 1


async def test_unknown_tab_is_rejected(client: AsyncClient) -> None:
    await register_user(client)
    response = await client.get("/api/v1/inbox/conversations", params={"tab": "nope"})
    assert response.status_code in (400, 422)


# ─── Done / snooze ────────────────────────────────────────────────────────────


async def test_done_clears_needs_reply_and_a_new_reply_reopens(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    _lead, original, message, _ = await _thread_with_reply(client, db)
    conversation_id = str(message.conversation_id)

    response = await client.patch(f"/api/v1/inbox/conversations/{conversation_id}", json={"status": "done"})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["status"] == "done"
    assert await _tab(client, "needs_reply") == []
    assert [c["id"] for c in await _tab(client, "done")] == [conversation_id]

    await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id, body="One more question."),
            delivered_to=original.from_email,
        )
    )
    reopened = await _tab(client, "needs_reply")
    assert [c["id"] for c in reopened] == [conversation_id]
    assert reopened[0]["status"] == "open"


async def test_snooze_hides_until_time_passes(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    _lead, _original, message, _ = await _thread_with_reply(client, db)
    conversation_id = str(message.conversation_id)
    until = (datetime.now(timezone.utc) + timedelta(hours=2)).isoformat()

    response = await client.patch(
        f"/api/v1/inbox/conversations/{conversation_id}", json={"status": "snoozed", "snoozed_until": until}
    )
    assert response.status_code == 200, response.text
    assert await _tab(client, "needs_reply") == []
    assert [c["id"] for c in await _tab(client, "snoozed")] == [conversation_id]

    # Time passes: the snooze ends and the thread is back.
    await db.execute(
        update(Conversation)
        .where(Conversation.id == message.conversation_id)
        .values(snoozed_until=datetime.now(timezone.utc) - timedelta(minutes=1))
    )
    await db.commit()
    assert [c["id"] for c in await _tab(client, "needs_reply")] == [conversation_id]
    assert await _tab(client, "snoozed") == []


async def test_snooze_needs_a_future_time(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    _lead, _original, message, _ = await _thread_with_reply(client, db)
    past = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
    response = await client.patch(
        f"/api/v1/inbox/conversations/{message.conversation_id}", json={"status": "snoozed", "snoozed_until": past}
    )
    assert response.status_code in (400, 422)


# ─── Reply from the app ───────────────────────────────────────────────────────


async def test_reply_from_inbox_threads_under_the_prospect_message(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original, message, reply_id = await _thread_with_reply(client, db)
    _RecordingSenderClient.sent = []

    response = await client.post(
        f"/api/v1/inbox/conversations/{message.conversation_id}/reply",
        json={"body_html": "<p>Great — Tuesday at 10?</p>", "body_text": "Great — Tuesday at 10?"},
    )
    assert response.status_code == 200, response.text
    detail = response.json()["data"]
    assert detail["needs_reply"] is False

    # One SMTP send, to the prospect, threaded under THEIR message, with
    # the whole chain in References, and with no tracking pixel.
    assert len(_RecordingSenderClient.sent) == 1
    wire = _RecordingSenderClient.sent[0]
    assert wire["to_email"] == lead["email"]
    assert wire["subject"] == "Re: Cutting reconciliation time"
    assert wire["in_reply_to"] == reply_id
    assert wire["references"] == [original.external_message_id, reply_id]
    assert "/track/open/" not in (wire["body_html"] or "")

    stored = await db.scalar(
        select(Email).where(Email.source == "manual_reply").execution_options(populate_existing=True)
    )
    assert stored is not None
    assert stored.conversation_id == message.conversation_id
    assert stored.current_status == "sent"
    assert stored.is_open_tracked is False

    outbound = [item for item in detail["items"] if item["direction"] == "outbound"]
    assert len(outbound) == 2 and outbound[-1]["kind"] == "manual_reply"
    assert await _tab(client, "needs_reply") == []


async def test_reply_from_inbox_pauses_running_sequences(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, _original, message, _ = await _thread_with_reply(client, db)
    response = await client.post("/api/v1/campaigns", json={
        "name": "Q1 outreach", "goal": "Book demos",
        "send_days": ["monday", "tuesday", "wednesday", "thursday", "friday"],
        "send_start_hour": 0, "send_end_hour": 23, "daily_send_limit": 50, "requires_approval": False,
    })
    assert response.status_code == 201, response.text
    campaign_id = uuid.UUID(response.json()["data"]["id"])
    lead_row = await db.scalar(select(Lead).where(Lead.id == uuid.UUID(lead["id"])))
    db.add(CampaignLead(
        campaign_id=campaign_id, lead_id=lead_row.id, organization_id=lead_row.organization_id,
        status="in_progress",
    ))
    await db.commit()

    response = await client.post(
        f"/api/v1/inbox/conversations/{message.conversation_id}/reply", json={"body_html": "<p>Thanks!</p>"}
    )
    assert response.status_code == 200, response.text

    row = await db.scalar(
        select(CampaignLead).where(CampaignLead.campaign_id == campaign_id)
        .execution_options(populate_existing=True)
    )
    assert row.status == "paused"


async def test_reply_requires_a_body(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    _lead, _original, message, _ = await _thread_with_reply(client, db)
    response = await client.post(f"/api/v1/inbox/conversations/{message.conversation_id}/reply", json={"body_html": ""})
    assert response.status_code == 422


# ─── Link an unmatched thread to a lead ───────────────────────────────────────


async def test_link_unmatched_thread_to_existing_lead(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    await register_user(client)
    await db.execute(update(Organization).values(domain="salespilot.app"))
    await db.commit()
    real_lead = await _create_lead(client, email="grace.personal@othermail.example")
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            (
                "From: Grace <grace.alt@newco.example>\r\nTo: sales@salespilot.app\r\n"
                "Subject: From my other address\r\nMessage-ID: <alt1@newco.example>\r\n\r\nInterested!"
            ).encode(),
            delivered_to="sales@salespilot.app",
        )
    )
    await db.refresh(message)
    placeholder_id = message.lead_id

    response = await client.post(
        f"/api/v1/inbox/conversations/{message.conversation_id}/link-lead", json={"lead_id": real_lead["id"]}
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["lead_id"] == real_lead["id"]
    assert await _tab(client, "unmatched") == []

    placeholder = await db.scalar(
        select(Lead).where(Lead.id == placeholder_id).execution_options(populate_existing=True)
    )
    assert placeholder.is_archived is True


async def test_sent_tab_links_emails_to_their_thread(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    _lead, _original, message, _ = await _thread_with_reply(client, db)
    await client.post(
        f"/api/v1/inbox/conversations/{message.conversation_id}/reply", json={"body_html": "<p>Thanks!</p>"}
    )
    response = await client.get("/api/v1/emails/outbox")
    assert response.status_code == 200, response.text
    items = response.json()["data"]
    assert {item["source"] for item in items} == {"manual", "manual_reply"}
    assert all(item["conversation_id"] == str(message.conversation_id) for item in items)
