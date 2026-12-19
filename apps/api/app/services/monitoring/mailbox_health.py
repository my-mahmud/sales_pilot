"""
Mailbox health (M5 monitoring).

Every sending mailbox gets a 0-100 score from its last 7 days, recalculated
hourly (`metrics.evaluate_mailbox_health`) and straight after every hard
bounce it sends. The score and its state live on the mailbox's
`Integration.config`:

    health_status   healthy | warning | paused
    health_score    0-100
    health_reason   why it is not healthy (shown in the UI and alerts)
    health_metrics  the counts the score came from
    health_checked_at, health_paused_at, health_resumed_at

| Score | State   | Effect on sending                                      |
|-------|---------|--------------------------------------------------------|
| 80+   | healthy | full cap                                               |
| 50-79 | warning | cap halved (`mailbox_ramp_up.effective_daily_limit`)   |
| < 50  | paused  | no campaign sends until a person resumes the mailbox   |

A mailbox is also paused outright after `mailbox_pause_bounces_24h` hard
bounces in 24 h (or `mailbox_pause_bounce_rate_24h` of the day's sends if
that is higher), or while SMTP login is failing. Paused is sticky: it never
lifts by itself, because the cause (a bad list, a burnt domain, a changed
password) needs a person. `resume` lifts it and restarts the counting
window, so the bounces that caused the pause do not re-pause it at once.
Manual replies from the inbox still go out through a paused mailbox: only
cold campaign sends stop.

Penalties, in order of weight: hard-bounce rate (up to 60), replies found in
Spam (up to 20), SMTP send errors (up to 15), no replies at all after 50+
sends (10), IMAP polling failing (10).
"""

import json
import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.communication.models import Email, EmailEvent, Message
from app.models.enums import AuditActionEnum, EmailEventTypeEnum, NotificationTypeEnum
from app.models.identity.models import User
from app.models.remaining_domains import Integration
from app.repositories.audit_log_repository import AuditLogRepository
from app.services.monitoring.alerts import AlertService

HEALTHY = "healthy"
WARNING = "warning"
PAUSED = "paused"

_SMTP_ERROR_PREFIX = "SMTP send failed"
_AUTH_ERROR_PATTERNS = ("%authenticat%", "%535%", "%username and password not accepted%", "%invalid credentials%")


def health_status(mailbox: Integration) -> str:
    return (mailbox.config or {}).get("health_status") or HEALTHY


def is_health_paused(mailbox: Integration) -> bool:
    return health_status(mailbox) == PAUSED


@dataclass
class HealthMetrics:
    window_days: int = 7
    sent: int = 0
    hard_bounces: int = 0
    replies: int = 0
    spam_replies: int = 0
    smtp_errors: int = 0
    sent_24h: int = 0
    hard_bounces_24h: int = 0
    smtp_auth_failing: bool = False
    imap_failing: bool = False


@dataclass
class HealthReport:
    score: int
    status: str
    reasons: list[str] = field(default_factory=list)
    metrics: HealthMetrics = field(default_factory=HealthMetrics)

    @property
    def reason(self) -> str | None:
        return "; ".join(self.reasons) or None


def _mailbox_filter(mailbox_id: uuid.UUID):
    return Email.personalization_data["sender_mailbox_id"].astext == str(mailbox_id)


def score_from(metrics: HealthMetrics) -> HealthReport:
    """Pure scoring, separate from the queries so the thresholds are easy to
    test and to read."""
    settings = get_settings()
    score = 100.0
    reasons: list[str] = []

    if metrics.sent:
        bounce_rate = metrics.hard_bounces / metrics.sent
        penalty = min(60.0, bounce_rate * 100 * 12)
        if penalty:
            score -= penalty
            reasons.append(f"{bounce_rate:.1%} hard-bounce rate over {metrics.window_days} days")
        if metrics.sent >= 50 and metrics.replies == 0:
            score -= 10
            reasons.append(f"no replies from {metrics.sent} sends")
    if metrics.spam_replies:
        share = metrics.spam_replies / max(metrics.replies, 1)
        score -= min(20.0, 5 + share * 15)
        reasons.append(f"{metrics.spam_replies} replies landed in Spam")
    if metrics.smtp_errors:
        attempts = metrics.sent + metrics.smtp_errors
        score -= min(15.0, 5 + metrics.smtp_errors / attempts * 100)
        reasons.append(f"{metrics.smtp_errors} SMTP send errors")
    if metrics.imap_failing:
        score -= 10
        reasons.append("reading replies (IMAP) is failing")

    final = max(0, min(100, round(score)))
    bounce_limit = max(settings.mailbox_pause_bounces_24h, math.ceil(settings.mailbox_pause_bounce_rate_24h * metrics.sent_24h))
    status = HEALTHY if final >= 80 else WARNING if final >= 50 else PAUSED
    if metrics.hard_bounces_24h >= bounce_limit:
        status = PAUSED
        reasons.insert(0, f"{metrics.hard_bounces_24h} hard bounces in the last 24 hours")
    if metrics.smtp_auth_failing:
        status = PAUSED
        reasons.insert(0, "SMTP login is failing (check the mailbox password / app password)")
    return HealthReport(score=final, status=status, reasons=reasons, metrics=metrics)


class MailboxHealthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.alerts = AlertService(db)
        self.audit_log = AuditLogRepository(db)

    # ─── Measuring ──────────────────────────────────────────────────────────────

    async def measure(self, mailbox: Integration, *, now: datetime | None = None) -> HealthMetrics:
        now = now or datetime.now(timezone.utc)
        config = mailbox.config or {}
        resumed_at = _parse(config.get("health_resumed_at"))
        since_7d = max(now - timedelta(days=7), resumed_at) if resumed_at else now - timedelta(days=7)
        since_24h = max(now - timedelta(hours=24), resumed_at) if resumed_at else now - timedelta(hours=24)
        mailbox_filter = _mailbox_filter(mailbox.id)
        org = Email.organization_id == mailbox.organization_id

        async def _sent(since: datetime) -> int:
            return await self.db.scalar(
                select(func.count(Email.id)).where(org, mailbox_filter, Email.sent_at.is_not(None), Email.sent_at >= since)
            ) or 0

        async def _bounces(since: datetime) -> int:
            return await self.db.scalar(
                select(func.count(func.distinct(EmailEvent.email_id)))
                .join(Email, Email.id == EmailEvent.email_id)
                .where(
                    org, mailbox_filter,
                    EmailEvent.event_type == EmailEventTypeEnum.BOUNCED.value,
                    EmailEvent.occurred_at >= since,
                    func.coalesce(EmailEvent.metadata_["bounce_type"].astext, "hard") == "hard",
                )
            ) or 0

        reply_kinds = ("reply", "unsubscribe")
        replies = await self.db.scalar(
            select(func.count(Message.id)).where(
                Message.mailbox_id == mailbox.id, Message.kind.in_(reply_kinds), Message.received_at >= since_7d
            )
        ) or 0
        spam_replies = await self.db.scalar(
            select(func.count(Message.id)).where(
                Message.mailbox_id == mailbox.id, Message.kind.in_(reply_kinds),
                Message.folder == "spam", Message.received_at >= since_7d,
            )
        ) or 0
        failed_states = ("failed", "scheduled")
        smtp_errors = await self.db.scalar(
            select(func.count(Email.id)).where(
                org, mailbox_filter, Email.current_status.in_(failed_states),
                Email.send_error.like(f"{_SMTP_ERROR_PREFIX}%"), Email.updated_at >= since_7d,
            )
        ) or 0
        last_auth_failure = await self.db.scalar(
            select(func.max(Email.updated_at)).where(
                org, mailbox_filter, Email.current_status.in_(failed_states), Email.updated_at >= since_24h,
                or_(*[Email.send_error.ilike(pattern) for pattern in _AUTH_ERROR_PATTERNS]),
            )
        )
        last_sent = await self.db.scalar(select(func.max(Email.sent_at)).where(org, mailbox_filter))

        return HealthMetrics(
            sent=await _sent(since_7d), hard_bounces=await _bounces(since_7d),
            replies=replies, spam_replies=spam_replies, smtp_errors=smtp_errors,
            sent_24h=await _sent(since_24h), hard_bounces_24h=await _bounces(since_24h),
            smtp_auth_failing=bool(last_auth_failure and (last_sent is None or last_auth_failure > last_sent)),
            imap_failing=bool(config.get("inbound_enabled") and config.get("inbound_last_error")),
        )

    # ─── Evaluating ─────────────────────────────────────────────────────────────

    async def evaluate(self, mailbox: Integration, *, now: datetime | None = None) -> HealthReport:
        """Score the mailbox, store the result and alert on a state change.
        A paused mailbox stays paused whatever the new score says."""
        now = now or datetime.now(timezone.utc)
        report = score_from(await self.measure(mailbox, now=now))
        previous = health_status(mailbox)
        status = PAUSED if previous == PAUSED else report.status

        patch: dict = {
            "health_status": status, "health_score": report.score,
            "health_metrics": asdict(report.metrics), "health_checked_at": now.isoformat(),
        }
        if status != PAUSED:
            patch["health_reason"] = report.reason
        if status == PAUSED and previous != PAUSED:
            patch["health_paused_at"] = now.isoformat()
            patch["health_reason"] = report.reason
        await self._merge_config(mailbox, patch)

        label = mailbox.external_account_email or mailbox.name
        if status == PAUSED and previous != PAUSED:
            await self.audit_log.record(
                organization_id=mailbox.organization_id, actor_id=None, actor_email=None,
                action=AuditActionEnum.UPDATE, resource_type="sender_mailbox", resource_id=mailbox.id,
                changes={"event": "mailbox_health_paused", "reason": report.reason, "score": report.score},
            )
            await self.db.commit()
            await self.alerts.raise_alert(
                mailbox.organization_id, notification_type=NotificationTypeEnum.MAILBOX_PAUSED,
                title=f"Mailbox paused: {label}",
                body=f"Campaign sending from {label} has stopped: {report.reason}. "
                "Fix the cause, then resume the mailbox in Settings.",
                action_path="/settings/organization", entity_type="sender_mailbox", entity_id=mailbox.id,
            )
        elif status == WARNING and previous == HEALTHY:
            await self.alerts.raise_alert(
                mailbox.organization_id, notification_type=NotificationTypeEnum.MAILBOX_HEALTH_WARNING,
                title=f"Mailbox health warning: {label}",
                body=f"Health score {report.score}/100 ({report.reason}). Its daily cap is halved until it recovers.",
                action_path="/settings/organization", entity_type="sender_mailbox", entity_id=mailbox.id,
                send_email=False,
            )
        report.status = status
        return report

    async def evaluate_by_id(self, mailbox_id: uuid.UUID) -> HealthReport | None:
        mailbox = await self.db.scalar(
            select(Integration).where(Integration.id == mailbox_id, Integration.deleted_at.is_(None))
        )
        if mailbox is None or mailbox.integration_type != "smtp":
            return None
        return await self.evaluate(mailbox)

    async def check_inbound_polling(self, mailbox: Integration, *, now: datetime | None = None) -> bool:
        """Alert once when IMAP polling has been failing for longer than
        `inbound_failing_alert_minutes`. Replies, bounces and unsubscribes
        all arrive this way, so a silent failure hides everything. The flag
        is cleared by the poller's next success. Returns True if it alerted."""
        now = now or datetime.now(timezone.utc)
        config = mailbox.config or {}
        failing_since = _parse(config.get("inbound_failing_since"))
        if not config.get("inbound_enabled") or failing_since is None or config.get("inbound_failing_alerted"):
            return False
        minutes = get_settings().inbound_failing_alert_minutes
        if now - failing_since < timedelta(minutes=minutes):
            return False
        await self._merge_config(mailbox, {"inbound_failing_alerted": True})
        label = mailbox.external_account_email or mailbox.name
        await self.alerts.raise_alert(
            mailbox.organization_id, notification_type=NotificationTypeEnum.INBOUND_POLLING_FAILING,
            title=f"Not receiving replies for {label}",
            body=f"Reading {label} has failed for more than {minutes} minutes, so replies, bounces and "
            f"unsubscribes are not coming in. Last error: {config.get('inbound_last_error') or 'unknown'}.",
            action_path="/settings/organization", entity_type="sender_mailbox", entity_id=mailbox.id,
        )
        return True

    async def all_mailboxes(self) -> list[Integration]:
        return list(
            await self.db.scalars(
                select(Integration).where(
                    Integration.integration_type == "smtp", Integration.user_id.is_(None),
                    Integration.deleted_at.is_(None),
                )
            )
        )

    async def resume(self, mailbox: Integration, *, actor: User) -> None:
        """A person has dealt with the cause. The counting window restarts
        now, so the old bounces don't pause the mailbox again."""
        now = datetime.now(timezone.utc)
        reason = (mailbox.config or {}).get("health_reason")
        await self._merge_config(
            mailbox,
            {
                "health_status": HEALTHY, "health_score": 100, "health_reason": None,
                "health_paused_at": None, "health_resumed_at": now.isoformat(), "health_checked_at": now.isoformat(),
            },
        )
        await self.audit_log.record(
            organization_id=mailbox.organization_id, actor_id=actor.id, actor_email=actor.email,
            action=AuditActionEnum.UPDATE, resource_type="sender_mailbox", resource_id=mailbox.id,
            changes={"event": "mailbox_health_resumed", "previous_reason": reason},
        )
        await self.db.commit()

    async def _merge_config(self, mailbox: Integration, patch: dict) -> None:
        """`config || patch` in one statement, so a concurrent writer of other
        keys (the IMAP poller, the pacing reservation) is not overwritten."""
        await self.db.execute(
            text("UPDATE integrations SET config = COALESCE(config, '{}'::jsonb) || CAST(:patch AS jsonb) WHERE id = :id"),
            {"patch": json.dumps(patch), "id": mailbox.id},
        )
        await self.db.commit()
        await self.db.refresh(mailbox, ["config"])


def _parse(raw) -> datetime | None:
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(str(raw))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
