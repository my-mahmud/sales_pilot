"""ZeroBounce v2: single validate + credits.

GET https://api.zerobounce.net/v2/validate?api_key&email&ip_address
GET https://api.zerobounce.net/v2/getcredits?api_key   ({"Credits": "-1"} = bad key)

Errors come back as HTTP 200 with {"error": "..."}. ZeroBounce does not charge
for `unknown` results, so those count 0 credits here.
"""

from typing import Any

import httpx

from app.services.verification.providers._http import request_json, truthy
from app.services.verification.types import (
    ZEROBOUNCE,
    ProviderAuthError,
    ProviderBadResponse,
    ProviderCheck,
    ProviderQuotaExceeded,
    VerificationStatus,
)

BASE_URL = "https://api.zerobounce.net/v2"

_STATUS_MAP = {
    "valid": VerificationStatus.VALID,
    "invalid": VerificationStatus.INVALID,
    "catch-all": VerificationStatus.CATCH_ALL,
    "unknown": VerificationStatus.UNKNOWN,
    "spamtrap": VerificationStatus.RISKY,
    "abuse": VerificationStatus.RISKY,
    "do_not_mail": VerificationStatus.RISKY,
}


class ZeroBounceProvider:
    name = ZEROBOUNCE

    def __init__(self, api_key: str, client: httpx.AsyncClient) -> None:
        self.api_key = api_key
        self.client = client

    async def credits(self) -> int | None:
        _code, body = await request_json(
            self.client, "GET", f"{BASE_URL}/getcredits", provider="ZeroBounce", params={"api_key": self.api_key},
        )
        try:
            credits = int(float(body.get("Credits")))
        except (TypeError, ValueError) as exc:
            raise ProviderBadResponse("ZeroBounce credits response was not understood.", raw=body) from exc
        if credits < 0:
            raise ProviderAuthError("ZeroBounce rejected the API key.")
        return credits

    async def verify(self, email: str) -> ProviderCheck:
        _code, body = await request_json(
            self.client, "GET", f"{BASE_URL}/validate", provider="ZeroBounce",
            params={"api_key": self.api_key, "email": email, "ip_address": "", "timeout": 30}, timeout=45.0,
        )
        return map_zerobounce(body)


def map_zerobounce(body: dict[str, Any]) -> ProviderCheck:
    if body.get("error"):
        message = str(body["error"])
        lowered = message.lower()
        if "credit" in lowered:
            raise ProviderQuotaExceeded(f"ZeroBounce: {message}", raw=body)
        if "key" in lowered:
            raise ProviderAuthError(f"ZeroBounce: {message}", raw=body)
        raise ProviderBadResponse(f"ZeroBounce: {message}", raw=body)

    provider_status = str(body.get("status") or "").lower()
    if provider_status not in _STATUS_MAP:
        raise ProviderBadResponse(f"ZeroBounce returned unknown status {provider_status!r}.", raw=body)
    status = _STATUS_MAP[provider_status]
    sub_status = (body.get("sub_status") or "") or None
    if provider_status in ("spamtrap", "abuse") and not sub_status:
        sub_status = provider_status
    flags = {
        "mx_found": truthy(body.get("mx_found")),
        "is_free_provider": truthy(body.get("free_email")),
        "is_catch_all": provider_status == "catch-all",
        "is_disposable": sub_status == "disposable",
        "is_role_based": sub_status == "role_based",
        "did_you_mean": body.get("did_you_mean") or None,
    }
    credits_used = 0 if status is VerificationStatus.UNKNOWN else 1
    return ProviderCheck(status, provider_status, sub_status, flags, body, credits_used)
