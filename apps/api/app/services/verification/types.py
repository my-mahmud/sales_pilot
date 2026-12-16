"""Shared vocabulary of the verification module: statuses, step outcomes,
stop rules, the normalized provider result and the provider error taxonomy
(docs/crm/provider-interfaces.md). No I/O here."""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class VerificationStatus(StrEnum):
    PENDING = "pending"
    VALID = "valid"
    INVALID = "invalid"
    RISKY = "risky"
    CATCH_ALL = "catch_all"
    UNKNOWN = "unknown"
    ERROR = "error"


class StepOutcome(StrEnum):
    PASS = "pass"  # valid
    FAIL = "fail"  # invalid
    WARN = "warn"  # risky, catch_all
    INCONCLUSIVE = "inconclusive"  # unknown
    ERROR = "error"  # provider error after retries
    SKIPPED = "skipped"  # not run (see SkipReason)


class StopRule(StrEnum):
    STOP_ON_DEFINITIVE = "stop_on_definitive"  # stop at the first pass or fail
    STOP_ON_FAIL = "stop_on_fail"  # continue while steps pass
    RUN_ALL = "run_all"  # run every step


class SkipReason(StrEnum):
    STOPPED_EARLY = "stopped_early"
    INTERNAL_INVALID = "internal_invalid"
    QUOTA_REACHED = "quota_reached"
    PROVIDER_UNAVAILABLE = "provider_unavailable"
    CANCELLED = "cancelled"


class PipelineMode(StrEnum):
    DEFAULT = "default"
    SINGLE = "single"
    CUSTOM = "custom"


INTERNAL = "internal"
REACHER = "reacher"
ZEROBOUNCE = "zerobounce"
NEVERBOUNCE = "neverbounce"
HUNTER = "hunter"
EXTERNAL_PROVIDERS: tuple[str, ...] = (REACHER, ZEROBOUNCE, NEVERBOUNCE, HUNTER)
ALL_PROVIDERS: tuple[str, ...] = (INTERNAL, *EXTERNAL_PROVIDERS)


@dataclass(frozen=True)
class ProviderCheck:
    """What an adapter returns for one email."""

    status: VerificationStatus
    provider_status: str | None = None
    sub_status: str | None = None
    flags: dict[str, Any] = field(default_factory=dict)
    raw: dict[str, Any] = field(default_factory=dict)
    credits_used: int = 0


class VerificationProvider(Protocol):
    name: str

    async def verify(self, email: str) -> ProviderCheck: ...

    async def credits(self) -> int | None:
        """Credits left at the provider (None = not applicable). Never charges a credit."""
        ...


# ─── Provider errors (raised by adapters, handled by the runner) ───────────────


class ProviderError(Exception):
    retryable = False

    def __init__(self, message: str, *, raw: dict | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.raw = raw or {}


class ProviderTemporaryError(ProviderError):
    """Timeout, 5xx, network, "still processing". Retried with backoff."""

    retryable = True


class ProviderRateLimited(ProviderError):
    """HTTP 429 / throttled. Retried after `retry_after` seconds."""

    retryable = True

    def __init__(self, message: str, *, retry_after: float = 2.0, raw: dict | None = None) -> None:
        super().__init__(message, raw=raw)
        self.retry_after = retry_after


class ProviderQuotaExceeded(ProviderError):
    """Out of credits at the provider. Later emails skip this provider."""


class ProviderAuthError(ProviderError):
    """Bad or missing API key / secret. Later emails skip this provider."""


class ProviderBadResponse(ProviderError):
    """Malformed or unexpected body."""


OUTCOME_FOR_STATUS: dict[VerificationStatus, StepOutcome] = {
    VerificationStatus.VALID: StepOutcome.PASS,
    VerificationStatus.INVALID: StepOutcome.FAIL,
    VerificationStatus.RISKY: StepOutcome.WARN,
    VerificationStatus.CATCH_ALL: StepOutcome.WARN,
    VerificationStatus.UNKNOWN: StepOutcome.INCONCLUSIVE,
    VerificationStatus.ERROR: StepOutcome.ERROR,
}
