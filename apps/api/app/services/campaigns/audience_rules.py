"""
Who in the CRM may receive a campaign's email.

One module, three callers, so the rules can never drift apart:

* the pre-flight report (`POST /campaigns/{id}/enroll/preflight`), read-only;
* audience enrollment (`POST /campaigns/{id}/enroll/audience`), which runs
  the same check and enrolls only the ready leads;
* the scheduler's send-time gate (`verification_block_reason`), which holds
  a queued lead whose address went bad or stale while it waited.

Every excluded lead gets exactly one reason: the first rule it fails, in
`REASON_ORDER`. Counts therefore add up to the selection size.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.campaigns.models import Campaign, CampaignLead
from app.models.communication.models import Email
from app.models.crm.models import Lead
from app.models.enums import CampaignLeadStatusEnum, CampaignStatusEnum, LeadStatusEnum
from app.services.campaigns.campaign_settings import get_audience_rules_dict
from app.services.verification.providers.internal import ROLE_LOCAL_PARTS

# Enrollment statuses that mean "this lead is still being worked by that
# campaign". PAUSED counts: a paused lead is usually mid-conversation.
_ACTIVE_ENROLLMENT = (
    CampaignLeadStatusEnum.ENROLLED.value,
    CampaignLeadStatusEnum.IN_PROGRESS.value,
    CampaignLeadStatusEnum.PAUSED.value,
)
_LIVE_CAMPAIGN = (CampaignStatusEnum.DRAFT.value, CampaignStatusEnum.ACTIVE.value, CampaignStatusEnum.PAUSED.value)
# Statuses of an Email that actually left a mailbox.
_SENT_STATUSES = ("sent", "delivered", "opened", "clicked", "replied", "bounced", "spam")

#: `CampaignLead.last_error` prefix the send-time verification gate writes;
#: how "resume held leads" finds them.
HELD_PREFIX = "Held: "

# Verdicts that will never become sendable by waiting.
_BAD_VERDICTS = frozenset({"invalid", "risky", "error"})


@dataclass(frozen=True)
class AudienceRules:
    """Each field is a setting with a safe default (plan §Stage 1)."""

    #: Only send to addresses whose latest verification verdict is `valid`.
    require_verified: bool = True
    #: Also accept `catch_all` verdicts (the domain accepts every address).
    allow_catch_all: bool = False
    #: A verdict older than this counts as unverified. 0 = never goes stale.
    max_verification_age_days: int = 30
    #: Skip leads still being worked by another live campaign.
    skip_active_elsewhere: bool = True
    #: Skip leads emailed (by anything) in the last N days. 0 = off.
    recent_contact_days: int = 30
    #: Skip role addresses such as info@, sales@, support@.
    skip_role_addresses: bool = True

    @classmethod
    def from_dict(cls, data: dict | None) -> AudienceRules:
        if not data:
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known and v is not None})

    def merged(self, overrides: dict | None) -> AudienceRules:
        if not overrides:
            return self
        return AudienceRules.from_dict({**asdict(self), **{k: v for k, v in overrides.items() if v is not None}})

    def to_dict(self) -> dict:
        return asdict(self)


def rules_for_campaign(campaign: Campaign) -> AudienceRules | None:
    """The campaign's stored rules, or None for a campaign that predates them."""
    stored = get_audience_rules_dict(campaign)
    return AudienceRules.from_dict(stored) if stored is not None else None


# ─── Reasons ─────────────────────────────────────────────────────────────────────

REASON_ORDER: tuple[str, ...] = (
    "no_email",
    "duplicate_email",
    "suppressed",
    "invalid",
    "not_verified",
    "catch_all",
    "stale_verification",
    "role_address",
    "already_enrolled",
    "active_elsewhere",
    "recently_contacted",
)

REASON_LABELS: dict[str, str] = {
    "no_email": "No email address",
    "duplicate_email": "Same address as another selected lead",
    "suppressed": "Suppressed (unsubscribed, bounced or complained)",
    "invalid": "Invalid or risky address",
    "not_verified": "Not verified yet",
    "catch_all": "Catch-all domain",
    "stale_verification": "Verification is too old",
    "role_address": "Role address (info@, sales@ ...)",
    "already_enrolled": "Already in this campaign",
    "active_elsewhere": "Active in another campaign",
    "recently_contacted": "Emailed recently",
    "no_lead": "Contact has no lead record",
}

#: Reasons that running verification can clear ("Verify now").
VERIFIABLE_REASONS = frozenset({"not_verified", "stale_verification"})


def _normalize(email: str | None) -> str | None:
    value = (email or "").strip().lower()
    return value or None


def is_role_address(email: str) -> bool:
    local = email.split("@", 1)[0].split("+", 1)[0].lower()
    return local in ROLE_LOCAL_PARTS


def verification_block_reason(
    lead: Lead, rules: AudienceRules, *, now: datetime | None = None, check_staleness: bool = True
) -> str | None:
    """The verification rule alone (no database access): what stops this
    lead's address from being emailed, or None. The scheduler calls it
    before every campaign email; `check_staleness` is off for follow-ups, so
    a sequence already under way isn't cut short just because a valid
    verdict aged past the limit."""
    if not rules.require_verified:
        return None
    verdict = (lead.email_verification_status or "").lower() or None
    if verdict in _BAD_VERDICTS:
        return "invalid"
    if verdict == "catch_all":
        if not rules.allow_catch_all:
            return "catch_all"
    elif verdict != "valid":
        return "not_verified"
    if check_staleness and rules.max_verification_age_days > 0:
        verified_at = lead.email_verified_at
        now = now or datetime.now(timezone.utc)
        if verified_at is None or verified_at < now - timedelta(days=rules.max_verification_age_days):
            return "stale_verification"
    return None


def describe_block(reason: str) -> str:
    return REASON_LABELS.get(reason, reason)


# ─── Batch evaluation ────────────────────────────────────────────────────────────


@dataclass
class ExcludedLead:
    lead_id: uuid.UUID
    full_name: str
    email: str | None
    reason: str


@dataclass
class AudienceReport:
    rules: AudienceRules
    total_selected: int
    ready_ids: list[uuid.UUID] = field(default_factory=list)
    excluded: list[ExcludedLead] = field(default_factory=list)
    #: Contacts in a list/segment with no lead to enroll.
    contacts_without_lead: int = 0

    def counts(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for item in self.excluded:
            out[item.reason] = out.get(item.reason, 0) + 1
        if self.contacts_without_lead:
            out["no_lead"] = self.contacts_without_lead
        return out

    def needs_verification_ids(self) -> list[uuid.UUID]:
        return [item.lead_id for item in self.excluded if item.reason in VERIFIABLE_REASONS]


async def _already_enrolled(db: AsyncSession, campaign_id: uuid.UUID, lead_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    rows = await db.scalars(
        select(CampaignLead.lead_id).where(CampaignLead.campaign_id == campaign_id, CampaignLead.lead_id.in_(lead_ids))
    )
    return set(rows)


async def _active_elsewhere(db: AsyncSession, campaign_id: uuid.UUID, lead_ids: list[uuid.UUID]) -> set[uuid.UUID]:
    rows = await db.scalars(
        select(CampaignLead.lead_id)
        .join(Campaign, Campaign.id == CampaignLead.campaign_id)
        .where(
            CampaignLead.lead_id.in_(lead_ids),
            CampaignLead.campaign_id != campaign_id,
            CampaignLead.status.in_(_ACTIVE_ENROLLMENT),
            Campaign.status.in_(_LIVE_CAMPAIGN),
            Campaign.deleted_at.is_(None),
        )
    )
    return set(rows)


async def _hard_bounced_addresses(db: AsyncSession, organization_id: uuid.UUID, emails: list[str]) -> set[str]:
    rows = await db.scalars(
        select(func.lower(Email.to_email)).where(
            Email.organization_id == organization_id,
            func.lower(Email.to_email).in_(emails),
            Email.current_status.in_(("bounced", "spam")),
        )
    )
    return set(rows)


async def _recently_emailed(
    db: AsyncSession, organization_id: uuid.UUID, lead_ids: list[uuid.UUID], emails: list[str], since: datetime
) -> tuple[set[uuid.UUID], set[str]]:
    rows = await db.execute(
        select(Email.lead_id, func.lower(Email.to_email)).where(
            Email.organization_id == organization_id,
            Email.sent_at >= since,
            Email.current_status.in_(_SENT_STATUSES),
            or_(Email.lead_id.in_(lead_ids), func.lower(Email.to_email).in_(emails)),
        )
    )
    by_lead: set[uuid.UUID] = set()
    by_email: set[str] = set()
    for lead_id, address in rows:
        by_lead.add(lead_id)
        if address:
            by_email.add(address)
    return by_lead, by_email


def _chunks(items: list, size: int = 1000) -> Iterable[list]:
    for start in range(0, len(items), size):
        yield items[start:start + size]


async def evaluate_audience(
    db: AsyncSession, campaign: Campaign, leads: list[Lead], rules: AudienceRules, *, now: datetime | None = None
) -> AudienceReport:
    """Sort the selected leads into ready / excluded-with-reason. Read-only."""
    now = now or datetime.now(timezone.utc)
    report = AudienceReport(rules=rules, total_selected=len(leads))
    if not leads:
        return report

    lead_ids = [lead.id for lead in leads]
    addresses = sorted({addr for addr in (_normalize(lead.email) for lead in leads) if addr})

    enrolled: set[uuid.UUID] = set()
    elsewhere: set[uuid.UUID] = set()
    bounced: set[str] = set()
    recent_leads: set[uuid.UUID] = set()
    recent_addresses: set[str] = set()
    for chunk in _chunks(lead_ids):
        enrolled |= await _already_enrolled(db, campaign.id, chunk)
        if rules.skip_active_elsewhere:
            elsewhere |= await _active_elsewhere(db, campaign.id, chunk)
    for chunk in _chunks(addresses):
        bounced |= await _hard_bounced_addresses(db, campaign.organization_id, chunk)
    if rules.recent_contact_days > 0:
        since = now - timedelta(days=rules.recent_contact_days)
        for lead_chunk in _chunks(leads):
            chunk_addresses = sorted({a for a in (_normalize(lead.email) for lead in lead_chunk) if a})
            got_leads, got_addresses = await _recently_emailed(
                db, campaign.organization_id, [lead.id for lead in lead_chunk], chunk_addresses, since
            )
            recent_leads |= got_leads
            recent_addresses |= got_addresses

    seen_addresses: set[str] = set()
    for lead in leads:
        address = _normalize(lead.email)
        reason: str | None = None
        if address is None:
            reason = "no_email"
        elif address in seen_addresses:
            reason = "duplicate_email"
        elif (
            lead.status in (LeadStatusEnum.UNSUBSCRIBED.value, LeadStatusEnum.BOUNCED.value)
            or address in bounced
        ):
            reason = "suppressed"
        else:
            reason = verification_block_reason(lead, rules, now=now)
            if reason is None and rules.skip_role_addresses and is_role_address(address):
                reason = "role_address"
            if reason is None and lead.id in enrolled:
                reason = "already_enrolled"
            if reason is None and lead.id in elsewhere:
                reason = "active_elsewhere"
            if reason is None and (lead.id in recent_leads or address in recent_addresses):
                reason = "recently_contacted"
        if address is not None:
            seen_addresses.add(address)

        if reason is None:
            report.ready_ids.append(lead.id)
        else:
            report.excluded.append(ExcludedLead(lead.id, lead.full_name, lead.email, reason))
    return report
