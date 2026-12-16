"""HTTP plumbing shared by the external adapters: maps transport failures and
common status codes onto the provider error taxonomy. API keys travel in query
params or headers and are never included in error messages."""

from typing import Any

import httpx

from app.services.verification.types import (
    ProviderAuthError,
    ProviderBadResponse,
    ProviderRateLimited,
    ProviderTemporaryError,
)


async def request_json(
    client: httpx.AsyncClient,
    method: str,
    url: str,
    *,
    provider: str,
    params: dict[str, Any] | None = None,
    json: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
    passthrough_statuses: tuple[int, ...] = (),
) -> tuple[int, dict[str, Any]]:
    """Returns (status_code, body). 2xx and `passthrough_statuses` come back to
    the caller; everything else raises a ProviderError."""
    try:
        response = await client.request(method, url, params=params, json=json, headers=headers, timeout=timeout)
    except httpx.TimeoutException as exc:
        raise ProviderTemporaryError(f"{provider} timed out.") from exc
    except httpx.HTTPError as exc:
        raise ProviderTemporaryError(f"Could not reach {provider}: {type(exc).__name__}.") from exc

    code = response.status_code
    body = _body(response)
    if code in passthrough_statuses or 200 <= code < 300:
        if not isinstance(body, dict):
            raise ProviderBadResponse(f"{provider} returned a non-JSON response.", raw={"status_code": code})
        return code, body

    raw = {"status_code": code, "body": body if isinstance(body, dict) else str(body)[:500]}
    if code in (401, 403):
        raise ProviderAuthError(f"{provider} rejected the credentials (HTTP {code}).", raw=raw)
    if code == 429:
        retry_after = _retry_after(response.headers.get("retry-after"))
        raise ProviderRateLimited(f"{provider} rate limit reached.", retry_after=retry_after, raw=raw)
    if code >= 500:
        raise ProviderTemporaryError(f"{provider} server error (HTTP {code}).", raw=raw)
    raise ProviderBadResponse(f"{provider} returned HTTP {code}.", raw=raw)


def _body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text


def _retry_after(value: str | None) -> float:
    try:
        return max(1.0, min(float(value), 60.0)) if value else 2.0
    except ValueError:
        return 2.0


def truthy(value: Any) -> bool | None:
    """Providers send booleans as true/"true"/"True"/1."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes")
