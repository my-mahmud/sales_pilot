"""
Sending-domain DNS checks (M5 monitoring).

For every domain an organization sends from (the domain part of each SMTP
mailbox's address) this looks up:

- **SPF**: a `v=spf1` TXT record exists, there is only one, and when the
  mailbox sends through Google (`smtp.gmail.com`) it includes
  `_spf.google.com`. `+all` is a fail; `?all` a warning.
- **DKIM**: a key at `<selector>._domainkey.<domain>` for one of the
  domain's selectors (its own list, else `Settings.dkim_selectors_default`).
- **DMARC**: a `v=DMARC1` record at `_dmarc.<domain>`; `p=none` is a
  warning (monitoring only), `quarantine`/`reject` pass.
- **MX**: the domain accepts mail (needed for replies and bounces).

Results land on `sending_domains`, rolled up into pass / warn / fail. Runs
every 6 h (`metrics.check_sending_domains`), on demand from the UI, and the
first time the launch checklist meets a domain. A domain turning to fail
alerts once; it alerts again only after it has passed in between.
"""

import asyncio
import uuid
from datetime import datetime, timezone

import dns.exception
import dns.resolver
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.enums import NotificationTypeEnum
from app.models.remaining_domains import Integration, SendingDomain
from app.services.monitoring.alerts import AlertService

PASS = "pass"
WARN = "warn"
FAIL = "fail"
UNKNOWN = "unknown"
_RANK = {PASS: 0, WARN: 1, FAIL: 2}


def mailbox_domain(mailbox: Integration) -> str | None:
    address = mailbox.external_account_email or (mailbox.config or {}).get("username") or ""
    if "@" not in address:
        return None
    return address.rsplit("@", 1)[1].strip().lower() or None


def _uses_google(mailbox: Integration) -> bool:
    return "google" in ((mailbox.config or {}).get("host") or "").lower() or "gmail" in (
        (mailbox.config or {}).get("host") or ""
    ).lower()


def _resolve_txt_sync(name: str) -> list[str]:
    """TXT strings at `name`; [] when there is no such record."""
    resolver = dns.resolver.Resolver()
    timeout = get_settings().dns_check_timeout_seconds
    resolver.timeout = timeout
    resolver.lifetime = timeout
    try:
        answer = resolver.resolve(name, "TXT")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return []
    return [b"".join(record.strings).decode(errors="replace") for record in answer]


def _resolve_mx_sync(name: str) -> list[str]:
    resolver = dns.resolver.Resolver()
    timeout = get_settings().dns_check_timeout_seconds
    resolver.timeout = timeout
    resolver.lifetime = timeout
    try:
        answer = resolver.resolve(name, "MX")
    except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
        return []
    return sorted(str(record.exchange).rstrip(".") for record in answer)


async def resolve_txt(name: str) -> list[str]:
    return await asyncio.to_thread(_resolve_txt_sync, name)


async def resolve_mx(name: str) -> list[str]:
    return await asyncio.to_thread(_resolve_mx_sync, name)


def _tags(record: str) -> dict[str, str]:
    """`k=v; k=v` tag list (DKIM, DMARC) -> {k: v}, keys lower-cased."""
    tags: dict[str, str] = {}
    for part in record.split(";"):
        if "=" in part:
            key, value = part.split("=", 1)
            tags[key.strip().lower()] = value.strip()
    return tags


def _result(status: str, detail: str, value: str | list | None = None) -> dict:
    return {"status": status, "detail": detail, "value": value}


async def check_spf(domain: str, *, google: bool) -> dict:
    records = [r for r in await resolve_txt(domain) if r.lower().startswith("v=spf1")]
    if not records:
        return _result(FAIL, "No SPF record. Add a TXT record starting with v=spf1.")
    if len(records) > 1:
        return _result(FAIL, "More than one SPF record; receivers treat that as no SPF. Merge them into one.", records)
    record = records[0]
    lowered = record.lower()
    if google and "include:_spf.google.com" not in lowered:
        return _result(FAIL, "SPF does not include Google (include:_spf.google.com).", record)
    if "+all" in lowered:
        return _result(FAIL, "SPF ends in +all, which lets anyone send as this domain.", record)
    if "?all" in lowered:
        return _result(WARN, "SPF ends in ?all (neutral). Use ~all or -all.", record)
    return _result(PASS, "SPF is set.", record)


async def check_dkim(domain: str, selectors: list[str]) -> dict:
    for selector in selectors:
        for record in await resolve_txt(f"{selector}._domainkey.{domain}"):
            tags = _tags(record)
            if "p" not in tags:
                continue
            if not tags["p"]:
                return _result(FAIL, f"DKIM key at selector '{selector}' is empty (revoked).", selector)
            return _result(PASS, f"DKIM key found (selector '{selector}').", selector)
    return _result(
        FAIL,
        f"No DKIM key found for selectors: {', '.join(selectors)}. Turn on DKIM signing with your mail provider, "
        "or set this domain's selector.",
    )


async def check_dmarc(domain: str) -> dict:
    records = [r for r in await resolve_txt(f"_dmarc.{domain}") if r.lower().startswith("v=dmarc1")]
    if not records:
        return _result(FAIL, "No DMARC record. Add a TXT record at _dmarc with v=DMARC1; p=none to start.")
    record = records[0]
    policy = _tags(record).get("p", "").lower() or None
    if policy in ("quarantine", "reject"):
        return _result(PASS, f"DMARC policy is {policy}.", record)
    if policy == "none":
        return _result(WARN, "DMARC policy is p=none (monitoring only). Move to quarantine once reports are clean.", record)
    return _result(FAIL, "DMARC record has no valid policy (p=).", record)


async def check_mx(domain: str) -> dict:
    hosts = await resolve_mx(domain)
    if not hosts:
        return _result(FAIL, "No MX record: this domain can't receive replies or bounces.")
    return _result(PASS, f"Mail is received by {hosts[0]}.", hosts)


def rollup(checks: dict) -> str:
    worst = max((_RANK.get(check["status"], 2) for check in checks.values()), default=2)
    return {0: PASS, 1: WARN, 2: FAIL}[worst]


class DomainDnsService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db
        self.alerts = AlertService(db)

    async def mailboxes(self, organization_id: uuid.UUID) -> list[Integration]:
        return list(
            await self.db.scalars(
                select(Integration).where(
                    Integration.organization_id == organization_id, Integration.integration_type == "smtp",
                    Integration.user_id.is_(None), Integration.deleted_at.is_(None),
                )
            )
        )

    async def sync_domains(self, organization_id: uuid.UUID) -> list[SendingDomain]:
        """One row per domain in use; rows for domains no mailbox uses any
        more are kept (their history is still useful) but not re-checked."""
        wanted = {d for d in (mailbox_domain(m) for m in await self.mailboxes(organization_id)) if d}
        existing = {row.domain: row for row in await self.list_domains(organization_id)}
        for domain in sorted(wanted - existing.keys()):
            row = SendingDomain(organization_id=organization_id, domain=domain, status=UNKNOWN)
            self.db.add(row)
            existing[domain] = row
        await self.db.commit()
        return [existing[d] for d in sorted(wanted)]

    async def list_domains(self, organization_id: uuid.UUID) -> list[SendingDomain]:
        return list(
            await self.db.scalars(
                select(SendingDomain)
                .where(SendingDomain.organization_id == organization_id, SendingDomain.deleted_at.is_(None))
                .order_by(SendingDomain.domain)
            )
        )

    async def get(self, organization_id: uuid.UUID, domain_id: uuid.UUID) -> SendingDomain | None:
        return await self.db.scalar(
            select(SendingDomain).where(
                SendingDomain.id == domain_id, SendingDomain.organization_id == organization_id,
                SendingDomain.deleted_at.is_(None),
            )
        )

    async def check(self, row: SendingDomain, *, alert: bool = True) -> SendingDomain:
        mailboxes = [m for m in await self.mailboxes(row.organization_id) if mailbox_domain(m) == row.domain]
        google = any(_uses_google(m) for m in mailboxes)
        selectors = list(row.dkim_selectors or get_settings().dkim_selectors_default)
        try:
            checks = {
                "spf": await check_spf(row.domain, google=google),
                "dkim": await check_dkim(row.domain, selectors),
                "dmarc": await check_dmarc(row.domain),
                "mx": await check_mx(row.domain),
            }
        except dns.exception.DNSException as exc:
            # A timeout or broken resolver says nothing about the domain:
            # keep the last result rather than flagging a healthy domain.
            checks = dict(row.checks or {})
            checks["error"] = _result(UNKNOWN, f"DNS lookup failed: {exc}")
            row.checks = checks
            row.last_checked_at = datetime.now(timezone.utc)
            await self.db.commit()
            return row

        status = rollup(checks)
        row.checks = checks
        row.status = status
        row.last_checked_at = datetime.now(timezone.utc)
        should_alert = alert and status == FAIL and row.alerted_status != FAIL
        if status != FAIL:
            row.alerted_status = None
        elif should_alert:
            row.alerted_status = FAIL
        await self.db.commit()

        if should_alert:
            failing = ", ".join(name.upper() for name, check in checks.items() if check["status"] == FAIL)
            await self.alerts.raise_alert(
                row.organization_id, notification_type=NotificationTypeEnum.DOMAIN_DNS_FAILED,
                title=f"DNS check failed for {row.domain}",
                body=f"{failing} failing for {row.domain}. Mail from this domain is likely to land in spam "
                "until it is fixed.",
                action_path="/settings/organization", entity_type="sending_domain", entity_id=row.id,
            )
        return row

    async def check_organization(self, organization_id: uuid.UUID, *, only_unchecked: bool = False) -> list[SendingDomain]:
        rows = await self.sync_domains(organization_id)
        for row in rows:
            if only_unchecked and row.last_checked_at is not None:
                continue
            await self.check(row)
        return rows

    async def organizations_with_mailboxes(self) -> list[uuid.UUID]:
        return list(
            await self.db.scalars(
                select(Integration.organization_id).where(
                    Integration.integration_type == "smtp", Integration.user_id.is_(None),
                    Integration.deleted_at.is_(None),
                ).distinct()
            )
        )
