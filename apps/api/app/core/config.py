from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed settings fail fast so insecure deployments do not silently start."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "staging", "production"] = "development"

    app_name: str = "SalesPilot API"
    api_v1_prefix: str = "/api/v1"

    database_url: str
    redis_url: str

    # ─── JWT ──────────────────────────────────────────────────────────────────
    jwt_secret_key: str = Field(min_length=32)
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 15
    jwt_refresh_token_expire_days: int = 30
    jwt_refresh_token_remember_me_expire_days: int = 90
    jwt_issuer: str = "salespilot-api"

    # ─── Cookies ──────────────────────────────────────────────────────────────
    # The frontend's Next.js middleware gates protected routes by reading a
    # plain-name "access_token" cookie, so the cookie name is a public contract.
    access_token_cookie_name: str = "access_token"
    refresh_token_cookie_name: str = "refresh_token"
    csrf_cookie_name: str = "csrf_token"
    # Plain strings, not AnyHttpUrl: CORSMiddleware matches a request's
    # `Origin` header (which never has a trailing slash or path) against
    # this list with an exact string comparison. AnyHttpUrl normalizes
    # "http://localhost:3000" to "http://localhost:3000/" when stringified,
    # which then silently fails to match every real browser Origin header.
    cors_origins: list[str] | str = []
    secure_cookies: bool = False

    # ─── Password policy ──────────────────────────────────────────────────────
    password_min_length: int = 8
    password_max_length: int = 128

    # ─── Rate limiting / brute force protection (Redis-backed) ────────────────
    login_rate_limit_attempts: int = 10
    login_rate_limit_window_seconds: int = 900  # 15 minutes, per IP
    account_lockout_threshold: int = 5
    account_lockout_window_seconds: int = 900  # 15 minutes to accumulate failures
    account_lockout_duration_seconds: int = 900  # 15 minutes locked out

    # ─── Tokens (reset / verification) ─────────────────────────────────────────
    password_reset_token_expire_minutes: int = 30
    email_verification_token_expire_hours: int = 24
    invitation_token_expire_days: int = 7

    # ─── Sessions ───────────────────────────────────────────────────────────────
    session_expire_days: int = 1
    session_remember_me_expire_days: int = 30
    max_active_sessions_per_user: int = 10

    # ─── Frontend / email ──────────────────────────────────────────────────────
    # Used to build links in transactional emails (verify-email, reset-password).
    frontend_url: str = "http://localhost:3000"

    # SMTP is optional: when smtp_host is unset, EmailService logs and no-ops
    # instead of sending, so registration/reset flows keep working in local
    # dev without real mail credentials configured.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_username: str | None = None
    smtp_password: str | None = None
    smtp_use_tls: bool = True
    smtp_from_email: str = "no-reply@salespilot.app"
    smtp_from_name: str = "SalesPilot"

    # ─── AI providers (platform-level fallback keys) ───────────────────────────
    # Per-organization keys live encrypted on Integration rows and take
    # precedence; these env keys are the fallback so a fresh deploy can run AI
    # jobs before any org has connected its own key. Ollama has no API key —
    # it's a local/self-hosted server addressed by base URL.
    openai_api_key: str | None = None
    anthropic_api_key: str | None = None
    groq_api_key: str | None = None
    gemini_api_key: str | None = None
    ollama_base_url: str | None = None

    ai_default_provider: str = "groq"
    ai_default_model: str = "llama-3.1-8b-instant"
    ai_default_temperature: float = 0.2
    ai_default_max_tokens: int = 2048
    ai_max_retries: int = 3
    ai_job_timeout_seconds: int = 120
    # Development/testing escape hatch: execute AI jobs inline in the request
    # process instead of dispatching to Celery, so `docker compose up` without
    # a worker container still produces results. Never enable in production —
    # it blocks API workers on LLM latency.
    ai_execute_jobs_eagerly: bool = False

    # Fernet key for encrypting third-party credentials (AI provider API keys)
    # at rest on Integration rows. Generate with:
    #   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    # Falls back to a key derived from jwt_secret_key when unset (fine for
    # development; set explicitly in production so JWT secret rotation doesn't
    # orphan stored credentials).
    credentials_encryption_key: str | None = None

    # ─── Outreach sending (Communication -> Email Sending) ─────────────────────
    # Deliberately separate from smtp_* above (transactional auth email) —
    # mixing transactional and cold-outreach traffic on one sending domain
    # damages deliverability for both. Org-level Integration rows (integration_type
    # "smtp") take precedence when connected; these are the platform fallback.
    outreach_smtp_host: str | None = None
    outreach_smtp_port: int = 587
    outreach_smtp_username: str | None = None
    outreach_smtp_password: str | None = None
    outreach_smtp_use_tls: bool = True
    outreach_daily_send_limit_default: int = 100
    outreach_send_max_retries: int = 3
    # Default sending window for ad hoc (non-campaign) sends, in the
    # organization's own timezone — protects deliverability reputation even
    # for one-off sends the same way a campaign's send_days/hours would.
    outreach_default_send_start_hour: int = 9
    outreach_default_send_end_hour: int = 17

    # ─── Safe sending (M4: mailbox pool, ramp-up, pacing, launch checklist) ────
    # Gap between two campaign sends from the same mailbox: a random number of
    # seconds in [min, max], so a mailbox never sends in a machine-like burst.
    campaign_pacing_min_seconds: int = 120
    campaign_pacing_max_seconds: int = 480
    # New mailboxes ramp up: a week-by-week daily cap until the mailbox's own
    # `daily_send_limit` takes over. Index = full weeks since the ramp started.
    mailbox_ramp_up_schedule: list[int] = [10, 20, 35, 50]
    # Activate/resume is refused until the launch checklist passes.
    campaign_launch_checklist_enabled: bool = True

    # ─── Sending health (M5 monitoring) ───────────────────────────────────────
    # A mailbox is paused (no cold sends until a person resumes it) after this
    # many hard bounces in 24 h, or this share of the day's sends if higher.
    mailbox_pause_bounces_24h: int = 3
    mailbox_pause_bounce_rate_24h: float = 0.03
    # A campaign is paused once its hard-bounce rate passes this share
    # (and at least `mailbox_pause_bounces_24h` bounces have happened).
    campaign_pause_bounce_rate: float = 0.03
    # Alert when IMAP polling has been failing for longer than this.
    inbound_failing_alert_minutes: int = 15
    # Selectors tried when looking for a domain's DKIM key, unless the
    # domain has its own. Google Workspace uses "google"; Hostinger,
    # Microsoft 365 and most others use one of the rest.
    dkim_selectors_default: list[str] = [
        "google", "default", "selector1", "selector2", "hostingermail1", "hostingermail2", "k1", "s1", "mail",
    ]
    dns_check_timeout_seconds: float = 5.0
    # A pool mailbox must have been warming for this long before launch,
    # unless the user confirms it was warmed elsewhere.
    mailbox_min_warmup_days: int = 14

    # ─── Company Research (AI -> Research & Prospect Analysis) ─────────────────
    # How long a CompanyResearch row is considered fresh before a trigger without
    # force=True is a no-op that just returns the existing AIJob.
    research_staleness_days: int = 30
    research_website_fetch_timeout_seconds: int = 8
    research_website_max_bytes: int = 500_000

    # ─── Email verification (CRM Phase 2, services/verification/) ──────────────
    # Platform-level fallback credentials. An organization's own keys, saved in
    # Settings > Email verification, take precedence. A provider with neither
    # is shown as "not configured" and can't be picked.
    reacher_base_url: str | None = None  # e.g. http://reacher.internal:8080 (self-hosted, port 25 open)
    reacher_secret: str | None = None  # sent as x-reacher-secret if the server sets RCH__HEADER_SECRET
    zerobounce_api_key: str | None = None
    neverbounce_api_key: str | None = None
    hunter_api_key: str | None = None
    # Run verifications inside the API process instead of the `verification`
    # Celery queue. Tests and local runs without a worker only.
    verification_execute_eagerly: bool = False
    verification_bulk_max_emails: int = 10_000

    # ─── Enrichment + ICP scoring (CRM Phase 3) ───────────────────────────────
    # Jev (TypeSafe System One) platform fallback; a key saved in Settings → ICP
    # scoring (encrypted per organization) takes precedence.
    jev_api_key: str | None = None
    jev_base_url: str = "https://api.typesafe.ai"
    # Tests / no-worker local runs: run enrichment/scoring jobs inside the API process.
    enrichment_execute_eagerly: bool = False
    enrichment_bulk_max_records: int = 5_000
    icp_rescore_debounce_seconds: int = 30

    # ─── CRM experience + segmentation (CRM Phases 4-5) ───────────────────────
    # Tests / no-worker local runs: run CRM jobs (duplicate scan, add segment
    # to list) inside the API process instead of the `crm` Celery queue.
    crm_jobs_execute_eagerly: bool = False
    # Most contacts one "add segment to list" job may add (row cap, SEG-07).
    segment_max_rows: int = 100_000
    # Segment preview: count is exact; first page is at most this many rows.
    segment_preview_max_page_size: int = 100

    # ─── File uploads (organization/company logos, lead/company attachments) ──
    # "local" writes to `upload_dir` (must be a Docker volume, not
    # container-ephemeral storage, to survive rebuilds) and serves it back via
    # the /media StaticFiles mount in main.py. "s3" writes to `s3_bucket_name`
    # instead — see storage_service.py for the two backends. Credentials for
    # "s3" come from the default boto3 chain (EC2 instance role in
    # production), never from settings here.
    storage_backend: Literal["local", "s3"] = "local"
    upload_dir: str = "uploads"
    max_logo_size_mb: int = 5
    max_attachment_size_mb: int = 25
    s3_bucket_name: str | None = None
    s3_region: str | None = None
    # Logos live under this key prefix and are bucket-policy public-read (see
    # docs/aws-deployment.md) so `logo_url` can be persisted as a permanent
    # URL, the same way the local backend persists a permanent "/media/..."
    # URL. Attachments live outside this prefix and stay private — their URL
    # is a short-lived presigned GET computed fresh on every read, never
    # persisted (see build_media_url in storage_service.py).
    s3_public_prefix: str = "logos"
    s3_presigned_url_expire_seconds: int = 3600
    # Used to build the absolute `logo_url` returned to clients — the browser
    # requests media directly from the API origin, same as NEXT_PUBLIC_API_URL
    # on the frontend points there for JSON endpoints.
    api_base_url: str = "http://localhost:8000"

    # ─── Email Tracking (Communication -> Open/Click Tracking & Delivery Events) ─
    # Shared secret for verifying the "generic" HMAC-SHA256 webhook signature
    # scheme (X-Webhook-Signature header over the raw body). Falls back to a
    # key derived from jwt_secret_key when unset, same dev-convenience pattern
    # as CREDENTIALS_ENCRYPTION_KEY in app/security/crypto.py — a real
    # deployment wiring an actual ESP's webhook should set this explicitly.
    email_webhook_signing_secret: str | None = None
    # A pixel fetch this soon after send is treated as a possible bot/prefetch
    # (Apple Mail Privacy Protection, corporate scanners) rather than a human
    # open — see email_tracking_service.py.
    email_open_bot_window_seconds: int = 5
    # Repeated pixel fires for the same email within this window are treated
    # as one open (mail clients re-fetch on scroll/re-render).
    email_open_dedupe_window_seconds: int = 300

    # ─── Inbox (Communication -> Inbound Reply Ingestion & Classification) ──────
    # Password half of the HTTP Basic Auth credential Postmark's real Inbound
    # Webhook is configured with (set on the webhook URL in Postmark's
    # dashboard) — unset means the "postmark" inbound provider is rejected
    # outright rather than silently accepting unauthenticated requests.
    inbound_email_basic_auth_password: str | None = None

    # ─── Meeting Scheduling & Calendar Booking (Communication -> Meetings) ──────
    # Google Calendar OAuth (authorization-code flow). A user connects their own
    # calendar (Integration.user_id set — a personal integration, not org-level).
    # Unset client_id/secret means "Connect Google Calendar" surfaces a clear
    # "not configured" error rather than a broken redirect.
    google_calendar_client_id: str | None = None
    google_calendar_client_secret: str | None = None
    google_calendar_redirect_uri: str = "http://localhost:8000/api/v1/integrations/google-calendar/callback"
    # How many upcoming business days propose_times() scans for open slots, and
    # the business-hours window applied per day (owner's local time is not
    # modeled yet — a fixed default window is sufficient scope for V1, no new
    # availability-rules table).
    meeting_proposal_window_days: int = 10
    meeting_business_hours_start: int = 9
    meeting_business_hours_end: int = 17

    # ─── Billing (Stripe) ───────────────────────────────────────────────────────
    payment_provider: str = "stripe"
    stripe_secret_key: str | None = None
    stripe_publishable_key: str | None = None
    # Unset means the billing webhook route rejects everything outright
    # rather than silently accepting unauthenticated requests — same posture
    # as inbound_email_basic_auth_password above.
    stripe_webhook_secret: str | None = None
    billing_portal_return_url: str = "http://localhost:3000/settings/billing"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_origins(cls, value):
        if isinstance(value, str):
            value = [origin.strip() for origin in value.split(",")]
        return [origin.rstrip("/") for origin in value]

    @model_validator(mode="after")
    def _require_s3_config_when_enabled(self) -> "Settings":
        if self.storage_backend == "s3" and (not self.s3_bucket_name or not self.s3_region):
            raise ValueError(
                "STORAGE_BACKEND=s3 requires both S3_BUCKET_NAME and S3_REGION to be set."
            )
        return self



@lru_cache
def get_settings() -> Settings:
    return Settings()
