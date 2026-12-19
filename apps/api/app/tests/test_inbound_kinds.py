"""
M1 — every inbound message is sorted into a kind before anything acts on it.

What this suite pins down:

1. **Bounces are bounces.** A delivery-failure notification (Gmail-style DSN
   or a plain-text one) is attached to the email it returned. A hard bounce
   marks that email bounced and suppresses the lead; a soft bounce or a
   policy block does neither. No "mailer-daemon" lead is ever created.
2. **Out-of-office is not a reply.** It is stored, but the email doesn't
   become `replied` and the lead's status doesn't move, so the sequence
   keeps running.
3. **"Remove me" acts at once,** without waiting for the LLM.
4. **Machines never become leads** (newsletters, `noreply@`).
5. **The Spam folder is read,** and only replies to something we sent are
   stored from it. Warmup traffic is skipped everywhere.
6. **A person can correct the label,** and promoting an auto-reply to a real
   reply does what a reply does.

The SMTP client, the IMAP client and the LLM are stubbed, as in
`test_inbound_replies.py` (whose fixtures and helpers are reused here).
"""

import uuid

from httpx import AsyncClient
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.communication.models import Email, Message
from app.models.crm.models import Lead
from app.models.identity.models import Organization
from app.services.communication.imap_client import FetchedMessage, FetchResult
from app.services.communication.inbound_email_service import InboundEmailService
from app.services.communication.inbound_parser import classify_status_code, looks_like_unsubscribe, parse_raw_message
from app.tests.conftest import register_user
from app.tests.test_inbound_replies import (  # noqa: F401 — fixtures are picked up by name
    _ORG_SEND_ADDRESS,
    _PROSPECT,
    _compose_and_send,
    _connect_inbound_mailbox,
    _create_lead,
    _raw_reply,
    configured_sender,
    eager_ai,
    no_background_dispatch,
)


# ─── Builders ─────────────────────────────────────────────────────────────────


def _gmail_dsn(*, original_message_id: str, recipient: str = _PROSPECT, status: str = "5.1.1",
               action: str = "failed", diagnostic: str | None = None, to: str = _ORG_SEND_ADDRESS) -> bytes:
    diagnostic = diagnostic or f"smtp; 550-{status} The email account that you tried to reach does not exist."
    return (
        "From: Mail Delivery Subsystem <mailer-daemon@googlemail.com>\r\n"
        f"To: {to}\r\n"
        "Subject: Delivery Status Notification (Failure)\r\n"
        f"Message-ID: <dsn-{uuid.uuid4().hex}@mx.google.com>\r\n"
        "Return-Path: <>\r\n"
        "Auto-Submitted: auto-replied\r\n"
        'Content-Type: multipart/report; boundary="b1"; report-type=delivery-status\r\n'
        "\r\n"
        "--b1\r\n"
        "Content-Type: text/plain; charset=UTF-8\r\n"
        "\r\n"
        "Address not found\r\n"
        f"Your message wasn't delivered to {recipient} because the address couldn't be found.\r\n"
        "\r\n"
        "--b1\r\n"
        "Content-Type: message/delivery-status\r\n"
        "\r\n"
        "Reporting-MTA: dns; googlemail.com\r\n"
        "\r\n"
        f"Final-Recipient: rfc822; {recipient}\r\n"
        f"Action: {action}\r\n"
        f"Status: {status}\r\n"
        f"Diagnostic-Code: {diagnostic}\r\n"
        "\r\n"
        "--b1\r\n"
        "Content-Type: text/rfc822-headers\r\n"
        "\r\n"
        f"Message-ID: {original_message_id}\r\n"
        "Subject: Cutting reconciliation time\r\n"
        "\r\n"
        "--b1--\r\n"
    ).encode()


def _plain_text_bounce(*, original_message_id: str, recipient: str = _PROSPECT) -> bytes:
    return (
        "From: MAILER-DAEMON@mail.prospectco.com\r\n"
        f"To: {_ORG_SEND_ADDRESS}\r\n"
        "Subject: Undelivered Mail Returned to Sender\r\n"
        f"Message-ID: <{uuid.uuid4().hex}@mail.prospectco.com>\r\n"
        "Content-Type: text/plain; charset=utf-8\r\n"
        "\r\n"
        "This is the mail system at host mail.prospectco.com.\r\n"
        "I'm sorry to have to inform you that your message could not be delivered.\r\n"
        f"<{recipient}>: host mail.prospectco.com said: 550 5.1.1 <{recipient}>: Recipient address rejected: User unknown\r\n"
        "\r\n"
        "--- original headers ---\r\n"
        f"Message-ID: {original_message_id}\r\n"
    ).encode()


async def _sent_email(client: AsyncClient, db: AsyncSession) -> tuple[dict, Email]:
    await register_user(client)
    lead = await _create_lead(client)
    sent = await _compose_and_send(client, lead["id"])
    original = await db.scalar(select(Email).where(Email.id == uuid.UUID(sent["id"])))
    return lead, original


async def _lead_status(db: AsyncSession, lead_id: str) -> str:
    lead = await db.scalar(
        select(Lead).where(Lead.id == uuid.UUID(lead_id)).execution_options(populate_existing=True)
    )
    return lead.status


async def _email_status(db: AsyncSession, email_id: uuid.UUID) -> str:
    email = await db.scalar(
        select(Email).where(Email.id == email_id).execution_options(populate_existing=True)
    )
    return email.current_status


# ─── Parser ───────────────────────────────────────────────────────────────────


def test_gmail_dsn_is_parsed_as_hard_bounce_with_original_id() -> None:
    parsed = parse_raw_message(_gmail_dsn(original_message_id="<orig-1@salespilot.app>"))
    assert parsed.bounce is not None
    assert parsed.bounce.bounce_type == "hard"
    assert parsed.bounce.status_code == "5.1.1"
    assert parsed.bounce.recipient == _PROSPECT
    assert parsed.bounce.original_message_id == "<orig-1@salespilot.app>"
    # A bounce carries `Auto-Submitted` too, but it's a bounce, not an OOO.
    assert parsed.auto_response_type is None


def test_plain_text_bounce_from_mailer_daemon_is_detected() -> None:
    parsed = parse_raw_message(_plain_text_bounce(original_message_id="<orig-2@salespilot.app>"))
    assert parsed.bounce is not None
    assert parsed.bounce.bounce_type == "hard"
    assert parsed.bounce.status_code == "5.1.1"
    assert parsed.bounce.original_message_id == "<orig-2@salespilot.app>"
    assert parsed.bounce.recipient == _PROSPECT


def test_status_codes_map_to_hard_soft_and_block() -> None:
    assert classify_status_code("5.1.1") == "hard"
    assert classify_status_code("5.2.1") == "hard"
    assert classify_status_code("5.2.2") == "soft"  # mailbox full
    assert classify_status_code("4.4.7") == "soft"
    assert classify_status_code("5.7.1") == "block"  # policy / reputation
    assert classify_status_code("5.1.1", action="delayed") == "soft"
    assert classify_status_code(None, text="550 User unknown") == "hard"
    assert classify_status_code(None, text="message blocked as spam") == "block"
    assert classify_status_code(None, text="something odd happened") == "soft"


def test_delayed_dsn_is_a_soft_bounce() -> None:
    parsed = parse_raw_message(
        _gmail_dsn(original_message_id="<o@x>", status="4.4.7", action="delayed", diagnostic="smtp; 421 try later")
    )
    assert parsed.bounce is not None and parsed.bounce.bounce_type == "soft"


def test_out_of_office_with_null_return_path_is_not_a_bounce() -> None:
    """RFC 3834 auto-responders send from the null path too. The old parser
    called that a bounce and labelled vacation replies "not interested"."""
    parsed = parse_raw_message(
        _raw_reply(extra_headers="Return-Path: <>\r\nAuto-Submitted: auto-replied", body="Away until Monday.")
    )
    assert parsed.bounce is None
    assert parsed.auto_response_type == "out_of_office"


def test_out_of_office_detected_by_subject_alone() -> None:
    raw = (
        f"From: Grace <{_PROSPECT}>\r\nTo: {_ORG_SEND_ADDRESS}\r\n"
        "Subject: Automatic reply: Cutting reconciliation time\r\n"
        "Message-ID: <ooo-subject@prospectco.com>\r\n\r\nI'm away."
    ).encode()
    assert parse_raw_message(raw).auto_response_type == "out_of_office"


def test_newsletter_and_noreply_are_automated() -> None:
    newsletter = parse_raw_message(
        (
            "From: Vendor News <news@vendor.example>\r\nTo: sales@salespilot.app\r\nSubject: Our December update\r\n"
            "List-Unsubscribe: <https://vendor.example/u>\r\nMessage-ID: <n1@vendor.example>\r\n\r\nHello"
        ).encode()
    )
    assert newsletter.is_automated and newsletter.bounce is None and newsletter.auto_response_type is None

    noreply = parse_raw_message(
        "From: noreply@service.example\r\nTo: sales@salespilot.app\r\nSubject: Receipt\r\n\r\nThanks".encode()
    )
    assert noreply.is_automated

    human = parse_raw_message(_raw_reply())
    assert not human.is_automated


def test_unsubscribe_rule_only_fires_on_short_removal_requests() -> None:
    assert looks_like_unsubscribe("Please remove me from your list.")
    assert looks_like_unsubscribe("unsubscribe")
    assert looks_like_unsubscribe("Stop emailing me")
    assert not looks_like_unsubscribe("Sounds great, let's talk next week!")
    long_reply = "We'd love to switch. " * 20 + "I'll unsubscribe from the other tool."
    assert not looks_like_unsubscribe(long_reply)


# ─── Ingest: bounces ──────────────────────────────────────────────────────────


async def test_hard_bounce_marks_email_bounced_and_suppresses_lead(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    leads_before = await db.scalar(select(func.count()).select_from(Lead))

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _gmail_dsn(original_message_id=original.external_message_id), delivered_to=original.from_email
        )
    )

    assert message is not None
    await db.refresh(message)
    assert message.kind == "bounce"
    assert message.bounce_type == "hard"
    assert message.bounce_status_code == "5.1.1"
    assert message.in_reply_to_email_id == original.id
    assert await _email_status(db, original.id) == "bounced"
    assert await _lead_status(db, lead["id"]) == "bounced"
    # No "mailer-daemon" stub lead.
    assert await db.scalar(select(func.count()).select_from(Lead)) == leads_before


async def test_plain_text_bounce_is_attributed_and_suppresses(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _plain_text_bounce(original_message_id=original.external_message_id), delivered_to=original.from_email
        )
    )
    assert message is not None and message.kind == "bounce"
    assert await _lead_status(db, lead["id"]) == "bounced"


async def test_bounce_without_original_id_is_attributed_by_recipient(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    raw = _gmail_dsn(original_message_id="<not-ours@elsewhere>")
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(raw, delivered_to=original.from_email)
    )
    assert message is not None and message.in_reply_to_email_id == original.id
    assert await _lead_status(db, lead["id"]) == "bounced"


async def test_soft_bounce_and_block_do_not_suppress(client: AsyncClient, db: AsyncSession, eager_ai) -> None:
    lead, original = await _sent_email(client, db)
    service = InboundEmailService(db)

    soft = await service.ingest_parsed_reply(
        parse_raw_message(
            _gmail_dsn(original_message_id=original.external_message_id, status="4.2.2", action="delayed",
                       diagnostic="smtp; 452 mailbox full"),
            delivered_to=original.from_email,
        )
    )
    block = await service.ingest_parsed_reply(
        parse_raw_message(
            _gmail_dsn(original_message_id=original.external_message_id, status="5.7.1",
                       diagnostic="smtp; 550 5.7.1 Message rejected due to sender reputation"),
            delivered_to=original.from_email,
        )
    )

    await db.refresh(soft)
    await db.refresh(block)
    assert soft.bounce_type == "soft"
    assert block.bounce_type == "block"
    assert await _email_status(db, original.id) == "sent"
    assert await _lead_status(db, lead["id"]) not in ("bounced", "unsubscribed")


async def test_unattributable_bounce_is_dropped(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _gmail_dsn(original_message_id="<unknown@nowhere>", recipient="ghost@nowhere.example"),
            delivered_to=_ORG_SEND_ADDRESS,
        )
    )
    assert message is None
    assert await db.scalar(select(func.count()).select_from(Message)) == 0


# ─── Ingest: auto-replies, unsubscribe, machines ──────────────────────────────


async def test_out_of_office_does_not_mark_replied_or_move_lead(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    status_before = await _lead_status(db, lead["id"])

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id, extra_headers="Auto-Submitted: auto-replied",
                       body="I'm out of the office until January."),
            delivered_to=original.from_email,
        )
    )

    await db.refresh(message)
    assert message.kind == "auto_reply"
    assert message.is_read is True
    assert await _email_status(db, original.id) == "sent"
    assert await _lead_status(db, lead["id"]) == status_before


async def test_remove_me_reply_suppresses_without_the_llm(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    # The stub LLM would answer "interested" — the rule must win.
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id, body="Please remove me from your list."),
            delivered_to=original.from_email,
        )
    )
    stored = await db.scalar(
        select(Message).where(Message.id == message.id).execution_options(populate_existing=True)
    )
    assert stored.kind == "unsubscribe"
    assert stored.reply_classification == "unsubscribe_request"
    assert await _email_status(db, original.id) == "replied"
    assert await _lead_status(db, lead["id"]) == "unsubscribed"


async def test_newsletter_to_org_domain_creates_no_lead(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    await db.execute(update(Organization).values(domain="salespilot.app"))
    await db.commit()
    leads_before = await db.scalar(select(func.count()).select_from(Lead))

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            (
                "From: Vendor News <news@vendor.example>\r\nTo: sales@salespilot.app\r\n"
                "Subject: Our December update\r\nList-Unsubscribe: <https://vendor.example/u>\r\n"
                "Message-ID: <n2@vendor.example>\r\n\r\nHello"
            ).encode(),
            delivered_to="sales@salespilot.app",
        )
    )

    assert message is None
    assert await db.scalar(select(func.count()).select_from(Lead)) == leads_before


async def test_human_unmatched_mail_still_stored_as_unmatched(client: AsyncClient, db: AsyncSession) -> None:
    await register_user(client)
    await db.execute(update(Organization).values(domain="salespilot.app"))
    await db.commit()

    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            (
                "From: Someone New <someone@newco.example>\r\nTo: sales@salespilot.app\r\n"
                "Subject: Question about pricing\r\nMessage-ID: <h1@newco.example>\r\n\r\nWhat does it cost?"
            ).encode(),
            delivered_to="sales@salespilot.app",
        )
    )
    assert message is not None
    await db.refresh(message)
    assert message.kind == "unmatched"


async def test_reclassifying_auto_reply_as_interested_promotes_it(
    client: AsyncClient, db: AsyncSession, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    message = await InboundEmailService(db).ingest_parsed_reply(
        parse_raw_message(
            _raw_reply(in_reply_to=original.external_message_id, extra_headers="Auto-Submitted: auto-replied",
                       body="Back now — yes, let's talk."),
            delivered_to=original.from_email,
        )
    )
    response = await client.patch(
        f"/api/v1/inbox/messages/{message.id}/classification", json={"classification": "interested"}
    )
    assert response.status_code == 200, response.text

    stored = await db.scalar(
        select(Message).where(Message.id == message.id).execution_options(populate_existing=True)
    )
    assert stored.kind == "reply"
    assert await _email_status(db, original.id) == "replied"
    assert await _lead_status(db, lead["id"]) == "interested"


# ─── Polling: Spam folder and warmup ──────────────────────────────────────────


class _FolderStub:
    def __init__(self, folder: str, results: dict[str, FetchResult]) -> None:
        self.folder = folder
        self.results = results

    async def fetch_since(self, since_uid: int) -> FetchResult:
        return self.results.get(self.folder, FetchResult(messages=[], uid_validity=1, highest_uid=None))

    async def find_junk_folder(self) -> str | None:
        return "[Gmail]/Spam"


async def _prepare_polling(client, db, monkeypatch, *, spam_enabled=True, warmup_keywords=None):
    mailbox_id = await _connect_inbound_mailbox(client, monkeypatch)
    from app.repositories.integration_repository import IntegrationRepository

    repo = IntegrationRepository(db)
    mailbox = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    config = dict(mailbox.config)
    config.update(
        inbound_last_uid=100, inbound_uid_validity=42, inbound_spam_enabled=spam_enabled,
        inbound_spam_folder="[Gmail]/Spam",
        inbound_folder_cursors={"[Gmail]/Spam": {"last_uid": 10, "uid_validity": 7}},
    )
    if warmup_keywords:
        config["warmup_filter_keywords"] = warmup_keywords
    await repo.update(mailbox, {"config": config}, updated_by=None)
    await db.commit()
    return mailbox_id, repo


async def test_spam_folder_reply_is_stored_and_flagged(
    client: AsyncClient, db: AsyncSession, monkeypatch, eager_ai
) -> None:
    lead, original = await _sent_email(client, db)
    mailbox_id, repo = await _prepare_polling(client, db, monkeypatch)

    results = {
        "INBOX": FetchResult(messages=[], uid_validity=42, highest_uid=None),
        "[Gmail]/Spam": FetchResult(
            messages=[
                FetchedMessage(uid=11, raw=_raw_reply(in_reply_to=original.external_message_id)),
                # Spam that has nothing to do with us — must be ignored.
                FetchedMessage(uid=12, raw=(
                    "From: Prize <win@scam.example>\r\nTo: sales@salespilot.app\r\nSubject: You won\r\n"
                    "Message-ID: <s1@scam.example>\r\n\r\nClaim now"
                ).encode()),
            ],
            uid_validity=7, highest_uid=12,
        ),
    }
    from app.services.communication.inbound_polling_service import InboundPollingService

    monkeypatch.setattr(InboundPollingService, "_build_client", lambda self, mb, cfg: _FolderStub("INBOX", results))
    monkeypatch.setattr(
        InboundPollingService, "_build_folder_client", lambda self, mb, cfg, folder: _FolderStub(folder, results)
    )

    ingested = await InboundPollingService(db).poll_mailbox(uuid.UUID(mailbox_id))

    assert ingested == 1
    stored = list(await db.scalars(select(Message)))
    assert len(stored) == 1
    assert stored[0].folder == "spam"
    assert str(stored[0].mailbox_id) == mailbox_id
    refreshed = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    assert refreshed.config["inbound_folder_cursors"]["[Gmail]/Spam"]["last_uid"] == 12
    assert refreshed.config["inbound_last_uid"] == 100  # INBOX cursor untouched


async def test_spam_folder_failure_does_not_mark_inbox_broken(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await register_user(client)
    mailbox_id, repo = await _prepare_polling(client, db, monkeypatch)
    from app.exceptions.errors import InboundMailError
    from app.services.communication.inbound_polling_service import InboundPollingService

    class _BrokenSpam:
        async def fetch_since(self, since_uid):
            raise InboundMailError("SELECT [Gmail]/Spam failed")

    monkeypatch.setattr(
        InboundPollingService, "_build_client",
        lambda self, mb, cfg: _FolderStub("INBOX", {"INBOX": FetchResult(messages=[], uid_validity=42, highest_uid=None)}),
    )
    monkeypatch.setattr(InboundPollingService, "_build_folder_client", lambda self, mb, cfg, folder: _BrokenSpam())

    await InboundPollingService(db).poll_mailbox(uuid.UUID(mailbox_id))
    refreshed = await repo.get_by_id_unscoped(uuid.UUID(mailbox_id))
    assert "inbound_last_error" not in refreshed.config
    assert "Spam" in refreshed.config["inbound_spam_last_error"]


async def test_warmup_mail_is_skipped(client: AsyncClient, db: AsyncSession, monkeypatch, eager_ai) -> None:
    lead, original = await _sent_email(client, db)
    mailbox_id, _repo = await _prepare_polling(
        client, db, monkeypatch, spam_enabled=False, warmup_keywords="wrm-7xq"
    )
    results = {
        "INBOX": FetchResult(
            messages=[
                FetchedMessage(uid=101, raw=_raw_reply(
                    in_reply_to=original.external_message_id, body="Great to hear from you! wrm-7xq"
                )),
            ],
            uid_validity=42, highest_uid=101,
        ),
    }
    from app.services.communication.inbound_polling_service import InboundPollingService

    monkeypatch.setattr(InboundPollingService, "_build_client", lambda self, mb, cfg: _FolderStub("INBOX", results))
    ingested = await InboundPollingService(db).poll_mailbox(uuid.UUID(mailbox_id))
    assert ingested == 0
    assert await db.scalar(select(func.count()).select_from(Message)) == 0


async def test_mailbox_settings_store_spam_and_warmup_options(
    client: AsyncClient, db: AsyncSession, monkeypatch
) -> None:
    await register_user(client)
    mailbox_id = await _connect_inbound_mailbox(client, monkeypatch)
    response = await client.patch(
        f"/api/v1/settings/email-sender/mailboxes/{mailbox_id}",
        json={"inbound_spam_enabled": False, "warmup_filter_keywords": [" wrm-7xq ", "WRM-7XQ", "", "lemwarm"]},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["inbound_spam_enabled"] is False
    assert data["warmup_filter_keywords"] == ["wrm-7xq", "lemwarm"]
