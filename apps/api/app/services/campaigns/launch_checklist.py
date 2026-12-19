"""
Launch checklist (M4 safe sending): what must be true before a campaign may
start sending. `CampaignService.activate` refuses while any item fails, and
the campaign page shows the same list next to a disabled Activate button.

Items:

- **mailboxes**: there is a mailbox to send from, and every mailbox in the
  pool is switched on (a paused pool mailbox would hold every lead pinned to
  it). With no pool, the campaign's own mailbox, then the org default, then
  the platform mailbox count, the same order the send engine uses.
- **opt_out_line**: every template-based email step says how to opt out
  ("reply 'no' and I won't follow up", "unsubscribe", ...). A plain human
  line helps deliverability on top of the unsubscribe footer the send
  engine always appends. AI-written steps are covered by that footer, since
  their text does not exist until send time.
- **enrolled_leads**: at least one lead is enrolled and not finished.
- **dns** (M5): every sending domain passes SPF, DKIM, DMARC and MX (a
  DMARC `p=none` warning is allowed). A domain never checked is checked
  right here, once; after that the 6-hourly task keeps it fresh.
- **warmup** (M5): every sending mailbox has been warming for at least
  `mailbox_min_warmup_days`, or the user confirmed it was warmed elsewhere
  (`warmup_confirmed`), or turned ramp-up off because it already was.

The platform fallback mailbox is not the user's, so its DNS and warm-up are
not checked.
"""

import re
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.campaigns.models import Campaign, CampaignLead, SequenceStep
from app.models.enums import CampaignLeadStatusEnum, SequenceStepTypeEnum
from app.models.remaining_domains import Integration
from app.repositories.sequence_repository import SequenceRepository
from app.services.campaigns.mailbox_pool import MailboxPoolService
from app.services.campaigns.sequence_service import split_condition
from app.services.email.email_sender_settings_service import EmailSenderSettingsService
from app.services.email.mailbox_ramp_up import ramp_up_enabled, ramp_up_started_at
from app.services.monitoring.domain_dns import DomainDnsService, mailbox_domain
from app.services.monitoring.mailbox_health import is_health_paused

_UNFINISHED = (
    CampaignLeadStatusEnum.ENROLLED.value,
    CampaignLeadStatusEnum.IN_PROGRESS.value,
    CampaignLeadStatusEnum.PAUSED.value,
)

# Phrases that read as an opt-out line. Deliberately broad: the point is that
# the email gives the reader a way out, not a particular wording.
_OPT_OUT = re.compile(
    r"unsubscribe|opt[\s-]?out|not interested|not relevant|no longer (?:want|wish)|"
    r"(?:won'?t|will not|never) (?:email|e-mail|follow up|reach out|contact|bother|write)|"
    r"(?:stop|remove) (?:you|me|emailing|e-mailing|contacting|reaching|hearing|these)|"
    r"don'?t want to hear|reply (?:with )?[\"'“‘]?(?:stop|no|remove|unsubscribe)",
    re.IGNORECASE,
)


def has_opt_out_line(*texts: str | None) -> bool:
    return any(text and _OPT_OUT.search(_strip_tags(text)) for text in texts)


def _strip_tags(value: str) -> str:
    return re.sub(r"<[^>]+>", " ", value)


@dataclass
class ChecklistItem:
    key: str
    label: str
    passed: bool
    detail: str


@dataclass
class LaunchChecklist:
    items: list[ChecklistItem] = field(default_factory=list)

    @property
    def ready(self) -> bool:
        return all(item.passed for item in self.items)

    @property
    def failures(self) -> list[ChecklistItem]:
        return [item for item in self.items if not item.passed]


class LaunchChecklistService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.pool = MailboxPoolService(db)
        self.sender_settings = EmailSenderSettingsService(db)
        self.sequences = SequenceRepository(db)

    async def build(self, campaign: Campaign) -> LaunchChecklist:
        mailboxes = await self._sending_mailboxes(campaign)
        return LaunchChecklist(
            items=[
                await self._mailboxes(campaign),
                await self._dns(campaign, mailboxes),
                self._warmup(mailboxes),
                await self._opt_out_line(campaign),
                await self._enrolled_leads(campaign),
            ]
        )

    async def _sending_mailboxes(self, campaign: Campaign) -> list[Integration]:
        """The mailboxes this campaign would send from: its pool, else the
        org default. Empty when only the platform mailbox is left."""
        entries = await self.pool.pool(campaign)
        if entries:
            return [entry.mailbox for entry in entries]
        default = await self.sender_settings.resolve_default_mailbox(campaign.organization_id)
        return [default] if default is not None else []

    async def _dns(self, campaign: Campaign, mailboxes: list[Integration]) -> ChecklistItem:
        label = "Domain DNS (SPF, DKIM, DMARC)"
        domains = sorted({d for d in (mailbox_domain(m) for m in mailboxes) if d})
        if not domains:
            return ChecklistItem("dns", label, True, "Sends from the platform mailbox; nothing to check.")
        dns_service = DomainDnsService(self.db)
        rows = {row.domain: row for row in await dns_service.sync_domains(campaign.organization_id)}
        failing: list[str] = []
        warnings: list[str] = []
        for domain in domains:
            row = rows.get(domain)
            if row is None:
                continue
            if row.last_checked_at is None:
                row = await dns_service.check(row)
            if row.status == "fail":
                bad = [name.upper() for name, check in (row.checks or {}).items() if check.get("status") == "fail"]
                failing.append(f"{domain} ({', '.join(bad)})" if bad else domain)
            elif row.status == "unknown":
                failing.append(f"{domain} (not checked yet)")
            elif row.status == "warn":
                warnings.append(domain)
        if failing:
            return ChecklistItem(
                "dns", label, False, f"Fix DNS for {'; '.join(failing)}, then run the check again in Settings."
            )
        detail = f"{', '.join(domains)} passed."
        if warnings:
            detail += f" Warning on {', '.join(warnings)} (e.g. DMARC p=none): fine to start, tighten later."
        return ChecklistItem("dns", label, True, detail)

    def _warmup(self, mailboxes: list[Integration]) -> ChecklistItem:
        label = "Mailboxes warmed up"
        min_days = get_settings().mailbox_min_warmup_days
        if not mailboxes:
            return ChecklistItem("warmup", label, True, "Sends from the platform mailbox; nothing to check.")
        now = datetime.now(timezone.utc)
        cold: list[str] = []
        for mailbox in mailboxes:
            config = mailbox.config or {}
            if config.get("warmup_confirmed") or not ramp_up_enabled(mailbox):
                continue
            age = (now - ramp_up_started_at(mailbox)).days
            if age < min_days:
                cold.append(f"{_mailbox_label(mailbox)} ({age} of {min_days} days)")
        if cold:
            return ChecklistItem(
                "warmup", label, False,
                f"Still warming: {'; '.join(cold)}. Wait, or confirm in Settings that it was warmed elsewhere.",
            )
        return ChecklistItem("warmup", label, True, f"Every sending mailbox has warmed for {min_days}+ days.")

    async def _mailboxes(self, campaign: Campaign) -> ChecklistItem:
        label = "Sending mailboxes"
        entries = await self.pool.pool(campaign)
        if entries:
            paused = [entry.mailbox for entry in entries if not entry.mailbox.is_active]
            if paused:
                names = ", ".join(_mailbox_label(m) for m in paused)
                return ChecklistItem(
                    "mailboxes", label, False,
                    f"Paused mailbox in the pool: {names}. Reactivate it or remove it from the pool.",
                )
            unhealthy = [entry.mailbox for entry in entries if is_health_paused(entry.mailbox)]
            if unhealthy:
                names = ", ".join(_mailbox_label(m) for m in unhealthy)
                return ChecklistItem(
                    "mailboxes", label, False,
                    f"Paused by its health check: {names}. Fix the cause and resume it, or remove it from the pool.",
                )
            names = ", ".join(_mailbox_label(entry.mailbox) for entry in entries)
            noun = "mailbox" if len(entries) == 1 else "mailboxes"
            return ChecklistItem("mailboxes", label, True, f"Sends from {len(entries)} {noun}: {names}.")

        default = await self.sender_settings.resolve_default_mailbox(campaign.organization_id)
        if default is not None and is_health_paused(default):
            return ChecklistItem(
                "mailboxes", label, False,
                f"The organization default, {_mailbox_label(default)}, was paused by its health check.",
            )
        if default is not None:
            return ChecklistItem(
                "mailboxes", label, True,
                f"No pool chosen: sends from the organization default, {_mailbox_label(default)}.",
            )
        settings = get_settings()
        if settings.outreach_smtp_host and settings.outreach_smtp_password:
            return ChecklistItem("mailboxes", label, True, "No pool chosen: sends from the platform mailbox.")
        return ChecklistItem(
            "mailboxes", label, False, "Connect a sending mailbox in Settings and add it to this campaign's pool."
        )

    async def _opt_out_line(self, campaign: Campaign) -> ChecklistItem:
        label = "Opt-out line in every email"
        sequence = await self.sequences.get_first_active(campaign.id, campaign.organization_id)
        steps: list[SequenceStep] = [
            step for step in (sequence.steps if sequence else [])
            if step.step_type == SequenceStepTypeEnum.EMAIL.value and step.is_active
        ]
        if not steps:
            return ChecklistItem("opt_out_line", label, False, "Add at least one email step to the sequence.")

        missing: list[int] = []
        ai_steps = 0
        for step in steps:
            _rules, content_source = split_condition(step.condition)
            if content_source == "ai_personalized":
                ai_steps += 1
                continue
            template = step.email_template
            body_html = step.body_override or (template.body_html if template else None)
            body_text = None if step.body_override else (template.body_text if template else None)
            if not has_opt_out_line(body_html, body_text):
                missing.append(step.step_order)

        if missing:
            orders = ", ".join(str(order) for order in missing)
            return ChecklistItem(
                "opt_out_line", label, False,
                f"Step {orders} has no opt-out line. Add one, e.g. \"Not relevant? Reply 'no' and I won't follow up.\"",
            )
        detail = "Every template email tells the reader how to opt out."
        if ai_steps:
            detail += " AI-written steps carry the automatic unsubscribe footer."
        return ChecklistItem("opt_out_line", label, True, detail)

    async def _enrolled_leads(self, campaign: Campaign) -> ChecklistItem:
        count = await self.db.scalar(
            select(func.count(CampaignLead.id)).where(
                CampaignLead.campaign_id == campaign.id, CampaignLead.status.in_(_UNFINISHED)
            )
        ) or 0
        if count:
            noun = "lead" if count == 1 else "leads"
            return ChecklistItem("enrolled_leads", "Enrolled leads", True, f"{count} {noun} waiting to be emailed.")
        return ChecklistItem("enrolled_leads", "Enrolled leads", False, "Enroll at least one lead.")


def _mailbox_label(mailbox) -> str:
    return mailbox.external_account_email or mailbox.name
