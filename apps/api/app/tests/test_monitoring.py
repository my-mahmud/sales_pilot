"""
M5 monitoring: mailbox health score + auto-pause, campaign bounce guard,
sending-domain DNS checks, IMAP-failing alert and the launch checklist's
DNS / warm-up items.

DNS is never looked up for real: `healthy_dns` / `_dns` replace the
module's resolvers with a dict of records. Alert emails are recorded, not
sent.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaigns.models import Campaign, CampaignLead
from app.models.communication.models import Email
from app.models.remaining_domains import Integration, Notification
from app.services.email.email_tracking_service import EmailTrackingService
from app.services.email.mailbox_ramp_up import effective_daily_limit
from app.services.monitoring.domain_dns import DomainDnsService
from app.services.monitoring.mailbox_health import (
    HealthMetrics,
    MailboxHealthService,
    score_from,
)
from app.tests.conftest import register_user
from app.tests.test_mailbox_pool import (  # noqa: F401 — `sender` is a fixture
    _campaign_with_sequence,
    _enroll,
    _fake_mailbox,
    _mailbox,
    _run_due,
    _set_pool,
    _template,
    sender,
)

pytestmark = pytest.mark.asyncio


# ─── DNS stubs ──────────────────────────────────────────────────────────────────

GOOD_TXT = {
    "": ["v=spf1 include:_spf.google.com ~all"],
    "google._domainkey.": ["v=DKIM1; k=rsa; p=MIIBIjANBgkq"],
    "_dmarc.": ["v=DMARC1; p=quarantine; rua=mailto:dmarc@example.com"],
}


def _dns(monkeypatch, txt: dict[str, list[str]], mx: list[str] | None) -> None:
    """Answer every domain with the same records. `txt` is keyed by the
    prefix in front of the domain ("" = the domain itself)."""

    async def resolve_txt(name: str) -> list[str]:
        for prefix, records in txt.items():
            if prefix and name.startswith(prefix):
                return records
        return txt.get("", []) if not name.startswith(("_dmarc.",)) and "._domainkey." not in name else []

    async def resolve_mx(name: str) -> list[str]:
        return list(mx or [])

    monkeypatch.setattr("app.services.monitoring.domain_dns.resolve_txt", resolve_txt)
    monkeypatch.setattr("app.services.monitoring.domain_dns.resolve_mx", resolve_mx)


def healthy_dns(monkeypatch) -> None:
    _dns(monkeypatch, GOOD_TXT, ["aspmx.l.google.com"])


@pytest.fixture
def alert_emails(monkeypatch) -> list[dict]:
    sent: list[dict] = []

    async def fake_send_email(**kwargs) -> None:
        sent.append(kwargs)

    monkeypatch.setattr("app.services.email_service.send_email", fake_send_email)
    return sent


async def _notifications(db: AsyncSession, organization_id: str, kind: str) -> list[Notification]:
    return list(
        await db.scalars(
            select(Notification).where(
                Notification.organization_id == uuid.UUID(organization_id), Notification.notification_type == kind
            )
        )
    )


async def _config(db: AsyncSession, mailbox_id: str) -> dict:
    mailbox = await db.get(Integration, uuid.UUID(mailbox_id))
    await db.refresh(mailbox, ["config"])
    return mailbox.config


# ─── Scoring (pure) ─────────────────────────────────────────────────────────────


def test_clean_mailbox_scores_full_marks() -> None:
    report = score_from(HealthMetrics(sent=40, replies=3, sent_24h=10))
    assert (report.score, report.status, report.reason) == (100, "healthy", None)


def test_bounce_rate_is_the_heaviest_penalty() -> None:
    assert score_from(HealthMetrics(sent=100, hard_bounces=1, replies=2, sent_24h=0)).status == "healthy"  # 88
    warning = score_from(HealthMetrics(sent=100, hard_bounces=2, replies=2))
    assert (warning.score, warning.status) == (76, "warning")
    assert score_from(HealthMetrics(sent=100, hard_bounces=5, replies=2)).status == "paused"  # 40


def test_three_bounces_in_a_day_pause_whatever_the_score() -> None:
    report = score_from(HealthMetrics(sent=1000, hard_bounces=3, replies=20, sent_24h=100, hard_bounces_24h=3))
    assert report.score >= 80
    assert report.status == "paused"
    assert report.reasons[0].startswith("3 hard bounces")
    # On a big sending day the limit is 3% of the day's sends, not 3.
    busy = score_from(HealthMetrics(sent=1000, hard_bounces=3, replies=20, sent_24h=200, hard_bounces_24h=3))
    assert busy.status == "healthy"


def test_smtp_auth_failure_pauses_and_other_signals_cost_points() -> None:
    assert score_from(HealthMetrics(smtp_auth_failing=True)).status == "paused"
    spam = score_from(HealthMetrics(sent=30, replies=2, spam_replies=2))
    assert spam.score == 80 and "Spam" in spam.reason
    silent = score_from(HealthMetrics(sent=60, replies=0, imap_failing=True))
    assert silent.score == 80 and "IMAP" in silent.reason


def test_warning_halves_the_daily_cap() -> None:
    assert effective_daily_limit(_fake_mailbox(age_days=40, daily_send_limit=40)) == 40
    assert effective_daily_limit(_fake_mailbox(age_days=40, daily_send_limit=40, health_status="warning")) == 20
    assert effective_daily_limit(_fake_mailbox(age_days=0, daily_send_limit=40, health_status="warning")) == 5


# ─── Done criterion: 3 bounces pause the mailbox and raise an alert ───────────


async def test_three_hard_bounces_pause_the_mailbox_and_raise_an_alert(
    client: AsyncClient, db: AsyncSession, sender, alert_emails
) -> None:
    registration = await register_user(client)
    organization_id = registration["data"]["organization_id"]
    mailbox = await _mailbox(client, "Alpha", ramp_up_enabled=False)
    template = await _template(db, organization_id)
    campaign = await _campaign_with_sequence(client, template, steps=2)  # still active when the bounces arrive
    await _set_pool(client, campaign["id"], mailbox["id"])
    enrollment_ids = await _enroll(client, campaign["id"], 3)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    for enrollment_id in enrollment_ids:
        assert (await _run_due(db, enrollment_id)).status == "in_progress"

    campaign_emails = list(
        await db.scalars(
            select(Email).where(Email.campaign_lead_id.in_([uuid.UUID(i) for i in enrollment_ids]))
        )
    )
    assert len(campaign_emails) == 3
    # 97 earlier one-off sends from the same mailbox, so one or two bounces
    # are a small share and the 3-in-24h rule is what pauses it.
    now = datetime.now(timezone.utc)
    for index in range(97):
        db.add(
            Email(
                organization_id=uuid.UUID(organization_id), lead_id=campaign_emails[0].lead_id,
                from_email=mailbox["email_address"], to_email=f"old{index}@example.org", subject="Hi",
                body_html="<p>Hi</p>", current_status="sent", sent_at=now - timedelta(days=2),
                personalization_data={"sender_mailbox_id": mailbox["id"]},
            )
        )
    await db.commit()

    tracking = EmailTrackingService(db)

    async def bounce(email: Email) -> None:
        recorded = await tracking.record_inbound_bounce(
            email, provider_event_id=f"<dsn-{uuid.uuid4().hex}@mx>", occurred_at=datetime.now(timezone.utc),
            status_code="5.1.1", recipient=email.to_email, reason="550 5.1.1 user unknown",
        )
        assert recorded

    await bounce(campaign_emails[0])
    assert (await _config(db, mailbox["id"]))["health_status"] != "paused"
    await bounce(campaign_emails[1])
    config = await _config(db, mailbox["id"])
    assert config["health_status"] == "warning"
    assert len(await _notifications(db, organization_id, "mailbox_health_warning")) == 1

    await bounce(campaign_emails[2])
    config = await _config(db, mailbox["id"])
    assert config["health_status"] == "paused"
    assert config["health_reason"].startswith("3 hard bounces in the last 24 hours")
    assert config["health_paused_at"]

    [paused_alert] = await _notifications(db, organization_id, "mailbox_paused")
    assert mailbox["email_address"] in paused_alert.title
    assert paused_alert.action_url == "/settings/organization"
    assert any(mailbox["email_address"] in mail["subject"] for mail in alert_emails)

    # The campaign's own bounce guard (3 of 3 sends) paused it and named
    # where the leads came from.
    stored = await db.get(Campaign, uuid.UUID(campaign["id"]))
    await db.refresh(stored)
    assert stored.status == "paused"
    assert len(await _notifications(db, organization_id, "bounce_spike")) == 1
    dashboard = (await client.get(f"/api/v1/campaigns/{campaign['id']}/dashboard")).json()["data"]
    assert dashboard["auto_paused"]["reason"].startswith("3 hard bounces from 3 sends")
    assert dashboard["auto_paused"]["lead_sources"]
    [row] = [r for r in dashboard["by_mailbox"] if r["mailbox_id"] == mailbox["id"]]
    assert (row["enrolled"], row["sent"], row["bounced"]) == (3, 3, 3)
    assert dashboard["by_step"][0]["sent"] == 3 and dashboard["by_step"][0]["bounced"] == 3

    # The API shows it, and a person can resume it. Re-checking straight
    # away does not re-pause it: the counting window restarted.
    listed = (await client.get("/api/v1/settings/email-sender/mailboxes")).json()["data"]
    [shown] = [m for m in listed if m["id"] == mailbox["id"]]
    assert shown["health_status"] == "paused" and shown["health_reason"]
    resumed = await client.post(f"/api/v1/settings/email-sender/mailboxes/{mailbox['id']}/health/resume")
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["data"]["health_status"] == "healthy"
    checked = await client.post(f"/api/v1/settings/email-sender/mailboxes/{mailbox['id']}/health/check")
    assert checked.json()["data"]["health_status"] == "healthy"
    assert len(await _notifications(db, organization_id, "mailbox_paused")) == 1


async def test_health_paused_mailbox_defers_campaign_sends_until_resumed(
    client: AsyncClient, db: AsyncSession, sender, alert_emails
) -> None:
    registration = await register_user(client)
    mailbox = await _mailbox(client, "Alpha")
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await _set_pool(client, campaign["id"], mailbox["id"])
    [enrollment_id] = await _enroll(client, campaign["id"], 1)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")

    stored = await db.get(Integration, uuid.UUID(mailbox["id"]))
    await MailboxHealthService(db)._merge_config(stored, {"health_status": "paused", "health_reason": "test"})

    before = datetime.now(timezone.utc)
    row = await _run_due(db, enrollment_id)
    assert row.status == "enrolled"  # waiting, not failed and not held
    assert row.next_action_at >= before + timedelta(minutes=55)
    assert sender.sent == []

    resumed = await client.post(f"/api/v1/settings/email-sender/mailboxes/{mailbox['id']}/health/resume")
    assert resumed.status_code == 200, resumed.text
    assert (await _run_due(db, enrollment_id)).status == "completed"
    assert len(sender.sent) == 1


# ─── IMAP polling alert ─────────────────────────────────────────────────────────


async def test_imap_failing_for_more_than_15_minutes_alerts_once(
    client: AsyncClient, db: AsyncSession, sender, alert_emails
) -> None:
    registration = await register_user(client)
    organization_id = registration["data"]["organization_id"]
    mailbox_data = await _mailbox(client, "Alpha")
    mailbox = await db.get(Integration, uuid.UUID(mailbox_data["id"]))
    service = MailboxHealthService(db)
    now = datetime.now(timezone.utc)

    await service._merge_config(
        mailbox,
        {"inbound_enabled": True, "inbound_last_error": "LOGIN failed",
         "inbound_failing_since": (now - timedelta(minutes=5)).isoformat()},
    )
    assert await service.check_inbound_polling(mailbox, now=now) is False

    later = now + timedelta(minutes=11)
    assert await service.check_inbound_polling(mailbox, now=later) is True
    assert await service.check_inbound_polling(mailbox, now=later + timedelta(minutes=5)) is False
    [alert] = await _notifications(db, organization_id, "inbound_polling_failing")
    assert "LOGIN failed" in alert.body


# ─── Sending-domain DNS ─────────────────────────────────────────────────────────


async def test_domain_dns_check_reports_each_record_and_alerts_once_on_failure(
    client: AsyncClient, db: AsyncSession, sender, alert_emails, monkeypatch
) -> None:
    registration = await register_user(client)
    organization_id = registration["data"]["organization_id"]
    await _mailbox(client, "Alpha", host="smtp.gmail.com")

    healthy_dns(monkeypatch)
    checked = await client.post("/api/v1/settings/email-sender/domains/check")
    assert checked.status_code == 200, checked.text
    [domain] = checked.json()["data"]
    assert domain["domain"] == "example.com"
    assert domain["status"] == "pass"
    assert {name: check["status"] for name, check in domain["checks"].items()} == {
        "spf": "pass", "dkim": "pass", "dmarc": "pass", "mx": "pass",
    }

    # SPF without Google, no DMARC: fail, one alert however often it is checked.
    _dns(monkeypatch, {"": ["v=spf1 include:mailgun.org ~all"], "google._domainkey.": GOOD_TXT["google._domainkey."]},
         ["mx.example.com"])
    for _ in range(2):
        response = await client.post(f"/api/v1/settings/email-sender/domains/{domain['id']}/check")
        assert response.status_code == 200, response.text
    failed = response.json()["data"]
    assert failed["status"] == "fail"
    assert failed["checks"]["spf"]["status"] == "fail" and "Google" in failed["checks"]["spf"]["detail"]
    assert failed["checks"]["dmarc"]["status"] == "fail"
    [alert] = await _notifications(db, organization_id, "domain_dns_failed")
    assert "SPF" in alert.body and "DMARC" in alert.body

    # p=none is only a warning; passing again re-arms the alert.
    _dns(monkeypatch, {**GOOD_TXT, "_dmarc.": ["v=DMARC1; p=none"]}, ["aspmx.l.google.com"])
    warned = (await client.post(f"/api/v1/settings/email-sender/domains/{domain['id']}/check")).json()["data"]
    assert warned["status"] == "warn" and warned["checks"]["dmarc"]["status"] == "warn"
    row = await DomainDnsService(db).get(uuid.UUID(organization_id), uuid.UUID(domain["id"]))
    assert row.alerted_status is None


async def test_custom_dkim_selector_is_used(
    client: AsyncClient, db: AsyncSession, sender, alert_emails, monkeypatch
) -> None:
    await register_user(client)
    await _mailbox(client, "Alpha")
    _dns(monkeypatch, {**{k: v for k, v in GOOD_TXT.items() if k != "google._domainkey."},
                       "brand2024._domainkey.": ["v=DKIM1; p=MIGfMA0"]}, ["mx.example.com"])
    [domain] = (await client.post("/api/v1/settings/email-sender/domains/check")).json()["data"]
    assert domain["checks"]["dkim"]["status"] == "fail"

    updated = await client.patch(
        f"/api/v1/settings/email-sender/domains/{domain['id']}", json={"dkim_selectors": ["brand2024"]}
    )
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["dkim_selectors"] == ["brand2024"]
    assert data["checks"]["dkim"]["status"] == "pass"


# ─── Launch checklist: DNS + warm-up ────────────────────────────────────────────


async def test_checklist_blocks_on_failing_dns_and_unwarmed_mailbox(
    client: AsyncClient, db: AsyncSession, sender, alert_emails, monkeypatch
) -> None:
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "campaign_launch_checklist_enabled", True)
    _dns(monkeypatch, {}, [])
    registration = await register_user(client)
    mailbox = await _mailbox(client, "Alpha", warmup_confirmed=False)
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=1)
    await _set_pool(client, campaign["id"], mailbox["id"])
    await _enroll(client, campaign["id"], 1)

    checklist = (await client.get(f"/api/v1/campaigns/{campaign['id']}/launch-checklist")).json()["data"]
    items = {item["key"]: item for item in checklist["items"]}
    assert checklist["ready"] is False
    assert items["dns"]["passed"] is False and "example.com" in items["dns"]["detail"]
    assert items["warmup"]["passed"] is False
    blocked = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert blocked.status_code in (400, 422), blocked.text

    healthy_dns(monkeypatch)
    await client.post("/api/v1/settings/email-sender/domains/check")
    confirmed = await client.patch(
        f"/api/v1/settings/email-sender/mailboxes/{mailbox['id']}", json={"warmup_confirmed": True}
    )
    assert confirmed.status_code == 200 and confirmed.json()["data"]["warmup_confirmed"] is True
    checklist = (await client.get(f"/api/v1/campaigns/{campaign['id']}/launch-checklist")).json()["data"]
    assert checklist["ready"] is True, checklist
    activated = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert activated.status_code == 200, activated.text


async def test_resuming_an_auto_paused_campaign_restarts_the_bounce_count(
    client: AsyncClient, db: AsyncSession, sender, alert_emails
) -> None:
    from app.services.monitoring.campaign_health import CampaignHealthService

    registration = await register_user(client)
    mailbox = await _mailbox(client, "Alpha", ramp_up_enabled=False)
    template = await _template(db, registration["data"]["organization_id"])
    campaign = await _campaign_with_sequence(client, template, steps=2)
    await _set_pool(client, campaign["id"], mailbox["id"])
    enrollment_ids = await _enroll(client, campaign["id"], 3)
    await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    for enrollment_id in enrollment_ids:
        await _run_due(db, enrollment_id)
    tracking = EmailTrackingService(db)
    for email in await db.scalars(
        select(Email).join(CampaignLead, CampaignLead.id == Email.campaign_lead_id)
        .where(CampaignLead.campaign_id == uuid.UUID(campaign["id"]))
    ):
        await tracking.record_inbound_bounce(
            email, provider_event_id=f"<dsn-{uuid.uuid4().hex}@mx>", occurred_at=datetime.now(timezone.utc),
            status_code="5.1.1", recipient=email.to_email, reason="user unknown",
        )
    stored = await db.get(Campaign, uuid.UUID(campaign["id"]))
    await db.refresh(stored)
    assert stored.status == "paused"

    resumed = await client.post(f"/api/v1/campaigns/{campaign['id']}/activate")
    assert resumed.status_code == 200, resumed.text
    await db.refresh(stored)
    assert stored.status == "active"
    assert "auto_paused" not in (stored.settings or {})
    # Same counts as before the resume: nothing new, so no new pause.
    assert await CampaignHealthService(db).check_bounce_rate(stored) is False
