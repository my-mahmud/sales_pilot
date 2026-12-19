"""
End-to-end coverage for the inbound reply pipeline and the open-tracking
correctness fixes.

Three behaviours this suite exists to pin down, each of which was broken:

1. **An email is not "opened" because it was sent.** The stored body must
   carry no tracking pixel, so rendering it in the CRM cannot fabricate an
   open, and the status must stay `sent` until a genuine third-party fetch
   of the pixel happens.
2. **A reply reaches the system and lands on the right thread.** Matching is
   driven by RFC 5322 `In-Reply-To`/`References`, so a reply attaches to the
   exact Email it answers and never spawns a parallel conversation.
3. **Nothing is fabricated.** Re-delivering the same reply is a no-op, an
   out-of-office autoresponder is not treated as the prospect speaking, and
   an uninterested reply triggers no meeting automation.

As in `test_inbox.py`, the SMTP client, the IMAP client and the LLM are all
stubbed — this suite never touches a real network.
"""

import json
import uuid
from datetime import datetime, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.communication.models import Conversation, Email, EmailEvent, Message
from app.services.communication.imap_client import FetchedMessage, FetchResult
from app.services.communication.inbound_parser import parse_raw_message, strip_quoted_reply
from app.tests.ai_fakes import FakeChatModel
from app.tests.conftest import register_user

# No module-level `pytest.mark.asyncio`: `asyncio_mode = "auto"` in
# pyproject.toml already drives the async tests, and marking the sync
# ones here (the pure parser/OAuth-URL cases) only emits warnings.

_ORG_SEND_ADDRESS = "sales@salespilot.app"
_PROSPECT = "grace@prospectco.com"


# ─── Stubs ────────────────────────────────────────────────────────────────────


class _RecordingSenderClient:
    """Captures exactly what was handed to SMTP, which is the only way to
    assert the wire body differs from the stored body."""

    sent: list[dict] = []

    async def send(self, **kwargs):
        from app.services.email.sender_client import SendResult

        _RecordingSenderClient.sent.append(kwargs)
        return SendResult(external_message_id=f"<{uuid.uuid4().hex}@test>", raw_response={})


class _StubLLM:
    def __init__(self) -> None:
        self.classification_response: dict = {
            "classification": "interested", "confidence": 0.9, "suggested_action": "Propose times.",
        }
        self.model = FakeChatModel(responder=self._respond)

    def _respond(self, system_prompt: str, _user_prompt: str) -> str:
        if "reply classifier" in system_prompt:
            return json.dumps(self.classification_response)
        if "replying to a prospect" in system_prompt:
            return json.dumps(
                {
                    "subject": "Re: Cutting reconciliation time",
                    "body_html": "<p>Great — how about Tuesday?</p>",
                    "body_text": "Great — how about Tuesday?",
                }
            )
        if "scheduling assistant" in system_prompt:
            return json.dumps({"wants_meeting": True, "proposed_times": [], "duration_minutes": 30, "notes": None})
        return json.dumps({})


@pytest.fixture
def eager_ai(monkeypatch) -> _StubLLM:
    stub = _StubLLM()
    monkeypatch.setattr(get_settings(), "ai_execute_jobs_eagerly", True)
    monkeypatch.setattr("app.agents.base.get_chat_model", lambda *a, **k: stub.model)
    return stub


@pytest.fixture(autouse=True)
def configured_sender(monkeypatch):
    _RecordingSenderClient.sent = []
    monkeypatch.setattr(get_settings(), "outreach_smtp_host", "smtp.test.local")
    monkeypatch.setattr(get_settings(), "outreach_smtp_password", "test-password")
    monkeypatch.setattr(
        "app.services.email.email_sending_service.get_sender_client",
        lambda *a, **k: _RecordingSenderClient(),
    )


@pytest.fixture(autouse=True)
def no_background_dispatch(monkeypatch):
    """Celery is not running in tests. Every `apply_async` in the inbound
    path is a hand-off whose *body* is exercised directly by the tests that
    care, so swallowing the dispatch keeps the rest from erroring on a
    missing broker."""
    monkeypatch.setattr(
        "app.workers.inbox_tasks.process_interested_reply.apply_async", lambda *a, **k: None
    )
    monkeypatch.setattr(
        "app.workers.inbox_tasks.finalize_reply_classification.apply_async", lambda *a, **k: None
    )


# ─── Helpers ──────────────────────────────────────────────────────────────────


async def _create_lead(client: AsyncClient, email: str = _PROSPECT) -> dict:
    response = await client.post(
        "/api/v1/leads",
        json={
            "first_name": "Grace", "last_name": "Hopper", "email": email,
            "job_title": "VP Engineering", "company_name": "Acme Corp",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


async def _compose_and_send(client: AsyncClient, lead_id: str, *, subject="Cutting reconciliation time") -> dict:
    response = await client.post(
        f"/api/v1/leads/{lead_id}/emails/compose",
        json={
            "subject": subject,
            "body_html": "<p>Hi Grace, worth a look?</p>",
            "body_text": "Hi Grace, worth a look?",
            "to_email": _PROSPECT,
            "send_now": True,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]


def _raw_reply(
    *, in_reply_to: str | None = None, references: list[str] | None = None,
    message_id: str | None = None, body: str = "Sounds great, let's talk!",
    extra_headers: str = "", to: str = _ORG_SEND_ADDRESS,
) -> bytes:
    headers = [
        f"From: Grace Hopper <{_PROSPECT}>",
        f"To: {to}",
        "Subject: Re: Cutting reconciliation time",
        f"Message-ID: {message_id or f'<{uuid.uuid4().hex}@prospectco.com>'}",
        "Content-Type: text/plain; charset=utf-8",
    ]
    if in_reply_to:
        headers.append(f"In-Reply-To: {in_reply_to}")
    if references:
        headers.append("References: " + " ".join(references))
    if extra_headers:
        headers.append(extra_headers)
    return ("\r\n".join(headers) + "\r\n\r\n" + body).encode()


# ─── 1. Open tracking must reflect real opens ─────────────────────────────────


async def test_sent_email_stores_body_without_tracking_pixel(client: AsyncClient, db: AsyncSession) -> None:
    """The stored body is what the CRM renders. If it contains the pixel,
    simply viewing the lead records an open — the original bug."""
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])

    row = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))
    assert "/api/v1/track/open/" not in row.body_html

    # ...but the message actually handed to SMTP *is* instrumented, so real
    # open tracking still works for the recipient.
    wire_html = _RecordingSenderClient.sent[-1]["body_html"]
    assert "/api/v1/track/open/" in wire_html
    assert row.tracking_pixel_id in wire_html


async def test_status_is_sent_until_a_real_open_arrives(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    assert sent["current_status"] == "sent"

    row = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))
    assert row.current_status == "sent"

    # A genuine third-party fetch (a mail client rendering the image).
    opened = await client.get(
        f"/api/v1/track/open/{row.tracking_pixel_id}.png",
        headers={"user-agent": "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Safari/605.1.15"},
    )
    assert opened.status_code == 200

    await db.refresh(row)
    assert row.current_status == "opened"


async def test_pixel_fetched_from_our_own_ui_is_ignored(client: AsyncClient, db: AsyncSession) -> None:
    """Defense in depth: even if instrumented HTML somehow reaches a CRM
    page, a same-origin referer must not count as the recipient opening."""
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    row = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    response = await client.get(
        f"/api/v1/track/open/{row.tracking_pixel_id}.png",
        headers={
            "user-agent": "Mozilla/5.0 (Macintosh) AppleWebKit/605.1.15 Safari/605.1.15",
            "referer": f"{get_settings().frontend_url}/leads/{lead['id']}",
        },
    )
    assert response.status_code == 200  # the pixel still serves, silently

    await db.refresh(row)
    assert row.current_status == "sent"
    open_events = await db.scalar(
        select(func.count()).select_from(EmailEvent).where(
            EmailEvent.email_id == row.id, EmailEvent.event_type == "opened"
        )
    )
    assert open_events == 0


# ─── 2. RFC 5322 parsing ──────────────────────────────────────────────────────


def test_parse_raw_message_extracts_threading_headers() -> None:
    parent = "<parent@salespilot.app>"
    grandparent = "<grandparent@salespilot.app>"
    parsed = parse_raw_message(
        _raw_reply(in_reply_to=parent, references=[grandparent, parent], message_id="<reply@prospectco.com>")
    )
    assert parsed.in_reply_to == parent
    assert parsed.references == [grandparent, parent]
    assert parsed.external_message_id == "<reply@prospectco.com>"
    assert parsed.from_email == _PROSPECT


def test_parse_raw_message_prefers_delivered_to_over_to_header() -> None:
    """A reply can arrive via alias/Cc/forwarding, in which case the `To`
    header names someone else and address-based tenant resolution would
    match the wrong mailbox."""
    parsed = parse_raw_message(_raw_reply(to="someone-else@elsewhere.com"), delivered_to=_ORG_SEND_ADDRESS)
    assert parsed.to_email == _ORG_SEND_ADDRESS


def test_quoted_original_is_stripped_from_reply_body() -> None:
    body = (
        "Yes, very interested.\n"
        "\n"
        "On Mon, 3 Aug 2026 at 09:30, Sales <sales@salespilot.app> wrote:\n"
        "> Hi Grace, worth a look?\n"
        "> Our platform cuts reconciliation time by 80%.\n"
    )
    assert strip_quoted_reply(body) == "Yes, very interested."


def test_html_only_reply_still_yields_body_text() -> None:
    raw = (
        f"From: Grace <{_PROSPECT}>\r\n"
        f"To: {_ORG_SEND_ADDRESS}\r\n"
        "Subject: Re: hello\r\n"
        "Message-ID: <html-only@prospectco.com>\r\n"
        'Content-Type: text/html; charset="utf-8"\r\n'
        "\r\n"
        "<p>Interested, let's talk.</p>"
    ).encode()
    parsed = parse_raw_message(raw)
    assert "Interested, let's talk." in parsed.body_text


def test_out_of_office_is_flagged_as_auto_response() -> None:
    parsed = parse_raw_message(_raw_reply(extra_headers="Auto-Submitted: auto-replied"))
    assert parsed.auto_response_type == "out_of_office"

    human = parse_raw_message(_raw_reply())
    assert human.auto_response_type is None


# ─── 3. Threading: a reply lands on the email it answers ──────────────────────


async def test_reply_attaches_to_original_email_and_marks_it_replied(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])

    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))
    assert original.external_message_id

    from app.services.communication.inbound_email_service import InboundEmailService

    parsed = parse_raw_message(
        _raw_reply(in_reply_to=original.external_message_id), delivered_to=original.from_email
    )
    message = await InboundEmailService(db).ingest_parsed_reply(parsed)

    assert message is not None
    assert message.in_reply_to_email_id == original.id
    assert message.conversation_id == original.conversation_id

    await db.refresh(original)
    assert original.current_status == "replied"

    replied_events = await db.scalar(
        select(func.count()).select_from(EmailEvent).where(
            EmailEvent.email_id == original.id, EmailEvent.event_type == "replied"
        )
    )
    assert replied_events == 1


async def test_reply_does_not_create_a_second_conversation(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    from app.services.communication.inbound_email_service import InboundEmailService

    await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id), delivered_to=original.from_email
        )
    )

    conversations = await db.scalar(
        select(func.count()).select_from(Conversation).where(Conversation.lead_id == uuid.UUID(lead["id"]))
    )
    assert conversations == 1


async def test_redelivered_reply_is_idempotent(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    from app.services.communication.inbound_email_service import InboundEmailService

    raw = _raw_reply(in_reply_to=original.external_message_id, message_id="<dupe@prospectco.com>")
    service = InboundEmailService(db)
    first = await service.ingest_parsed_reply(parse_raw_message(raw, delivered_to=original.from_email))
    second = await service.ingest_parsed_reply(parse_raw_message(raw, delivered_to=original.from_email))

    assert first.id == second.id
    messages = await db.scalar(
        select(func.count()).select_from(Message).where(Message.external_message_id == "<dupe@prospectco.com>")
    )
    assert messages == 1
    replied_events = await db.scalar(
        select(func.count()).select_from(EmailEvent).where(
            EmailEvent.email_id == original.id, EmailEvent.event_type == "replied"
        )
    )
    assert replied_events == 1


async def test_follow_up_send_carries_threading_headers(client: AsyncClient, db: AsyncSession) -> None:
    """Without these headers the prospect's client starts a new thread and
    their reply arrives with nothing to match against."""
    await register_user(client)
    lead = await _create_lead(client)
    first = await _compose_and_send(client, lead["id"], subject="First touch")
    second = await _compose_and_send(client, lead["id"], subject="Second touch")

    first_row = await db.scalar(select(Email).where(Email.id == uuid.UUID(first["id"])))
    second_call = _RecordingSenderClient.sent[-1]

    assert second_call["in_reply_to"] == first_row.external_message_id
    assert first_row.external_message_id in second_call["references"]
    assert second["id"] != first["id"]


async def test_out_of_office_reply_is_not_sent_to_the_classifier(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    from app.services.communication.inbound_email_service import InboundEmailService

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(
                in_reply_to=original.external_message_id,
                extra_headers="Auto-Submitted: auto-replied",
                body="I am out of the office until September.",
            ),
            delivered_to=original.from_email,
        )
    )
    await db.refresh(message)
    # Classified at ingest as out_of_office — never routed through the LLM,
    # which would have returned "interested" from the stub above.
    assert message.reply_classification == "out_of_office"


# ─── 4. IMAP polling ──────────────────────────────────────────────────────────


class _StubImapClient:
    def __init__(self, result: FetchResult) -> None:
        self.result = result
        self.requested_since: list[int] = []

    async def fetch_since(self, since_uid: int) -> FetchResult:
        self.requested_since.append(since_uid)
        return self.result


async def _connect_inbound_mailbox(client: AsyncClient, monkeypatch) -> str:
    monkeypatch.setattr(
        "app.services.email.email_sender_settings_service.test_smtp_connection",
        lambda **kwargs: _noop(),
    )
    monkeypatch.setattr(
        "app.services.email.email_sender_settings_service.test_imap_connection",
        lambda **kwargs: _noop(),
    )
    response = await client.post(
        "/api/v1/settings/email-sender/mailboxes",
        json={
            "name": "Outreach", "email_address": _ORG_SEND_ADDRESS,
            "host": "smtp.test.local", "port": 587, "username": _ORG_SEND_ADDRESS,
            "password": "app-password", "encryption_type": "starttls",
            "inbound_enabled": True, "imap_host": "imap.test.local",
            "imap_port": 993, "imap_encryption": "ssl",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["data"]["id"]


async def _noop():
    return None


async def test_first_poll_establishes_baseline_without_importing_history(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    """Connecting a mailbox with years of mail must not import all of it as
    replies — polling starts observing from the moment it is switched on."""
    await register_user(client)
    mailbox_id = await _connect_inbound_mailbox(client, monkeypatch)

    from app.services.communication.inbound_polling_service import InboundPollingService

    stub = _StubImapClient(
        FetchResult(
            messages=[FetchedMessage(uid=900, raw=_raw_reply())],
            uid_validity=42, highest_uid=900,
        )
    )
    monkeypatch.setattr(InboundPollingService, "_build_client", lambda self, mailbox, config: stub)

    service = InboundPollingService(db)
    ingested = await service.poll_mailbox(uuid.UUID(mailbox_id))

    assert ingested == 0
    messages = await db.scalar(select(func.count()).select_from(Message))
    assert messages == 0

    from app.repositories.integration_repository import IntegrationRepository

    mailbox = await IntegrationRepository(db).get_by_id_unscoped(uuid.UUID(mailbox_id))
    assert mailbox.config["inbound_last_uid"] == 900
    assert mailbox.config["inbound_uid_validity"] == 42


async def test_second_poll_ingests_new_mail_and_advances_cursor(
    client: AsyncClient, db: AsyncSession, monkeypatch, eager_ai
) -> None:
    await register_user(client)
    mailbox_id = await _connect_inbound_mailbox(client, monkeypatch)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    from app.repositories.integration_repository import IntegrationRepository
    from app.services.communication.inbound_polling_service import InboundPollingService

    # Pretend a baseline was already established.
    repo = IntegrationRepository(db)
    mailbox = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    config = dict(mailbox.config)
    config.update(inbound_last_uid=100, inbound_uid_validity=42)
    await repo.update(mailbox, {"config": config}, updated_by=None)
    await db.commit()

    stub = _StubImapClient(
        FetchResult(
            messages=[
                FetchedMessage(uid=101, raw=_raw_reply(in_reply_to=original.external_message_id)),
            ],
            uid_validity=42, highest_uid=101,
        )
    )
    monkeypatch.setattr(InboundPollingService, "_build_client", lambda self, mb, cfg: stub)

    ingested = await InboundPollingService(db).poll_mailbox(uuid.UUID(mailbox_id))

    assert ingested == 1
    assert stub.requested_since == [100]
    stored = await db.scalar(select(Message).where(Message.lead_id == uuid.UUID(lead["id"])))
    assert stored is not None
    assert stored.in_reply_to_email_id == original.id

    refreshed = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    assert refreshed.config["inbound_last_uid"] == 101


async def test_uid_validity_change_rebaselines_instead_of_replaying(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await register_user(client)
    mailbox_id = await _connect_inbound_mailbox(client, monkeypatch)

    from app.repositories.integration_repository import IntegrationRepository
    from app.services.communication.inbound_polling_service import InboundPollingService

    repo = IntegrationRepository(db)
    mailbox = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    config = dict(mailbox.config)
    config.update(inbound_last_uid=500, inbound_uid_validity=42)
    await repo.update(mailbox, {"config": config}, updated_by=None)
    await db.commit()

    stub = _StubImapClient(
        FetchResult(
            messages=[FetchedMessage(uid=7, raw=_raw_reply())],
            uid_validity=99,  # server renumbered the mailbox
            highest_uid=7,
        )
    )
    monkeypatch.setattr(InboundPollingService, "_build_client", lambda self, mb, cfg: stub)

    ingested = await InboundPollingService(db).poll_mailbox(uuid.UUID(mailbox_id))

    assert ingested == 0
    refreshed = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    assert refreshed.config["inbound_uid_validity"] == 99
    assert refreshed.config["inbound_last_uid"] == 7


async def test_poll_failure_is_recorded_and_does_not_raise(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    """One tenant's expired app password must not abort the sweep."""
    await register_user(client)
    mailbox_id = await _connect_inbound_mailbox(client, monkeypatch)

    from app.exceptions.errors import InboundMailError
    from app.repositories.integration_repository import IntegrationRepository
    from app.services.communication.inbound_polling_service import InboundPollingService

    class _FailingClient:
        async def fetch_since(self, since_uid: int):
            raise InboundMailError("IMAP login failed: invalid credentials")

    monkeypatch.setattr(InboundPollingService, "_build_client", lambda self, mb, cfg: _FailingClient())

    ingested = await InboundPollingService(db).poll_mailbox(uuid.UUID(mailbox_id))
    assert ingested == 0

    mailbox = await IntegrationRepository(db).get_by_id_unscoped(uuid.UUID(mailbox_id))
    assert "invalid credentials" in mailbox.config["inbound_last_error"]


# ─── 5. Google Calendar OAuth ─────────────────────────────────────────────────


async def test_callback_connects_without_relying_on_the_session_cookie(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    """Google's redirect is cross-site; the session cookie may not survive
    it. The signed state must be sufficient on its own."""
    registration = await register_user(client)
    user_id = registration["data"]["id"]
    organization_id = registration["data"]["organization_id"]

    from app.security.tokens import create_oauth_state_token
    from app.services.calendar.google_oauth import GoogleTokenSet

    monkeypatch.setattr(
        "app.services.calendar.calendar_integration_service.exchange_code_for_tokens",
        lambda code: GoogleTokenSet(
            access_token="access-token", refresh_token="refresh-token",
            expires_at=datetime.now(timezone.utc), scopes=["calendar.events"],
            account_email="rep@salespilot.app",
        ),
    )

    state = create_oauth_state_token(user_id, organization_id, "nonce-value")

    bare = AsyncClient(transport=client._transport, base_url="http://test")
    response = await bare.get(
        "/api/v1/integrations/google-calendar/callback",
        params={"code": "auth-code", "state": state},
        follow_redirects=False,
    )
    assert response.status_code in (302, 307)
    assert "calendar_connected=1" in response.headers["location"]

    status = await client.get("/api/v1/integrations/google-calendar")
    assert status.json()["data"]["is_connected"] is True


async def test_callback_rejects_a_forged_state(client: AsyncClient) -> None:
    await register_user(client)
    response = await client.get(
        "/api/v1/integrations/google-calendar/callback",
        params={"code": "auth-code", "state": "not-a-real-token"},
        follow_redirects=False,
    )
    assert "calendar_error=invalid_state" in response.headers["location"]


async def test_user_cancelling_consent_is_reported_distinctly(client: AsyncClient) -> None:
    await register_user(client)
    response = await client.get(
        "/api/v1/integrations/google-calendar/callback",
        params={"error": "access_denied"},
        follow_redirects=False,
    )
    assert "calendar_error=access_denied" in response.headers["location"]


def test_authorization_url_does_not_request_incremental_scopes(monkeypatch) -> None:
    """`include_granted_scopes` is what made oauthlib reject the token
    exchange for any account that had previously authorized this client."""
    settings = get_settings()
    monkeypatch.setattr(settings, "google_calendar_client_id", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(settings, "google_calendar_client_secret", "client-secret")

    from app.services.calendar.google_oauth import build_authorization_url

    url = build_authorization_url("state-token")
    assert "include_granted_scopes" not in url
    assert "access_type=offline" in url
    assert "prompt=consent" in url


# ─── 6. Automation gating ─────────────────────────────────────────────────────


async def test_not_interested_reply_triggers_no_meeting_automation(
    client: AsyncClient, db: AsyncSession, eager_ai, monkeypatch
) -> None:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    eager_ai.classification_response = {
        "classification": "not_interested", "confidence": 0.95, "suggested_action": "Close out.",
    }

    dispatched: list[tuple] = []
    monkeypatch.setattr(
        "app.workers.inbox_tasks.process_interested_reply.apply_async",
        lambda *args, **kwargs: dispatched.append((args, kwargs)),
    )

    from app.services.communication.inbound_email_service import InboundEmailService

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id, body="Not for us, thanks."),
            delivered_to=original.from_email,
        )
    )
    await db.refresh(message)

    assert message.reply_classification == "not_interested"
    assert dispatched == []
    meetings = await db.scalar(select(func.count()).select_from(Conversation))
    assert meetings >= 1  # conversation exists, but no meeting was proposed


async def test_interested_reply_without_connected_calendar_proposes_nothing(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    """No calendar means no real availability — the automation must stop
    rather than invent times it cannot honour."""
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    from app.models.communication.models import Meeting
    from app.services.communication.inbound_email_service import InboundEmailService
    from app.services.communication.reply_automation_service import ReplyAutomationService

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id), delivered_to=original.from_email
        )
    )
    await db.refresh(message)
    assert message.reply_classification == "interested"

    await ReplyAutomationService(db).handle_interested_reply(message.organization_id, message.id)

    confirmed = await db.scalar(
        select(func.count()).select_from(Meeting).where(Meeting.status == "confirmed")
    )
    assert confirmed == 0
    # And nothing extra was sent.
    assert len(_RecordingSenderClient.sent) == 1


async def test_interested_reply_raises_an_instant_alert(
    client: AsyncClient, db: AsyncSession, eager_ai, monkeypatch
) -> None:
    """M5: an interested reply notifies the lead's owner in the app and by
    email straight away."""
    from app.models.remaining_domains import Notification
    from app.services.communication.inbound_email_service import InboundEmailService

    emailed: list[dict] = []

    async def fake_send_email(**kwargs) -> None:
        emailed.append(kwargs)

    monkeypatch.setattr("app.services.email_service.send_email", fake_send_email)
    monkeypatch.setattr("app.workers.inbox_tasks.process_interested_reply.apply_async", lambda *a, **k: None)
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(_raw_reply(in_reply_to=original.external_message_id), delivered_to=original.from_email)
    )
    await db.refresh(message)
    assert message.reply_classification == "interested"

    [alert] = list(
        await db.scalars(
            select(Notification).where(
                Notification.organization_id == message.organization_id,
                Notification.notification_type == "interested_reply",
            )
        )
    )
    assert alert.action_url == f"/inbox?conversation={message.conversation_id}"
    assert alert.entity_id == message.id
    alerts = [mail for mail in emailed if mail["subject"].startswith("SalesPilot alert:")]
    assert len(alerts) == 1 and "interested" in alerts[0]["subject"]
