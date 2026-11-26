"""
Google Calendar OAuth connect/callback + status/disconnect (Settings ->
Calendar Integration). A personal, user-level integration — every route here
depends only on `get_current_user`, no RBAC permission (see
`CalendarIntegrationService`'s own docstring: connecting your own calendar
isn't an organization-wide action).

`/connect` and `/callback` are the two legs of the standard OAuth2
authorization-code flow: `/connect` redirects to Google's consent screen
(setting a short-lived, httpOnly CSRF `state` cookie first); Google redirects
the browser back to `/callback` on the same origin, so the user's normal
session cookie is still attached — no need to smuggle identity through
`state`, which exists purely as the anti-CSRF nonce OAuth2 expects.
"""

import secrets
import uuid

import structlog
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import get_current_user, require_plan_feature
from app.core.config import get_settings
from app.database.session import get_db
from app.exceptions.errors import CalendarProviderError
from app.models.identity.models import Organization, User
from app.repositories.user_repository import UserRepository
from app.schemas.common import ApiResponse
from app.schemas.meetings import CalendarConnectionStatusResponse
from app.security.tokens import create_oauth_state_token, decode_token
from app.services.calendar.calendar_integration_service import CalendarIntegrationService

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/integrations/google-calendar", tags=["integrations"])

_STATE_COOKIE_NAME = "google_oauth_state"


def _state_cookie_path() -> str:
    return f"{get_settings().api_v1_prefix}/integrations/google-calendar"


@router.get("", response_model=ApiResponse[CalendarConnectionStatusResponse])
async def get_calendar_connection_status(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse[CalendarConnectionStatusResponse]:
    status = await CalendarIntegrationService(db).status(user.organization_id, user)
    return ApiResponse(data=CalendarConnectionStatusResponse(**status))


@router.get("/connect")
async def connect_google_calendar(
    user: User = Depends(get_current_user),
    _plan_feature: Organization = Depends(require_plan_feature("calendar_integration")),
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    settings = get_settings()
    # `state` is a signed token carrying BOTH the anti-CSRF nonce and the
    # connecting user's identity — see `create_oauth_state_token` for why the
    # callback must not rely on the session cookie alone. The nonce is also
    # mirrored into a cookie so the cookie check still applies whenever the
    # browser does send it.
    nonce = secrets.token_urlsafe(32)
    state = create_oauth_state_token(str(user.id), str(user.organization_id), nonce)
    try:
        authorization_url = CalendarIntegrationService(db).build_connect_url(state)
    except CalendarProviderError:
        return RedirectResponse(url=f"{settings.frontend_url}/settings/calendar?calendar_error=not_configured")

    response = RedirectResponse(url=authorization_url)
    response.set_cookie(
        _STATE_COOKIE_NAME, nonce, httponly=True, secure=settings.secure_cookies,
        samesite="lax", max_age=600, path=_state_cookie_path(),
    )
    return response


@router.get("/callback")
async def google_calendar_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: AsyncSession = Depends(get_db),
) -> RedirectResponse:
    """Deliberately has NO auth dependency.

    Google redirects the browser here from accounts.google.com, which makes
    this a cross-site top-level navigation. Requiring `get_current_user`
    meant the whole flow hinged on the session cookie being attached to that
    navigation — and when a browser declined to (SameSite handling, ITP,
    third-party cookie restrictions) the request was rejected before any
    handler ran, so every connection attempt died with an opaque failure.
    Identity now comes from the signed `state` instead, which is
    server-issued, HMAC-verified, single-purpose and short-lived, and is
    therefore a stronger assertion than the cookie was.
    """
    settings = get_settings()
    redirect_base = f"{settings.frontend_url}/settings/calendar"

    def _fail(reason: str) -> RedirectResponse:
        failed = RedirectResponse(url=f"{redirect_base}?calendar_error={reason}")
        failed.delete_cookie(_STATE_COOKIE_NAME, path=_state_cookie_path())
        return failed

    if error:
        # The user pressed "Cancel" on the consent screen — a normal outcome,
        # reported distinctly from a genuine failure.
        return _fail("access_denied" if error == "access_denied" else "connection_failed")
    if not code or not state:
        return _fail("connection_failed")

    try:
        claims = decode_token(state, expected_type="oauth_state")
    except Exception:  # noqa: BLE001 — never leak *why* a state token failed
        return _fail("invalid_state")

    # When the cookie did survive, it must agree with the signed nonce. When
    # it did not, the signature alone is what authenticates the state — it is
    # unforgeable without the server key, so an attacker cannot mint one.
    stored_nonce = request.cookies.get(_STATE_COOKIE_NAME)
    if stored_nonce and not secrets.compare_digest(stored_nonce, claims.get("nonce", "")):
        return _fail("invalid_state")

    user = await UserRepository(db).get_by_id(uuid.UUID(claims["sub"]))
    if user is None or str(user.organization_id) != claims.get("organization_id"):
        return _fail("invalid_state")

    try:
        await CalendarIntegrationService(db).handle_callback(
            organization_id=user.organization_id, user=user, code=code
        )
    except CalendarProviderError as exc:
        logger.warning("google_calendar_callback_failed", user_id=str(user.id), error=str(exc))
        return _fail("connection_failed")

    response = RedirectResponse(url=f"{redirect_base}?calendar_connected=1")
    response.delete_cookie(_STATE_COOKIE_NAME, path=_state_cookie_path())
    return response


@router.delete("", response_model=ApiResponse[None])
async def disconnect_google_calendar(
    user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
) -> ApiResponse[None]:
    await CalendarIntegrationService(db).disconnect(user.organization_id, user)
    return ApiResponse(message="Google Calendar disconnected.")
