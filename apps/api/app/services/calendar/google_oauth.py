"""
Google Calendar OAuth2 authorization-code flow. The ONLY module that
constructs a `google_auth_oauthlib` Flow or touches an id_token — the
connect/callback routes and `calendar_integration_service.py` call into this
rather than the OAuth library directly, mirroring `llm_client.py`'s
single-dispatch-point shape for provider SDKs.
"""

import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import structlog

from app.core.config import get_settings
from app.exceptions.errors import CalendarProviderError

# `oauthlib` treats ANY difference between the scopes requested and the
# scopes Google returns in the token response as a fatal error
# (`Warning: Scope has changed from ... to ...`). Google routinely returns a
# superset: it expands `openid`, and it echoes back every scope the account
# has already granted this OAuth client from earlier consents. The result was
# that connecting worked on a pristine Google account and failed permanently
# on any account that had ever authorized this client before — surfacing to
# the user only as the generic "connection_failed" the callback redirects to.
#
# Relaxing the check is the documented remedy and is safe here because we do
# not trust the returned scope list for authorization decisions: the token is
# only ever used against Calendar endpoints, and Google enforces the real
# grant server-side regardless of what this library thinks was requested.
# Set at import time, before any `Flow` is constructed, since oauthlib reads
# it from the environment at validation time.
os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")

logger = structlog.get_logger(__name__)

# calendar.events + calendar.freebusy per the module spec; userinfo.email
# (+ openid, which Google implicitly requires alongside it) is additive —
# lets the connected-account email be shown on the settings page without a
# second API round-trip (decoded straight from the returned id_token).
GOOGLE_CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.freebusy",
    "https://www.googleapis.com/auth/userinfo.email",
    "openid",
]


@dataclass
class GoogleTokenSet:
    access_token: str
    refresh_token: str | None
    expires_at: datetime
    scopes: list[str]
    account_email: str | None


def _require_configured() -> None:
    settings = get_settings()
    missing = []
    if not settings.google_calendar_client_id:
        missing.append("GOOGLE_CALENDAR_CLIENT_ID")
    if not settings.google_calendar_client_secret:
        missing.append("GOOGLE_CALENDAR_CLIENT_SECRET")
    if not settings.google_calendar_redirect_uri:
        missing.append("GOOGLE_CALENDAR_REDIRECT_URI")
    if missing:
        raise CalendarProviderError(
            "Google Calendar is not configured on this server. Set " + "/".join(missing) + "."
        )


def _client_config() -> dict:
    settings = get_settings()
    return {
        "web": {
            "client_id": settings.google_calendar_client_id,
            "client_secret": settings.google_calendar_client_secret,
            "auth_uri": "https://accounts.google.com/o/oauth2/auth",
            "token_uri": "https://oauth2.googleapis.com/token",
            "redirect_uris": [settings.google_calendar_redirect_uri],
        }
    }


def build_authorization_url(state: str) -> str:
    """`state` carries the connecting user's id (HMAC-signed by the caller)
    so the callback can attribute the exchanged tokens without trusting a
    caller-supplied user id in the query string."""
    _require_configured()
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(_client_config(), scopes=GOOGLE_CALENDAR_SCOPES, state=state)
    flow.redirect_uri = get_settings().google_calendar_redirect_uri
    authorization_url, _ = flow.authorization_url(
        access_type="offline",
        # `include_granted_scopes="true"` is deliberately NOT set. Incremental
        # authorization makes Google mint a token carrying every scope the
        # account previously granted this client, which is exactly the
        # superset that trips oauthlib's scope-equality check (see the
        # OAUTHLIB_RELAX_TOKEN_SCOPE note at the top of this module). This
        # integration only ever needs its own four scopes, so asking for
        # precisely those keeps the request and the grant in step.
        prompt="consent",  # forces a refresh_token on every (re)connect, not just the first
    )
    return authorization_url


def exchange_code_for_tokens(code: str) -> GoogleTokenSet:
    _require_configured()
    from google.auth.transport.requests import Request as GoogleAuthRequest
    from google.oauth2 import id_token as google_id_token
    from google_auth_oauthlib.flow import Flow

    flow = Flow.from_client_config(_client_config(), scopes=GOOGLE_CALENDAR_SCOPES)
    flow.redirect_uri = get_settings().google_calendar_redirect_uri
    try:
        flow.fetch_token(code=code)
    except Exception as exc:  # noqa: BLE001 — uniform provider-error boundary
        # Logged in full before being narrowed to a user-facing message:
        # the raw text here is the only place the actual cause (redirect_uri
        # mismatch, invalid_client, expired code, scope disagreement) is
        # visible, and losing it is what made this failure so hard to
        # diagnose from the "connection_failed" redirect alone.
        logger.warning("google_calendar_token_exchange_failed", error=str(exc), error_type=type(exc).__name__)
        raise CalendarProviderError(f"Google Calendar authorization failed: {exc}") from exc

    creds = flow.credentials
    if not creds.token:
        raise CalendarProviderError("Google Calendar did not return an access token.")
    if not creds.refresh_token:
        # Google only issues a refresh_token when the user hasn't already
        # granted this app consent — `prompt="consent"` above prevents this
        # in the normal flow, but a stale approval can still slip through.
        raise CalendarProviderError(
            "Google did not grant offline access. Revoke SalesPilot's access at "
            "https://myaccount.google.com/permissions and reconnect."
        )

    account_email = None
    if creds.id_token:
        try:
            claims = google_id_token.verify_oauth2_token(
                creds.id_token, GoogleAuthRequest(), audience=get_settings().google_calendar_client_id
            )
            account_email = claims.get("email")
        except Exception:  # noqa: BLE001 — email is a display nicety, never fatal to connecting
            account_email = None

    expires_at = (
        creds.expiry.replace(tzinfo=timezone.utc) if creds.expiry else datetime.now(timezone.utc) + timedelta(hours=1)
    )
    return GoogleTokenSet(
        access_token=creds.token,
        refresh_token=creds.refresh_token,
        expires_at=expires_at,
        scopes=list(creds.scopes or GOOGLE_CALENDAR_SCOPES),
        account_email=account_email,
    )
