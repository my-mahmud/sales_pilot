"""
Mailbox ramp-up (M4 safe sending).

A new mailbox may not send its full `daily_send_limit` from day one: mail
providers judge a sender by its history, and a fresh mailbox that jumps
straight to 100 cold emails a day looks like a spammer. So each mailbox
climbs a week-by-week cap (`Settings.mailbox_ramp_up_schedule`, e.g.
10 -> 20 -> 35 -> 50 a day) counted from `config.ramp_up_started_at`, or the
day the mailbox was connected. After the last week the mailbox's own limit
applies. A mailbox that was already warmed elsewhere can switch this off
(`config.ramp_up_enabled = false`).

Pure functions over the Integration row, so the send engine's last gate,
the scheduler's mailbox picker and the settings views all read one answer.
"""

from datetime import datetime, timezone

from app.core.config import get_settings
from app.models.remaining_domains import Integration


def ramp_up_enabled(mailbox: Integration) -> bool:
    return bool((mailbox.config or {}).get("ramp_up_enabled", True))


def ramp_up_started_at(mailbox: Integration) -> datetime:
    raw = (mailbox.config or {}).get("ramp_up_started_at")
    if raw:
        try:
            parsed = datetime.fromisoformat(str(raw))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    created = mailbox.created_at or datetime.now(timezone.utc)
    return created if created.tzinfo else created.replace(tzinfo=timezone.utc)


def ramp_up_cap(mailbox: Integration, *, now: datetime | None = None) -> int | None:
    """Today's ramp-up cap, or None once the mailbox has finished ramping up
    (or ramp-up is off) and only its own daily limit applies."""
    if not ramp_up_enabled(mailbox):
        return None
    schedule = list(get_settings().mailbox_ramp_up_schedule or [])
    if not schedule:
        return None
    age_days = max(((now or datetime.now(timezone.utc)) - ramp_up_started_at(mailbox)).days, 0)
    week = age_days // 7
    return int(schedule[week]) if week < len(schedule) else None


def configured_daily_limit(mailbox: Integration) -> int:
    config = mailbox.config or {}
    return int(config.get("daily_send_limit") or get_settings().outreach_daily_send_limit_default)


def effective_daily_limit(mailbox: Integration, *, now: datetime | None = None) -> int:
    """What this mailbox may send today: its own limit, lowered by ramp-up,
    and halved while its health score is in warning (M5)."""
    limit = configured_daily_limit(mailbox)
    cap = ramp_up_cap(mailbox, now=now)
    limit = min(limit, cap) if cap is not None else limit
    if (mailbox.config or {}).get("health_status") == "warning":
        limit = max(limit // 2, 1)
    return limit
