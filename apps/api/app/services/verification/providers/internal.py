"""Built-in checks (always step 0, free): syntax, domain, MX, disposable
domain, role-based and free-provider flags.

Internal never returns `valid`: it can't confirm a mailbox exists. It returns
`invalid` (bad syntax, domain doesn't exist, domain refuses mail), `risky`
(disposable domain) or `unknown` (everything looks fine, or DNS timed out).
"""

from functools import lru_cache
from pathlib import Path

import dns.asyncresolver
import dns.exception
import dns.resolver
from email_validator import EmailNotValidError, validate_email

from app.services.verification.types import INTERNAL, ProviderCheck, VerificationStatus

DNS_TIMEOUT_SECONDS = 3.0

ROLE_LOCAL_PARTS = frozenset({
    "admin", "administrator", "billing", "contact", "customerservice", "enquiries", "feedback",
    "hello", "help", "hr", "info", "inquiries", "jobs", "legal", "mail", "marketing", "media",
    "news", "newsletter", "no-reply", "noreply", "office", "orders", "postmaster", "press",
    "privacy", "recruitment", "sales", "security", "service", "support", "team", "webmaster",
})

FREE_PROVIDER_DOMAINS = frozenset({
    "aol.com", "gmail.com", "googlemail.com", "gmx.com", "gmx.de", "hotmail.com", "hotmail.co.uk",
    "icloud.com", "live.com", "mail.com", "mail.ru", "me.com", "msn.com", "outlook.com",
    "proton.me", "protonmail.com", "yahoo.com", "yahoo.co.uk", "yahoo.co.in", "yandex.com",
    "yandex.ru", "zoho.com",
})


@lru_cache
def disposable_domains() -> frozenset[str]:
    path = Path(__file__).resolve().parent.parent / "data" / "disposable_domains.txt"
    lines = path.read_text(encoding="utf-8").splitlines()
    return frozenset(line.strip().lower() for line in lines if line.strip() and not line.startswith("#"))


class InternalProvider:
    name = INTERNAL

    def __init__(self) -> None:
        # Per-instance DNS cache: a bulk job checks many addresses at the same domain.
        self._domain_cache: dict[str, tuple[str, str | None, dict]] = {}

    async def credits(self) -> int | None:
        return None

    async def verify(self, email: str) -> ProviderCheck:
        try:
            parsed = validate_email(email, check_deliverability=False)
        except EmailNotValidError as exc:
            return ProviderCheck(
                status=VerificationStatus.INVALID, provider_status="bad_syntax", sub_status="bad_syntax",
                raw={"error": str(exc)},
            )

        local = parsed.local_part.lower()
        domain = parsed.ascii_domain.lower()
        flags: dict = {
            "is_disposable": domain in disposable_domains(),
            "is_role_based": local.split("+", 1)[0] in ROLE_LOCAL_PARTS,
            "is_free_provider": domain in FREE_PROVIDER_DOMAINS,
        }

        if domain not in self._domain_cache:
            self._domain_cache[domain] = await _check_domain(domain)
        dns_status, dns_reason, dns_flags = self._domain_cache[domain]
        flags.update(dns_flags)
        raw = {"domain": domain, "dns": dns_reason or "ok"}

        if dns_status == "invalid":
            return ProviderCheck(VerificationStatus.INVALID, "domain", dns_reason, flags, raw)
        if flags["is_disposable"]:
            return ProviderCheck(VerificationStatus.RISKY, "disposable", "disposable", flags, raw)
        sub_status = dns_reason or ("role_based" if flags["is_role_based"] else None)
        return ProviderCheck(VerificationStatus.UNKNOWN, "checks_passed", sub_status, flags, raw)


async def _check_domain(domain: str) -> tuple[str, str | None, dict]:
    """("ok" | "invalid" | "unknown", reason, flags)."""
    resolver = dns.asyncresolver.Resolver()
    resolver.lifetime = DNS_TIMEOUT_SECONDS
    try:
        answer = await resolver.resolve(domain, "MX")
        records = sorted(answer, key=lambda r: r.preference)
        hosts = [str(r.exchange).rstrip(".") for r in records]
        # RFC 7505 null MX: "0 ." means the domain accepts no mail.
        if len(hosts) == 1 and hosts[0] == "":
            return "invalid", "domain_rejects_mail", {"mx_found": False}
        return "ok", None, {"mx_found": True, "mx_host": hosts[0] if hosts else None}
    except dns.resolver.NXDOMAIN:
        return "invalid", "domain_not_found", {"mx_found": False}
    except dns.resolver.NoAnswer:
        # No MX: mail can still go to the domain's A/AAAA record (RFC 5321 5.1).
        for record_type in ("A", "AAAA"):
            try:
                await resolver.resolve(domain, record_type)
                return "unknown", "no_mx_records", {"mx_found": False}
            except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
                continue
            except dns.exception.DNSException:
                return "unknown", "dns_error", {"mx_found": None}
        return "invalid", "no_mail_server", {"mx_found": False}
    except dns.exception.Timeout:
        return "unknown", "dns_timeout", {"mx_found": None}
    except dns.exception.DNSException:
        return "unknown", "dns_error", {"mx_found": None}
