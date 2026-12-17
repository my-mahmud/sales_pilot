"""NeverBounce v4: single check + account info.

GET https://api.neverbounce.com/v4/single/check?key&email
GET https://api.neverbounce.com/v4/account/info?key

Every response carries "status": "success" or an error code
(auth_failure, temp_unavail, throttle_triggered, bad_referrer, general_failure).
NeverBounce does not charge for `unknown` results.
"""

from typing import Any

import httpx

from app.services.verification.providers._http import request_json
from app.services.verification.types import (
    NEVERBOUNCE,
    ProviderAuthError,
    ProviderBadResponse,
    ProviderCheck,
    ProviderQuotaExceeded,
    ProviderRateLimited,
    ProviderTemporaryError,
    VerificationStatus,
)

BASE_URL = "https://api.neverbounce.com/v4"

_RESULT_MAP = {
    "valid": VerificationStatus.VALID,
    "invalid": VerificationStatus.INVALID,
    "disposable": VerificationStatus.RISKY,
    "catchall": VerificationStatus.CATCH_ALL,
    "unknown": VerificationStatus.UNKNOWN,
}


class NeverBounceProvider:
    name = NEVERBOUNCE

    def __init__(self, api_key: str, client: httpx.AsyncClient) -> None:
        self.api_key = api_key
        self.client = client

    async def credits(self) -> int | None:
        _code, body = await request_json(
            self.client, "GET", f"{BASE_URL}/account/info", provider="NeverBounce", params={"key": self.api_key},
        )
        _raise_for_api_status(body)
        info = body.get("credits_info") or {}
        try:
            return int(info.get("paid_credits_remaining") or 0) + int(info.get("free_credits_remaining") or 0)
        except (TypeError, ValueError) as exc:
            raise ProviderBadResponse("NeverBounce account response was not understood.", raw=body) from exc

    async def verify(self, email: str) -> ProviderCheck:
        _code, body = await request_json(
            self.client, "GET", f"{BASE_URL}/single/check", provider="NeverBounce",
            params={"key": self.api_key, "email": email, "timeout": 30}, timeout=45.0,
        )
        return map_neverbounce(body)


def _raise_for_api_status(body: dict[str, Any]) -> None:
    api_status = body.get("status")
    if api_status == "success":
        return
    message = f"NeverBounce: {body.get('message') or api_status}"
    if api_status in ("auth_failure", "bad_referrer"):
        raise ProviderAuthError(message, raw=body)
    if api_status == "throttle_triggered":
        raise ProviderRateLimited(message, retry_after=5.0, raw=body)
    if api_status == "temp_unavail":
        raise ProviderTemporaryError(message, raw=body)
    if "credit" in str(body.get("message") or "").lower():
        raise ProviderQuotaExceeded(message, raw=body)
    raise ProviderBadResponse(message, raw=body)


def map_neverbounce(body: dict[str, Any]) -> ProviderCheck:
    _raise_for_api_status(body)
    result = str(body.get("result") or "").lower()
    if result not in _RESULT_MAP:
        raise ProviderBadResponse(f"NeverBounce returned unknown result {result!r}.", raw=body)
    status = _RESULT_MAP[result]
    nb_flags = set(body.get("flags") or [])
    flags = {
        "mx_found": "has_dns_mx" in nb_flags if nb_flags else None,
        "is_free_provider": "free_email_host" in nb_flags,
        "is_role_based": "role_account" in nb_flags,
        "is_disposable": result == "disposable" or "disposable_email" in nb_flags,
        "is_catch_all": result == "catchall",
        "did_you_mean": body.get("suggested_correction") or None,
    }
    sub_status = "disposable" if result == "disposable" else ("role_based" if flags["is_role_based"] else None)
    credits_used = 0 if status is VerificationStatus.UNKNOWN else 1
    return ProviderCheck(status, result, sub_status, flags, body, credits_used)
