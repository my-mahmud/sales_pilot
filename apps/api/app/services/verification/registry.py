"""Provider catalogue and credential resolution.

A provider is *configured* when it has what it needs to run (API key, or base
URL for Reacher) from the organization's settings or, failing that, from the
platform environment (app/core/config.py). It is *available* when it is also
enabled. Only available providers can be put in a pipeline.
"""

from dataclasses import dataclass

import httpx

from app.core.config import get_settings
from app.models.crm.verification import EmailVerificationProviderConfig
from app.security.crypto import decrypt_secret
from app.services.verification.providers.hunter import HunterProvider
from app.services.verification.providers.internal import InternalProvider
from app.services.verification.providers.neverbounce import NeverBounceProvider
from app.services.verification.providers.reacher import ReacherProvider
from app.services.verification.providers.zerobounce import ZeroBounceProvider
from app.services.verification.types import (
    EXTERNAL_PROVIDERS,
    HUNTER,
    INTERNAL,
    NEVERBOUNCE,
    REACHER,
    ZEROBOUNCE,
    VerificationProvider,
)


@dataclass(frozen=True)
class ProviderInfo:
    name: str
    label: str
    kind: str  # built_in, self_hosted, paid
    description: str
    needs_api_key: bool
    needs_base_url: bool
    requests_per_second: int


PROVIDER_INFO: dict[str, ProviderInfo] = {
    INTERNAL: ProviderInfo(
        INTERNAL, "Basic checks", "built_in",
        "Syntax, domain, MX records, disposable and role-based addresses. Free, always runs first.",
        False, False, 50,
    ),
    REACHER: ProviderInfo(
        REACHER, "Reacher", "self_hosted",
        "Open-source SMTP check on your own server (needs outbound port 25). Free per check.",
        False, True, 5,
    ),
    ZEROBOUNCE: ProviderInfo(
        ZEROBOUNCE, "ZeroBounce", "paid", "Paid verification API. Unknown results are not charged.", True, False, 10,
    ),
    NEVERBOUNCE: ProviderInfo(
        NEVERBOUNCE, "NeverBounce", "paid", "Paid verification API. Unknown results are not charged.", True, False, 10,
    ),
    HUNTER: ProviderInfo(
        HUNTER, "Hunter", "paid", "Hunter email verifier. One verification credit per check.", True, False, 10,
    ),
}


@dataclass(frozen=True)
class ResolvedProvider:
    name: str
    info: ProviderInfo
    configured: bool
    enabled: bool
    credential_source: str | None  # organization, environment, None
    api_key: str | None
    base_url: str | None
    monthly_quota: int | None
    cost_per_check: float | None
    config: EmailVerificationProviderConfig | None

    @property
    def available(self) -> bool:
        return self.configured and self.enabled


def resolve_provider(name: str, config: EmailVerificationProviderConfig | None) -> ResolvedProvider:
    info = PROVIDER_INFO[name]
    if name == INTERNAL:
        return ResolvedProvider(name, info, True, True, None, None, None, None, None, None)

    settings = get_settings()
    env_key = {
        ZEROBOUNCE: settings.zerobounce_api_key,
        NEVERBOUNCE: settings.neverbounce_api_key,
        HUNTER: settings.hunter_api_key,
        REACHER: settings.reacher_secret,
    }[name]
    env_url = settings.reacher_base_url if name == REACHER else None

    org_key = decrypt_secret(config.api_key_encrypted) if config and config.api_key_encrypted else None
    org_url = config.base_url if config else None
    api_key = org_key or env_key or None
    base_url = org_url or env_url or None

    if info.needs_base_url:
        configured = bool(base_url)
        source = ("organization" if org_url else "environment") if configured else None
    else:
        configured = bool(api_key)
        source = ("organization" if org_key else "environment") if configured else None

    enabled = config.enabled if config is not None else True
    return ResolvedProvider(
        name, info, configured, enabled, source, api_key, base_url,
        config.monthly_quota if config else None,
        config.cost_per_check if config else None,
        config,
    )


# Tests replace adapters here: {"zerobounce": FakeProvider(...)}.
ADAPTER_OVERRIDES: dict[str, VerificationProvider] = {}


def build_adapter(resolved: ResolvedProvider, client: httpx.AsyncClient) -> VerificationProvider:
    if resolved.name in ADAPTER_OVERRIDES:
        return ADAPTER_OVERRIDES[resolved.name]
    if resolved.name == INTERNAL:
        return InternalProvider()
    if resolved.name == REACHER:
        return ReacherProvider(resolved.base_url or "", resolved.api_key, client)
    if resolved.name == ZEROBOUNCE:
        return ZeroBounceProvider(resolved.api_key or "", client)
    if resolved.name == NEVERBOUNCE:
        return NeverBounceProvider(resolved.api_key or "", client)
    if resolved.name == HUNTER:
        return HunterProvider(resolved.api_key or "", client)
    raise KeyError(resolved.name)


def is_external(name: str) -> bool:
    return name in EXTERNAL_PROVIDERS
