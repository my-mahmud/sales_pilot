"""
Redis-backed daily counter for the `ai_emails_per_day` plan limit.

Mirrors `app.security.rate_limit`'s exact fixed-window shape — INCR +
EXPIRE-on-first-write, self-expiring via TTL rather than a cleanup job — same
reasoning as that module's own docstring: read/written on every AI-generated
email send, a hot path that should not add write load to the primary
database.

`increment_ai_emails_sent_today` is a *reservation*, not a confirmation —
`EntitlementService.reserve_ai_email_send` calls it before a send is
attempted (atomic INCR-first, so a race between concurrent requests can never
let the count exceed the limit), and `decrement_ai_emails_sent_today` releases
that reservation if the attempt it was held for doesn't end up succeeding
(over quota, or the send itself fails) — a rejected or failed send must not
permanently consume a day's quota.
"""

import uuid
from datetime import datetime, timezone

from redis.asyncio import Redis

_SECONDS_PER_DAY = 86400


def _today() -> str:
    # UTC, matching every other day-boundary timestamp in this codebase
    # (see `docs/billing-architecture.md` §5.2 — no organization-timezone
    # concept is in active use for billing counters).
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _ai_email_key(organization_id: uuid.UUID, date: str) -> str:
    return f"billing:usage:{organization_id}:ai_emails:{date}"


async def get_ai_emails_sent_today(redis: Redis, organization_id: uuid.UUID) -> int:
    value = await redis.get(_ai_email_key(organization_id, _today()))
    return int(value) if value is not None else 0


async def increment_ai_emails_sent_today(redis: Redis, organization_id: uuid.UUID) -> int:
    key = _ai_email_key(organization_id, _today())
    count = await redis.incr(key)
    if count == 1:
        await redis.expire(key, _SECONDS_PER_DAY)
    return count


async def decrement_ai_emails_sent_today(redis: Redis, organization_id: uuid.UUID) -> None:
    key = _ai_email_key(organization_id, _today())
    new_value = await redis.decr(key)
    if new_value < 0:
        # A redelivered/duplicate release (or a decrement racing a fresh
        # first-increment that hasn't set its EXPIRE yet) must never leave a
        # negative counter sitting around — clamp back to zero, preserving
        # whatever TTL is already set.
        await redis.set(key, 0, keepttl=True)
