"""Authentication API routes."""

import base64
import hashlib
import json
import logging
import re
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import cast
from urllib.parse import urljoin, urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse

from config import Config
from database import UserDB
from models import (
    AuthConfigResponse,
    AuthTokens,
    BasicLoginRequest,
    LoginResponse,
    LogoutRequest,
    RefreshRequest,
    UserInfo,
)
from security.auth import (
    EMAIL_NOT_VERIFIED_MESSAGE,
    OAUTH_BINDING_COOKIE,
    AuthenticatedUser,
    AuthError,
)
from security.rate_limit import LoginRateLimiter, sign_in_address
from security.tokens import TokenError
from services import AuthService

logger = logging.getLogger(__name__)


def create_router(app_state) -> APIRouter:
    router = APIRouter(prefix="/api/auth", tags=["auth"])

    def login_limiter() -> LoginRateLimiter:
        if app_state.login_limiter is None:
            app_state.login_limiter = LoginRateLimiter()
        return cast(LoginRateLimiter, app_state.login_limiter)

    def get_db():
        if not app_state.db_manager:
            raise HTTPException(status_code=500, detail="Database not initialized")
        with app_state.db_manager.get_session() as session:
            yield session

    def get_config() -> Config:
        if not app_state.config:
            app_state.config = Config.from_env()
        return app_state.config

    def require_auth_service(db_session=Depends(get_db)) -> AuthService:
        config = get_config()
        if not config.auth_enabled:
            raise HTTPException(status_code=404, detail="Authentication disabled")
        if not app_state.auth_manager:
            raise HTTPException(status_code=500, detail="Authentication not initialized")
        return AuthService(db_session, app_state.auth_manager)

    def require_authenticated_user(request: Request):
        deps = app_state.auth_dependencies
        config = get_config()
        if not deps:
            if config.auth_enabled:
                raise HTTPException(
                    status_code=500, detail="Authentication dependencies not initialized"
                )
            raise HTTPException(status_code=404, detail="Authentication disabled")
        return deps.require_user(request)

    @router.get("/config", response_model=AuthConfigResponse)
    async def fetch_auth_config(config: Config = Depends(get_config)):
        manager = app_state.auth_manager
        providers = manager.list_enabled_oauth_providers() if manager else []
        basic_enabled = bool(
            config.auth_enabled
            and config.auth_basic_enabled
            and config.basic_auth_username
            and (config.basic_auth_password or config.basic_auth_password_hash)
        )
        return AuthConfigResponse(
            auth_enabled=config.auth_enabled,
            basic_enabled=basic_enabled,
            oauth_providers=providers,
            allowed_email_patterns=config.allowed_email_patterns or [],
        )

    @router.post("/basic/login", response_model=LoginResponse)
    def basic_login(
        payload: BasicLoginRequest,
        request: Request,
        auth_service: AuthService = Depends(require_auth_service),
        config: Config = Depends(get_config),
    ):
        if not config.auth_basic_enabled:
            raise HTTPException(status_code=404, detail="Basic authentication disabled")

        address, shared = sign_in_address(request)
        username = payload.username.strip()
        wait = login_limiter().retry_after(address, username, shared_address=shared)
        if wait is not None:
            logger.warning("Basic login rate limited for client %s", log_safe(address))
            raise HTTPException(
                status_code=429,
                detail="Too many failed sign-in attempts. Try again later.",
                headers={"Retry-After": str(wait)},
            )

        try:
            result = auth_service.basic_login(
                username,
                payload.password,
                session_id=payload.session_id,
            )
        except AuthError as exc:
            login_limiter().record_failure(address, username, shared_address=shared)
            # Never log the user name: people type their password into it by mistake.
            logger.warning("Basic login failed from client %s", log_safe(address))
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        login_limiter().record_success(address, username)
        return _login_result_to_response(result)

    @router.post("/refresh", response_model=LoginResponse)
    def refresh_tokens(
        payload: RefreshRequest,
        auth_service: AuthService = Depends(require_auth_service),
    ):
        try:
            result = auth_service.refresh_tokens(payload.refresh_token)
        except (AuthError, TokenError) as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc

        return _login_result_to_response(result)

    @router.post("/logout", status_code=204)
    def logout(
        payload: LogoutRequest | None = None,
        auth_service: AuthService = Depends(require_auth_service),
        current_user: AuthenticatedUser = Depends(require_authenticated_user),
    ):
        """End the caller's own session, the one its access token belongs to.

        `session_id` in the body is accepted for old clients and ignored: taking it from the
        body let anyone end anyone's session.
        """
        auth_service.logout_session(current_user.session_id)
        if app_state.connection_manager is not None:
            # Live streams signed in with this session end with it; 4401 makes a client
            # try to refresh, which now fails.
            app_state.connection_manager.close_session(
                current_user.session_id, code=4401, reason="Signed out"
            )
        return Response(status_code=204)

    @router.get("/me", response_model=UserInfo)
    def get_current_user(
        db_session=Depends(get_db),
        current_user: AuthenticatedUser = Depends(require_authenticated_user),
    ):
        if not current_user or not isinstance(current_user, AuthenticatedUser):
            raise HTTPException(status_code=401, detail="Authentication required")

        user = db_session.query(UserDB).filter(UserDB.id == current_user.id).first()

        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        return UserInfo(
            id=user.id,
            email=user.email,
            provider=user.provider,
            name=user.name,
            avatar_url=user.avatar_url,
        )

    @router.get("/oauth/{provider}/authorize")
    async def oauth_authorize(  # type: ignore[override]
        provider: str,
        request: Request,
        response: Response,
        redirect_to: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        auth_service: AuthService = Depends(require_auth_service),
    ):
        config = get_config()
        try:
            authorization_url, state, binding = await auth_service.build_oauth_authorization_url(
                provider,
                redirect_to=redirect_to,
                session_id=session_id,
            )
        except AuthError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        # The state only completes a login in the browser that holds this cookie, so an
        # attacker cannot finish their own login in a victim's browser (login CSRF).
        # SameSite=Lax still sends it on the provider's top-level redirect back to us.
        response.set_cookie(
            OAUTH_BINDING_COOKIE,
            binding,
            max_age=max(60, (config.oauth_state_ttl_minutes or 5) * 60),
            path="/",
            httponly=True,
            samesite="lax",
            secure=_is_https(request, config),
        )
        return {"authorization_url": authorization_url, "state": state}

    @router.get("/oauth/{provider}/callback")
    async def oauth_callback(  # type: ignore[override]
        provider: str,
        request: Request,
        code: str | None = Query(default=None),
        state: str | None = Query(default=None),
        error: str | None = Query(default=None),
        auth_service: AuthService = Depends(require_auth_service),
    ):
        config = get_config()
        allowed_origins = _resolve_post_message_origins(config, None, request)
        response: Response

        if error:
            known = error in _PROVIDER_ERROR_MESSAGES
            logger.warning(
                "OAuth provider %s returned an error: %s",
                log_safe(provider),
                error if known else "unrecognised error code",
            )
            response = _oauth_error_response(provider_error_message(error), allowed_origins, state)
            response.delete_cookie(OAUTH_BINDING_COOKIE, path="/")
            return response
        if not code or not state:
            return _oauth_error_response(
                "Missing OAuth response parameters", allowed_origins, state
            )

        try:
            result, redirect_to = await auth_service.complete_oauth_login(
                provider,
                code=code,
                state=state,
                browser_binding=request.cookies.get(OAUTH_BINDING_COOKIE),
            )
        except AuthError as exc:
            logger.warning("OAuth login failed for provider %s: %s", log_safe(provider), exc)
            response = _oauth_error_response(public_login_error(exc), allowed_origins, state)
            response.delete_cookie(OAUTH_BINDING_COOKIE, path="/")
            return response

        login_response = _login_result_to_dict(result)
        redirect_target = _resolve_redirect_target(redirect_to, config, request)
        allowed_origins = _resolve_post_message_origins(config, redirect_target, request)

        accept_header = request.headers.get("accept", "")
        if "application/json" in accept_header.lower():
            payload = dict(login_response)
            if redirect_target:
                payload["redirect_to"] = redirect_target
            response = JSONResponse(payload, headers={"Cache-Control": "no-store"})
        else:
            html_content = _build_oauth_callback_html(
                login_response, redirect_target, allowed_origins, state
            )
            response = _callback_response(html_content)
        response.delete_cookie(OAUTH_BINDING_COOKIE, path="/")
        return response

    return router


def _login_result_to_response(result) -> LoginResponse:
    payload = _login_result_to_dict(result)
    return LoginResponse(
        user=UserInfo(**payload["user"]),
        tokens=AuthTokens(**payload["tokens"]),
        provider=payload["provider"],
    )


def _login_result_to_dict(result) -> dict:
    now = datetime.now(UTC)
    access_expires_in = max(0, int((result.access_token_expires_at - now).total_seconds()))
    refresh_expires_in = max(0, int((result.refresh_token_expires_at - now).total_seconds()))

    return {
        "user": {
            "id": result.user.id,
            "email": result.user.email,
            "provider": result.session.auth_provider or result.user.provider,
            "name": result.user.name,
            "avatar_url": result.user.avatar_url,
        },
        "tokens": {
            "access_token": result.access_token,
            "refresh_token": result.refresh_token,
            "token_type": "bearer",
            "expires_in": access_expires_in,
            "refresh_expires_in": refresh_expires_in,
            "session_id": result.session.session_id,
        },
        "provider": result.session.auth_provider or result.user.provider,
    }


# Error codes an OAuth provider may put in the callback's `error` parameter (RFC 6749
# section 4.1.2.1, plus GitHub's own). The parameter is attacker-controlled, so the page
# only ever shows one of these fixed messages, never the parameter itself.
_PROVIDER_ERROR_MESSAGES = {
    "access_denied": "Sign-in was cancelled or denied at the provider.",
    "invalid_request": "The provider rejected the sign-in request.",
    "unauthorized_client": "This application is not allowed to sign in with the provider.",
    "unsupported_response_type": "The provider rejected the sign-in request.",
    "invalid_scope": "The provider rejected the requested permissions.",
    "server_error": "The provider had an error. Try again.",
    "temporarily_unavailable": "The provider is temporarily unavailable. Try again.",
    "redirect_uri_mismatch": "The provider's callback URL does not match this server.",
    "application_suspended": "The OAuth application has been suspended at the provider.",
}
_GENERIC_PROVIDER_ERROR = "Sign-in failed at the provider."
_GENERIC_LOGIN_ERROR = "Sign-in failed. Try again."

# AuthError messages raised by the OAuth login flow that are safe and useful to show.
# Anything else (it may contain provider responses or the request path) becomes generic.
_PUBLIC_LOGIN_ERRORS = {
    "Email not available from provider",
    "Email not allowed",
    EMAIL_NOT_VERIFIED_MESSAGE,
    "Invalid OAuth state token",
    "OAuth state does not belong to this browser",
    "Missing OAuth response parameters",
}

_LOG_SAFE_PATTERN = re.compile(r"[^A-Za-z0-9_.:@/+-]")


def log_safe(value: object, limit: int = 64) -> str:
    """Return a value fit for one log line: printable, no separators, bounded length."""
    text = _LOG_SAFE_PATTERN.sub("?", str(value))
    return text if len(text) <= limit else f"{text[:limit]}..."


def provider_error_message(error: str) -> str:
    return _PROVIDER_ERROR_MESSAGES.get(error, _GENERIC_PROVIDER_ERROR)


def public_login_error(exc: Exception) -> str:
    message = str(exc)
    return message if message in _PUBLIC_LOGIN_ERRORS else _GENERIC_LOGIN_ERROR


def _oauth_error_response(
    message: str, allowed_origins: list[str], state: str | None = None
) -> HTMLResponse:
    """Callback page reporting an error. `message` must be one of the fixed messages above."""
    html_content = _build_oauth_callback_html(
        {"error": message}, redirect="", allowed_origins=allowed_origins, state=state
    )
    return _callback_response(html_content, status_code=400)


def _callback_response(html_content: str, status_code: int = 200) -> HTMLResponse:
    response = HTMLResponse(content=html_content, status_code=status_code)
    # The page carries tokens: never cache it, never leak its URL (code and state).
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = OAUTH_CALLBACK_CSP
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def script_data_json(value) -> str:
    """Serialise a value as JSON that is inert inside an HTML <script> element.

    `<`, `>` and `&` become \\u escapes so no value can close the element or open a
    comment; ensure_ascii escapes U+2028 and U+2029 and every other non-ASCII character.
    """
    return (
        json.dumps(value, ensure_ascii=True)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


# The callback page's only executable script. It is constant, so the page's content
# security policy can allow exactly this script by its hash and nothing else. All
# per-request data travels in a JSON data block that the browser never executes.
OAUTH_CALLBACK_SCRIPT = """(function () {
  const data = JSON.parse(document.getElementById('kanchi-oauth-data').textContent);
  const payload = data.payload;
  const redirectTarget = data.redirect;
  const allowedOrigins = new Set(data.origins);
  const channelName = data.channel;

  function sendToOpener() {
    if (!window.opener || typeof window.opener.postMessage !== 'function') {
      return false;
    }
    let delivered = false;
    allowedOrigins.forEach((origin) => {
      if (!origin) {
        return;
      }
      try {
        window.opener.postMessage({ type: 'oauth-complete', payload: payload }, origin);
        delivered = true;
      } catch (err) {
        console.warn('Failed to send OAuth payload to origin:', origin, err);
      }
    });
    if (delivered) {
      window.close();
      return true;
    }
    return false;
  }

  if (sendToOpener()) {
    return;
  }

  if (window.opener && typeof window.opener.postMessage === 'function') {
    console.warn('No allowed origins matched for OAuth postMessage; falling back to redirect.');
  }

  function fallback() {
    if (redirectTarget) {
      window.location.href = redirectTarget;
      return;
    }
    const pre = document.createElement('pre');
    pre.textContent = payload.error || 'Authentication complete. You may close this window.';
    document.body.textContent = '';
    document.body.appendChild(pre);
  }

  // A provider's isolation policy may have severed window.opener. The state-bound
  // channel can still deliver to the SPA on the callback's own origin.
  if (channelName && typeof BroadcastChannel !== 'undefined') {
    const channel = new BroadcastChannel(channelName);
    const timeout = setTimeout(() => { channel.close(); fallback(); }, 2000);
    channel.onmessage = (event) => {
      if (event.data && event.data.type === 'oauth-received') {
        clearTimeout(timeout);
        channel.close();
        window.close();
      }
    };
    channel.postMessage({ type: 'oauth-complete', payload: payload });
    return;
  }
  fallback();
})();"""

_OAUTH_CALLBACK_SCRIPT_HASH = base64.b64encode(
    hashlib.sha256(OAUTH_CALLBACK_SCRIPT.encode("utf-8")).digest()
).decode("ascii")

OAUTH_CALLBACK_CSP = (
    "default-src 'none'; "
    f"script-src 'sha256-{_OAUTH_CALLBACK_SCRIPT_HASH}'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def _build_oauth_callback_html(
    payload: dict, redirect: str, allowed_origins: Iterable[str], state: str | None = None
) -> str:
    data = script_data_json(
        {
            "payload": payload,
            "redirect": redirect,
            "origins": sorted({origin for origin in allowed_origins if origin}),
            "channel": f"kanchi-oauth:{state}" if state else None,
        }
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        '<head><meta charset="utf-8"><title>Authentication complete</title></head>\n'
        "<body>\n"
        f'<script type="application/json" id="kanchi-oauth-data">{data}</script>\n'
        f"<script>{OAUTH_CALLBACK_SCRIPT}</script>\n"
        "</body>\n"
        "</html>"
    )


def _is_https(request: Request, config: Config) -> bool:
    if request.url.scheme == "https":
        return True
    base = config.oauth_redirect_base_url or ""
    return base.lower().startswith("https://")


def _resolve_redirect_target(redirect_to: str | None, config: Config, request: Request) -> str:
    """Return an absolute redirect target or empty string when unavailable."""
    if not redirect_to:
        return config.oauth_redirect_base_url or ""

    if redirect_to.startswith("/"):
        base = config.oauth_redirect_base_url or str(request.base_url)
        return urljoin(base, redirect_to.lstrip("/"))

    return redirect_to


def _resolve_post_message_origins(
    config: Config, redirect_target: str | None, request: Request
) -> list[str]:
    """Build a deterministic list of origins we allow for postMessage targets."""
    origins: set[str] = set()

    request_origin = f"{request.url.scheme}://{request.url.netloc}"
    origins.add(request_origin)

    if config.oauth_redirect_base_url:
        origin = _extract_origin(config.oauth_redirect_base_url)
        if origin:
            origins.add(origin)

    for item in config.allowed_origins or []:
        origin = _extract_origin(item)
        if origin:
            origins.add(origin)

    if redirect_target:
        origin = _extract_origin(redirect_target)
        if origin:
            origins.add(origin)

    return sorted(origins)


def _extract_origin(value: str) -> str | None:
    """Extract the scheme/host pair from a URL-like string."""
    if not value:
        return None

    parsed = urlparse(value)
    if not parsed.scheme:
        parsed = urlparse(f"https://{value}")
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return None
