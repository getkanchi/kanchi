"""Authentication service handling user and session lifecycle."""

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import urlencode, urlparse
from uuid import uuid4

import aiohttp
from sqlalchemy.orm import Session

from database import UserDB, UserSessionDB
from security.auth import (
    EMAIL_NOT_VERIFIED_MESSAGE,
    AuthenticatedUser,
    AuthError,
    AuthManager,
)
from services.environment_service import default_environment_id

logger = logging.getLogger(__name__)

LAST_ACTIVE_WRITE_INTERVAL = timedelta(seconds=60)


@dataclass
class LoginResult:
    """Result returned after a successful login/refresh."""

    user: UserDB
    session: UserSessionDB
    access_token: str
    refresh_token: str
    access_token_expires_at: datetime
    refresh_token_expires_at: datetime


class AuthService:
    """Service encapsulating authentication and token management logic."""

    def __init__(self, session: Session, auth_manager: AuthManager):
        self.session = session
        self.auth_manager = auth_manager

    @staticmethod
    def _normalize_timestamp(value: datetime | None) -> datetime | None:
        """Return a timezone-aware timestamp (assumes UTC when naive)."""
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    # Core helpers
    def authenticate_access_token(self, token: str) -> AuthenticatedUser:
        payload = self.auth_manager.decode_access_token(token)

        session_db = (
            self.session.query(UserSessionDB)
            .filter(UserSessionDB.session_id == payload.session_id)
            .first()
        )
        if not session_db or not session_db.user_id:
            raise AuthError("Session not found for token")

        if session_db.access_token_hash != self.auth_manager.token_manager.hash_token(token):
            raise AuthError("Access token mismatch")

        access_expiry = self._normalize_timestamp(session_db.access_token_expires_at)

        if access_expiry and access_expiry <= datetime.now(UTC):
            raise AuthError("Access token expired")

        user = self.session.query(UserDB).filter(UserDB.id == payload.user_id).first()
        if not user:
            raise AuthError("User not found")

        if not user.is_active:
            raise AuthError("User is inactive")

        # Every authenticated request lands here; write last_active at most once a minute
        # per session instead of committing on every request.
        now = datetime.now(UTC)
        last_active = self._normalize_timestamp(cast(datetime | None, session_db.last_active))
        if last_active is None or now - last_active >= LAST_ACTIVE_WRITE_INTERVAL:
            session_db.last_active = now
            self.session.commit()

        return AuthenticatedUser(
            id=user.id,
            email=user.email,
            provider=session_db.auth_provider or user.provider,
            session_id=session_db.session_id,
            name=user.name,
            scopes=tuple(session_db.token_scopes or payload.scopes),
        )

    def authenticate_refresh_token(self, token: str) -> UserSessionDB:
        payload = self.auth_manager.decode_refresh_token(token)
        session_db = (
            self.session.query(UserSessionDB)
            .filter(UserSessionDB.session_id == payload.session_id)
            .first()
        )
        if not session_db or not session_db.user_id:
            raise AuthError("Session not found for refresh token")

        if session_db.refresh_token_hash != self.auth_manager.token_manager.hash_token(token):
            raise AuthError("Refresh token mismatch")

        refresh_expiry = self._normalize_timestamp(session_db.refresh_token_expires_at)

        if refresh_expiry and refresh_expiry <= datetime.now(UTC):
            raise AuthError("Refresh token expired")

        return session_db

    def session_ends_at(self, session_id: str) -> datetime | None:
        """When a signed-in session can no longer be used; None if it already cannot.

        A session lives while its refresh token can be used: not signed out, refresh token
        not expired (its expiry never passes the session's maximum lifetime), user active.
        """
        session_db = (
            self.session.query(UserSessionDB).filter(UserSessionDB.session_id == session_id).first()
        )
        if not session_db or not session_db.user_id or not session_db.refresh_token_hash:
            return None
        ends_at = self._normalize_timestamp(session_db.refresh_token_expires_at)
        if ends_at is None or ends_at <= datetime.now(UTC):
            return None
        user = self.session.query(UserDB).filter(UserDB.id == session_db.user_id).first()
        if not user or not user.is_active:
            return None
        return ends_at

    def logout_session(self, session_id: str) -> None:
        session_db = (
            self.session.query(UserSessionDB).filter(UserSessionDB.session_id == session_id).first()
        )
        if not session_db:
            return

        session_db.access_token_hash = None
        session_db.refresh_token_hash = None
        session_db.access_token_expires_at = None
        session_db.refresh_token_expires_at = None
        session_db.token_scopes = []
        session_db.last_active = datetime.now(UTC)
        self.session.commit()

    # Login flows
    def basic_login(
        self, username: str, password: str, session_id: str | None = None
    ) -> LoginResult:
        if not self.auth_manager.verify_basic_credentials(username, password):
            raise AuthError("Invalid username or password")

        # ALLOWED_EMAIL_PATTERNS restricts OAuth accounts only: the basic-auth user is the
        # one the operator configured, and its name need not look like an email address.
        email = username.lower()

        user = self._get_or_create_user(
            provider="basic",
            email=email,
            name=username,
            provider_account_id=email,
            avatar_url=None,
        )
        return self._create_session_for_user(
            user, provider="basic", scopes=(), session_id=session_id
        )

    async def build_oauth_authorization_url(
        self,
        provider: str,
        redirect_to: str | None = None,
        session_id: str | None = None,
    ) -> tuple[str, str, str]:
        """Return the provider's authorization URL, the state and the browser binding."""
        provider_cfg = self.auth_manager.get_oauth_provider(provider)
        if not provider_cfg.is_available():
            raise AuthError(f"{provider_cfg.name.title()} OAuth is not configured")

        sanitized_redirect = self._sanitize_redirect_target(redirect_to)

        state_token, binding = self.auth_manager.create_oauth_state(
            provider,
            redirect_to=sanitized_redirect,
            session_id=session_id,
        )
        redirect_uri = self.auth_manager.build_oauth_redirect_uri(provider)

        params = {
            "client_id": provider_cfg.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(provider_cfg.scope),
            "state": state_token,
        }
        if provider_cfg.name == "google":
            # No access_type=offline: Kanchi never uses a Google refresh token, so it should
            # not ask for one. select_account lets people with several accounts pick one.
            params["prompt"] = "select_account"

        authorize_url = f"{provider_cfg.authorize_url}?{urlencode(params)}"
        return authorize_url, state_token, binding

    async def complete_oauth_login(
        self,
        provider: str,
        code: str,
        state: str,
        browser_binding: str | None,
    ) -> tuple[LoginResult, str | None]:
        provider_cfg = self.auth_manager.get_oauth_provider(provider)
        if not provider_cfg.is_available():
            raise AuthError(f"{provider_cfg.name.title()} OAuth is not configured")

        state_payload = self.auth_manager.verify_oauth_state(provider, state, browser_binding)
        redirect_uri = self.auth_manager.build_oauth_redirect_uri(provider)
        session_from_state = state_payload.get("session_id")
        redirect_to = self._sanitize_redirect_target(state_payload.get("redirect_to"))

        token_data = await self._exchange_oauth_code(provider_cfg, code, redirect_uri)
        userinfo = await self._fetch_userinfo(provider_cfg, token_data)

        email = (userinfo.get("email") or "").lower()
        if not email:
            raise AuthError("Email not available from provider")
        if not self._email_verified(userinfo):
            raise AuthError(EMAIL_NOT_VERIFIED_MESSAGE)
        if not self.auth_manager.is_email_allowed(email):
            raise AuthError("Email not allowed")

        provider_account_id = str(
            userinfo.get("sub") or userinfo.get("id") or userinfo.get("user_id") or email
        )

        user = self._get_or_create_user(
            provider=provider_cfg.name,
            email=email,
            name=userinfo.get("name") or userinfo.get("login") or email,
            provider_account_id=provider_account_id,
            avatar_url=userinfo.get("picture") or userinfo.get("avatar_url"),
        )

        scopes = tuple(provider_cfg.scope)
        login_result = self._create_session_for_user(
            user,
            provider=provider_cfg.name,
            scopes=scopes,
            session_id=session_from_state,
        )
        return login_result, redirect_to

    # Token lifecycle
    def refresh_tokens(self, refresh_token: str) -> LoginResult:
        session_db = self.authenticate_refresh_token(refresh_token)
        signed_in_at = self.auth_manager.signed_in_at(
            self.auth_manager.decode_refresh_token(refresh_token)
        )
        if self.auth_manager.session_deadline(signed_in_at) <= datetime.now(UTC):
            raise AuthError("Session reached its maximum lifetime; sign in again")
        user = self.session.query(UserDB).filter(UserDB.id == session_db.user_id).first()
        if not user:
            raise AuthError("User not found for session")

        access_token, access_exp = self.auth_manager.create_access_token(
            user_id=user.id,
            session_id=session_db.session_id,
            scopes=tuple(session_db.token_scopes or ()),
            signed_in_at=signed_in_at,
        )
        new_refresh_token, refresh_exp = self.auth_manager.create_refresh_token(
            user_id=user.id,
            session_id=session_db.session_id,
            signed_in_at=signed_in_at,
        )

        session_db.access_token_hash = self.auth_manager.token_manager.hash_token(access_token)
        session_db.refresh_token_hash = self.auth_manager.token_manager.hash_token(
            new_refresh_token
        )
        session_db.access_token_expires_at = access_exp
        session_db.refresh_token_expires_at = refresh_exp
        session_db.last_active = datetime.now(UTC)
        self.session.commit()

        return LoginResult(
            user=user,
            session=session_db,
            access_token=access_token,
            refresh_token=new_refresh_token,
            access_token_expires_at=access_exp,
            refresh_token_expires_at=refresh_exp,
        )

    # Internal utilities
    def _create_session_for_user(
        self,
        user: UserDB,
        provider: str,
        scopes: tuple[str, ...],
        session_id: str | None = None,
    ) -> LoginResult:
        now = datetime.now(UTC)
        if session_id:
            session_db = (
                self.session.query(UserSessionDB)
                .filter(UserSessionDB.session_id == session_id)
                .first()
            )
        else:
            session_db = None

        if session_db is not None and session_db.user_id and session_db.user_id != user.id:
            # The caller named a session that belongs to another user: never take it over.
            session_db = None
            session_id = None

        if session_db is None:
            session_db = UserSessionDB(
                session_id=session_id or str(uuid4()),
                active_environment_id=default_environment_id(self.session),
                preferences={},
                created_at=now,
                last_active=now,
            )
            self.session.add(session_db)
        else:
            session_db.last_active = now
            if not session_db.created_at:
                session_db.created_at = now

        session_db.user_id = user.id
        session_db.auth_provider = provider
        session_db.token_scopes = list(scopes)

        access_token, access_exp = self.auth_manager.create_access_token(
            user_id=user.id,
            session_id=session_db.session_id,
            scopes=scopes,
        )
        refresh_token, refresh_exp = self.auth_manager.create_refresh_token(
            user_id=user.id,
            session_id=session_db.session_id,
        )

        session_db.access_token_hash = self.auth_manager.token_manager.hash_token(access_token)
        session_db.refresh_token_hash = self.auth_manager.token_manager.hash_token(refresh_token)
        session_db.access_token_expires_at = access_exp
        session_db.refresh_token_expires_at = refresh_exp
        session_db.last_active = now

        user.last_login_at = now
        if not user.created_at:
            user.created_at = now
        user.updated_at = now

        self.session.commit()
        self.session.refresh(session_db)
        self.session.refresh(user)

        return LoginResult(
            user=user,
            session=session_db,
            access_token=access_token,
            refresh_token=refresh_token,
            access_token_expires_at=access_exp,
            refresh_token_expires_at=refresh_exp,
        )

    def _get_or_create_user(
        self,
        provider: str,
        email: str,
        name: str | None,
        provider_account_id: str,
        avatar_url: str | None,
    ) -> UserDB:
        user = (
            self.session.query(UserDB)
            .filter(
                UserDB.email == email,
                UserDB.provider == provider,
            )
            .first()
        )

        now = datetime.now(UTC)
        if user:
            user.name = name or user.name
            user.provider_account_id = provider_account_id
            user.avatar_url = avatar_url or user.avatar_url
            user.updated_at = now
        else:
            user = UserDB(
                id=str(uuid4()),
                email=email,
                name=name or email,
                provider=provider,
                provider_account_id=provider_account_id,
                avatar_url=avatar_url,
                created_at=now,
                updated_at=now,
                last_login_at=now,
            )
            self.session.add(user)

        self.session.commit()
        self.session.refresh(user)
        return user

    def _sanitize_redirect_target(self, redirect_to: str | None) -> str | None:
        """Allow only relative redirects or URLs that match an approved origin."""
        if not redirect_to:
            return None

        trimmed = redirect_to.strip()
        if not trimmed:
            return None

        if trimmed.startswith("/"):
            return trimmed

        try:
            target = urlparse(trimmed)
        except ValueError:
            return None

        if not target.scheme or not target.netloc:
            return None

        origin = f"{target.scheme}://{target.netloc}"
        if origin not in self._allowed_oauth_origins():
            return None

        sanitized = target._replace(fragment="")
        return sanitized.geturl()

    def _allowed_oauth_origins(self) -> set[str]:
        """Build the set of origins permitted for OAuth redirects/postMessage."""
        config = self.auth_manager.config
        origins: set[str] = set()

        def add_origin(candidate: str | None):
            if not candidate or candidate == "*":
                return
            parsed = urlparse(candidate)
            if not parsed.scheme:
                parsed = urlparse(f"https://{candidate}")
            if parsed.scheme and parsed.netloc:
                origins.add(f"{parsed.scheme}://{parsed.netloc}")

        add_origin(config.oauth_redirect_base_url)
        for item in config.allowed_origins or []:
            add_origin(item)

        return origins

    async def _exchange_oauth_code(
        self, provider_cfg, code: str, redirect_uri: str
    ) -> dict[str, any]:
        payload = {
            "client_id": provider_cfg.client_id,
            "client_secret": provider_cfg.client_secret,
            "code": code,
            "grant_type": "authorization_code",
            "redirect_uri": redirect_uri,
        }

        headers = {"Accept": "application/json"}
        async with aiohttp.ClientSession() as client:
            async with client.post(
                provider_cfg.token_url, data=payload, headers=headers
            ) as response:
                if response.status >= 400:
                    text = await response.text()
                    logger.error("OAuth token exchange failed: %s", text)
                    raise AuthError("Failed to exchange OAuth code for token")
                token_data = await response.json()
                return token_data

    async def _fetch_userinfo(self, provider_cfg, token_data: dict[str, any]) -> dict[str, any]:
        access_token = token_data.get("access_token")
        if not access_token:
            raise AuthError("OAuth provider did not return an access token")

        headers = {"Authorization": f"Bearer {access_token}", "Accept": "application/json"}
        async with aiohttp.ClientSession() as client:
            async with client.get(provider_cfg.userinfo_url, headers=headers) as response:
                if response.status >= 400:
                    text = await response.text()
                    logger.error("Failed to fetch user info: %s", text)
                    raise AuthError("Failed to fetch user info from provider")
                data = await response.json()

        if provider_cfg.name == "github":
            # The profile's public email says nothing about verification; only the emails
            # endpoint does. Use the verified primary address, or none at all.
            data["email"] = None
            data["email_verified"] = False
            async with aiohttp.ClientSession() as client:
                async with client.get(
                    "https://api.github.com/user/emails", headers=headers
                ) as response:
                    emails = await response.json() if response.status < 400 else []
            primary = select_github_primary_email(emails)
            if primary:
                data["email"] = primary
                data["email_verified"] = True
        return data

    @staticmethod
    def _email_verified(userinfo: dict[str, Any]) -> bool:
        """Google's OpenID userinfo says email_verified; GitHub's is set in _fetch_userinfo."""
        verified = userinfo.get("email_verified")
        return verified is True or (isinstance(verified, str) and verified.lower() == "true")


def select_github_primary_email(emails) -> str | None:
    """Return GitHub's primary address if it is verified, else None."""
    if not isinstance(emails, list):
        return None
    for item in emails:
        if isinstance(item, dict) and item.get("primary") and item.get("verified"):
            email = item.get("email")
            return email if isinstance(email, str) and email else None
    return None
