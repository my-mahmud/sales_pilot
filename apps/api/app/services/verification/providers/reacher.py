"""Reacher (open-source `check-if-email-exists`), self-hosted.

Runs on our own server that allows outbound port 25 (see
docs/crm/reacher-setup.md). One POST per email to `/v0/check_email`; the
optional shared secret goes in the `x-reacher-secret` header. Free: no credits.

`is_reachable` mapping: safe -> valid, invalid -> invalid,
risky -> catch_all (when smtp.is_catch_all) else risky, unknown -> unknown.
"""

from typing import Any

import httpx

from app.services.verification.providers._http import request_json, truthy
from app.services.verification.types import (
    REACHER,
    ProviderBadResponse,
    ProviderCheck,
    VerificationStatus,
)

# SMTP checks against slow servers can take close to a minute.
TIMEOUT_SECONDS = 90.0
# example.com publishes a null MX, so Reacher answers without opening SMTP.
TEST_EMAIL = "connection-test@example.com"


class ReacherProvider:
    name = REACHER

    def __init__(self, base_url: str, secret: str | None, client: httpx.AsyncClient) -> None:
        self.base_url = base_url.rstrip("/")
        self.secret = secret
        self.client = client

    async def credits(self) -> int | None:
        # Self-hosted: nothing to count. Used by "Test connection" to prove the server answers.
        await self.verify(TEST_EMAIL)
        return None

    async def verify(self, email: str) -> ProviderCheck:
        headers = {"x-reacher-secret": self.secret} if self.secret else None
        _code, body = await request_json(
            self.client, "POST", f"{self.base_url}/v0/check_email", provider="Reacher",
            json={"to_email": email}, headers=headers, timeout=TIMEOUT_SECONDS,
        )
        return map_reacher(body)


def map_reacher(body: dict[str, Any]) -> ProviderCheck:
    reachable = body.get("is_reachable")
    if reachable not in ("safe", "invalid", "risky", "unknown"):
        raise ProviderBadResponse("Reacher response has no is_reachable field.", raw=body)

    syntax = body.get("syntax") or {}
    mx = body.get("mx") or {}
    smtp = body.get("smtp") or {}
    misc = body.get("misc") or {}
    flags = {
        "mx_found": truthy(mx.get("accepts_mail")),
        "is_catch_all": truthy(smtp.get("is_catch_all")),
        "is_disposable": truthy(misc.get("is_disposable")),
        "is_role_based": truthy(misc.get("is_role_account")),
        "is_free_provider": truthy(misc.get("is_b2c")),
        "smtp_connected": truthy(smtp.get("can_connect_smtp")),
    }

    if reachable == "safe":
        return ProviderCheck(VerificationStatus.VALID, reachable, None, flags, body)

    if reachable == "invalid":
        if syntax and truthy(syntax.get("is_valid_syntax")) is False:
            sub = "bad_syntax"
        elif flags["mx_found"] is False:
            sub = "no_mail_server"
        elif truthy(smtp.get("is_disabled")):
            sub = "mailbox_disabled"
        elif truthy(smtp.get("has_full_inbox")):
            sub = "mailbox_full"
        else:
            sub = "mailbox_not_found"
        return ProviderCheck(VerificationStatus.INVALID, reachable, sub, flags, body)

    if reachable == "risky":
        if flags["is_catch_all"]:
            return ProviderCheck(VerificationStatus.CATCH_ALL, reachable, "catch_all", flags, body)
        if flags["is_disposable"]:
            sub = "disposable"
        elif truthy(smtp.get("has_full_inbox")):
            sub = "mailbox_full"
        elif flags["is_role_based"]:
            sub = "role_based"
        else:
            sub = None
        return ProviderCheck(VerificationStatus.RISKY, reachable, sub, flags, body)

    sub = "smtp_unavailable" if flags["smtp_connected"] is False else None
    return ProviderCheck(VerificationStatus.UNKNOWN, reachable, sub, flags, body)
