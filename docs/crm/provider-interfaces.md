# Provider Interfaces

Business code depends only on these protocols. Concrete adapters live in
`app/services/verification/` and `app/services/enrichment/` and are picked by org settings.
Credentials are stored with the existing encrypted `integrations` pattern and never logged.

## Email verification (Phase 2)

Decision 4: built-in checks ship first; ZeroBounce, NeverBounce and Hunter adapters come later
through this same interface.

```python
class VerificationStatus(StrEnum):
    PENDING = "pending"
    VALID = "valid"
    INVALID = "invalid"
    RISKY = "risky"
    CATCH_ALL = "catch_all"
    UNKNOWN = "unknown"
    ERROR = "error"

@dataclass(frozen=True)
class VerificationResult:
    email: str
    status: VerificationStatus
    provider: str                      # "internal", "zerobounce", "neverbounce", "hunter"
    provider_status: str | None        # raw code from the provider
    sub_status: str | None             # e.g. "disposable", "role_based", "mailbox_full"
    is_disposable: bool | None
    is_role_based: bool | None
    mx_found: bool | None
    raw: dict                          # retained 12 months (decision 13)
    checked_at: datetime

class EmailVerificationProvider(Protocol):
    name: str
    supports_bulk: bool
    async def verify(self, email: str) -> VerificationResult: ...
    async def verify_many(self, emails: list[str]) -> list[VerificationResult]: ...
    async def remaining_credits(self) -> int | None: ...
```

### Error taxonomy (raised by adapters, handled by the service)

| Exception | Meaning | Service behaviour |
|---|---|---|
| `ProviderTemporaryError` | timeout, 5xx, network | Retry with backoff (max 3), then `error` |
| `ProviderRateLimited(retry_after)` | 429 | Requeue after `retry_after`; does not count as an attempt |
| `ProviderQuotaExceeded` | out of credits | Stop bulk job cleanly, report remaining count |
| `ProviderAuthError` | bad key | Fail job, alert admin, no retry |
| `ProviderBadResponse` | malformed body | Store as `error` with raw payload |

### Status mapping (to be filled as each adapter is built)

| Normalized | Internal | ZeroBounce | NeverBounce | Hunter |
|---|---|---|---|---|
| `valid` | never (internal can't confirm a mailbox) | `valid` | `valid` | `valid` |
| `invalid` | bad syntax, no domain, no MX | `invalid` | `invalid` | `invalid` |
| `risky` | disposable domain | `spamtrap`, `abuse`, `do_not_mail` | `disposable` | `disposable`, `webmail`* |
| `catch_all` | n/a | `catch-all` | `catchall` | `accept_all` |
| `unknown` | syntax + MX ok, no provider | `unknown` | `unknown` | `unknown` |

*Confirm against each provider's current docs when the adapter is written; keep the raw code.

### Internal provider stages

1. Syntax (RFC 5322 subset, length limits)
2. Domain resolves (DNS A/AAAA, 3 s timeout)
3. MX records exist
4. Disposable-domain list (vendored, updated monthly)
5. Role-based local part (`info@`, `sales@` ...) flagged in `sub_status`

Internal result is `invalid` or `unknown` (or `risky` for disposable). Never `valid`: SMTP
probing is not used and is not proof of deliverability (PRD section 5.3).

### Rate limits

Redis token bucket per `(provider, organization_id)`, configured per adapter. Monthly quota
per org from verification settings; usage recorded in `usage_records` for billing reports.

## Enrichment (Phase 3)

Decision 9: the existing AI research agent is the first provider.

```python
class SourceType(StrEnum):
    MANUAL_VERIFIED = "manual_verified"
    PROVIDER = "provider"
    AI_INFERRED = "ai_inferred"

@dataclass(frozen=True)
class EnrichedField:
    field: str                         # e.g. "industry", "employee_range", "seniority"
    value: Any
    source_type: SourceType
    provider: str
    source_url: str | None
    confidence: float | None           # 0..1
    retrieved_at: datetime

@dataclass(frozen=True)
class EnrichmentOutcome:
    fields: list[EnrichedField]
    failed_fields: dict[str, str]      # field -> reason
    summary: str | None                # AI summary, always AI_INFERRED
    sources: list[ResearchSource]

class EnrichmentProvider(Protocol):
    name: str
    subject_types: set[Literal["contact", "company"]]
    supported_fields: set[str]
    async def enrich(self, subject: ContactSnapshot | CompanySnapshot,
                     fields: set[str]) -> EnrichmentOutcome: ...
```

`AIResearchProvider` wraps `agents/research_agent.py`; every field it returns is
`AI_INFERRED`. Precedence: `manual_verified > provider > ai_inferred`. Lower never overwrites
higher; conflicts go to review.

## Candidate providers (for later)

| Provider | Use | Notes to confirm before signing |
|---|---|---|
| ZeroBounce | Verification | Per-credit pricing, bulk API, sub-statuses, data retention terms |
| NeverBounce | Verification | Per-credit pricing, bulk jobs, rate limits |
| Hunter | Verification + finding + light enrichment | Plan limits, data source terms |
| Apollo | Enrichment | Licence terms on storing data, rate limits |
| Clearbit (HubSpot Breeze) | Company enrichment | Current availability and pricing |
