"""Hunter v2: email verifier + account. Only verification is used here;
email finding / domain search belong to enrichment (Phase 3).

GET https://api.hunter.io/v2/email-verifier?email&api_key
GET https://api.hunter.io/v2/account?api_key

HTTP 202 = verification still running at Hunter (retried). HTTP 222 = Hunter
could not finish the SMTP check (mapped to unknown). Hunter uses 403 for its
per-second rate limit and 429 for a used-up monthly plan.
`webmail` (Gmail, Outlook ...) is mapped by Hunter's `result` field.
"""

from typing import Any

import httpx

from app.services.verification.providers._http import request_json, truthy
from app.services.verification.types import (
    HUNTER,
    ProviderBadResponse,
    ProviderCheck,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderTemporaryError,
    VerificationStatus,
)

BASE_URL = "https://api.hunter.io/v2"

_STATUS_MAP = {
    "valid": VerificationStatus.VALID,
    "invalid": VerificationStatus.INVALID,
    "accept_all": VerificationStatus.CATCH_ALL,
    "disposable": VerificationStatus.RISKY,
    "unknown": VerificationStatus.UNKNOWN,
}
_RESULT_MAP = {
    "deliverable": VerificationStatus.VALID,
    "undeliverable": VerificationStatus.INVALID,
    "risky": VerificationStatus.RISKY,
}


class HunterProvider:
    name = HUNTER

    def __init__(self, api_key: str, client: httpx.AsyncClient) -> None:
        self.api_key = api_key
        self.client = client

    async def credits(self) -> int | None:
        _code, body = await request_json(
            self.client, "GET", f"{BASE_URL}/account", provider="Hunter", params={"api_key": self.api_key},
        )
        verifications = (((body.get("data") or {}).get("requests") or {}).get("verifications")) or {}
        try:
            return max(int(verifications.get("available", 0)) - int(verifications.get("used", 0)), 0)
        except (TypeError, ValueError) as exc:
            raise ProviderBadResponse("Hunter account response was not understood.", raw=body) from exc

    async def verify(self, email: str) -> ProviderCheck:
        code, body = await request_json(
            self.client, "GET", f"{BASE_URL}/email-verifier", provider="Hunter",
            params={"email": email, "api_key": self.api_key}, timeout=60.0, passthrough_statuses=(400, 403, 429, 451),
        )
        return map_hunter(code, body)


def map_hunter(code: int, body: dict[str, Any]) -> ProviderCheck:
    if code == 202:
        raise ProviderTemporaryError("Hunter is still verifying this address.", raw=body)
    if code == 403:
        raise ProviderRateLimited("Hunter rate limit reached.", retry_after=2.0, raw=body)
    if code == 429:
        raise ProviderQuotaExceeded("Hunter: the plan's verification limit is used up.", raw=body)
    if code in (400, 451):
        details = " ".join(str(e.get("details") or e.get("id") or "") for e in body.get("errors") or [])
        if any(word in details.lower() for word in ("quota", "limit", "credits", "plan")):
            raise ProviderQuotaExceeded(f"Hunter: {details}", raw=body)
        raise ProviderBadResponse(f"Hunter: {details or f'HTTP {code}'}", raw=body)

    data = body.get("data") or {}
    flags = {
        "mx_found": truthy(data.get("mx_records")),
        "is_catch_all": truthy(data.get("accept_all")),
        "is_disposable": truthy(data.get("disposable")),
        "is_free_provider": truthy(data.get("webmail")),
        "smtp_connected": truthy(data.get("smtp_server")),
        "score": data.get("score"),
    }
    if code == 222:
        return ProviderCheck(VerificationStatus.UNKNOWN, "smtp_failure", "smtp_unavailable", flags, body, 1)

    provider_status = str(data.get("status") or "").lower()
    result = str(data.get("result") or "").lower()
    if provider_status == "webmail":
        status = _RESULT_MAP.get(result, VerificationStatus.UNKNOWN)
    elif provider_status in _STATUS_MAP:
        status = _STATUS_MAP[provider_status]
    elif result in _RESULT_MAP:
        status = _RESULT_MAP[result]
    else:
        raise ProviderBadResponse(f"Hunter returned unknown status {provider_status!r}.", raw=body)
    sub_status = (
        "disposable" if flags["is_disposable"] else ("catch_all" if status is VerificationStatus.CATCH_ALL else None)
    )
    return ProviderCheck(status, provider_status or result, sub_status, flags, body, 1)
