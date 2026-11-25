import logging
import os
import re
import secrets
from dataclasses import dataclass, field
from pathlib import Path

logger = logging.getLogger(__name__)
BASE_DIR = Path(__file__).resolve().parent


def _as_bool(value: str | None, default: bool = False) -> bool:
    """Parse truthy environment variables."""
    if value is None:
        return default
    return value.lower() in ("true", "1", "yes", "on")


def _split_csv(value: str | None) -> list[str]:
    """Parse comma- or space-separated strings into a list."""
    if not value:
        return []
    parts: list[str] = []
    for item in value.replace(" ", "").split(","):
        if item:
            parts.append(item)
    return parts


def _first_env(*names: str) -> str:
    """Return the first non-empty environment variable from names."""
    for name in names:
        value = os.getenv(name)
        if value and value.strip():
            return value
    return ""


def _normalize_path_prefix(value: str | None) -> str:
    """Normalize a public mount path such as /kanchi."""
    normalized = (value or "").strip()
    if not normalized:
        return ""
    normalized = "/" + normalized.strip("/")
    return "" if normalized == "/" else normalized


_MASK = "******"
# Query parameters whose values are secrets, e.g. rediss://h?password=..., sqs://?token=...
_SECRET_QUERY_PARAM = re.compile(
    r"((?:^|[?&;])[^=&;?]*(?:pass|secret|token|key|credential|auth)[^=&;?]*=)[^&;]*",
    re.IGNORECASE,
)


def _mask_query(text: str) -> str:
    return _SECRET_QUERY_PARAM.sub(lambda match: match.group(1) + _MASK, text)


def _mask_one_url(url: str) -> str:
    scheme, sep, rest = url.partition("://")
    if not sep:
        return _mask_query(url)
    # Credentials end at the last "@" before the query string; searching from the right
    # keeps an unencoded "/" or "@" in a password inside the part that gets masked.
    query_start = rest.find("?")
    at = rest.rfind("@", 0, query_start if query_start != -1 else len(rest))
    if at != -1:
        username, colon, _password = rest[:at].partition(":")
        credentials = f"{username}:{_MASK}@" if colon else f"{username}@"
        rest = rest[at + 1 :]
    else:
        credentials = ""
    return f"{scheme}://{credentials}{_mask_query(rest)}"


def mask_sensitive_url(url: str | None) -> str | None:
    """Mask passwords and secret query parameters in a URL for logs and API responses.

    Handles failover lists ("amqp://u:p@h1//;amqp://u:p@h2//"): every URL in the list
    is masked. The user name and host stay visible.
    """
    if not url:
        return url
    try:
        return ";".join(_mask_one_url(part) for part in url.split(";"))
    except Exception:  # pylint: disable=broad-except
        logger.warning("Failed to mask a URL; it is replaced entirely.")
        return _MASK


@dataclass
class Config:
    """Configuration for the Celery WebSocket Bridge"""

    # Celery broker configuration (supports both RabbitMQ and Redis)
    broker_url: str = os.getenv("CELERY_BROKER_URL", "amqp://guest:guest@localhost:5672//")

    # Database configuration
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///kanchi.db")  # Default to SQLite

    # WebSocket server configuration
    ws_host: str = os.getenv("WS_HOST", "localhost")
    ws_port: int = int(os.getenv("WS_PORT", 8765))

    # Development mode (enables unified logging)
    development_mode: bool = os.getenv("DEVELOPMENT_MODE", "false").lower() in ("true", "1", "yes")

    # Logging configuration
    log_level: str = os.getenv("LOG_LEVEL", "INFO")
    log_format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    log_file: str = os.getenv("LOG_FILE", "kanchi.log")

    # Frontend hosting
    frontend_dist_dir: str = field(
        default_factory=lambda: os.getenv("FRONTEND_DIST_DIR", str(BASE_DIR / "ui"))
    )
    frontend_api_url: str = field(default_factory=lambda: os.getenv("NUXT_PUBLIC_API_URL", ""))
    frontend_ws_url: str = field(default_factory=lambda: os.getenv("NUXT_PUBLIC_WS_URL", "/ws"))
    frontend_url: str = field(default_factory=lambda: os.getenv("NUXT_PUBLIC_FRONTEND_URL", "/ui"))
    frontend_url_prefix: str = field(
        default_factory=lambda: os.getenv("NUXT_PUBLIC_URL_PREFIX", "")
    )
    asgi_root_path: str = field(
        default_factory=lambda: _first_env(
            "KANCHI_ROOT_PATH",
            "ASGI_ROOT_PATH",
            "NUXT_PUBLIC_URL_PREFIX",
        )
    )

    # When set, GET /metrics requires "Authorization: Bearer <token>".
    metrics_auth_token: str | None = field(
        default_factory=lambda: os.getenv("METRICS_AUTH_TOKEN") or None
    )

    # Performance settings
    max_clients: int = int(os.getenv("MAX_WS_CLIENTS", 100))
    event_buffer_size: int = int(os.getenv("EVENT_BUFFER_SIZE", 1000))
    task_action_max_selection: int = int(os.getenv("TASK_ACTION_MAX_SELECTION", 100))

    # WebSocket delivery (docs/websocket-protocol.md): how long a protocol 2 client's messages
    # are collected into one frame, how many messages may wait for one client before they are
    # coalesced or dropped, and how long one send may take before that client is closed.
    ws_batch_interval_ms: int = int(os.getenv("WS_BATCH_INTERVAL_MS", 100))
    ws_client_queue_size: int = int(os.getenv("WS_CLIENT_QUEUE_SIZE", 2000))
    ws_send_timeout_seconds: float = float(os.getenv("WS_SEND_TIMEOUT_SECONDS", 10))

    # CORS / Hosts
    allowed_origins: list[str] = field(
        default_factory=lambda: _split_csv(os.getenv("ALLOWED_ORIGINS"))
    )
    allowed_hosts: list[str] = field(default_factory=lambda: _split_csv(os.getenv("ALLOWED_HOSTS")))
    # Proxies whose X-Forwarded-For and X-Forwarded-Proto Uvicorn believes (addresses or
    # networks, comma-separated, or *). Uvicorn's own variable and default.
    forwarded_allow_ips: str = field(
        default_factory=lambda: os.getenv("FORWARDED_ALLOW_IPS", "127.0.0.1,::1")
    )
    cors_allow_credentials: bool = _as_bool(
        os.getenv("CORS_ALLOW_CREDENTIALS", "true"), default=True
    )

    # Security & authentication
    auth_enabled: bool = _as_bool(os.getenv("AUTH_ENABLED", "false"))
    auth_basic_enabled: bool = _as_bool(os.getenv("AUTH_BASIC_ENABLED", "false"))
    auth_google_enabled: bool = _as_bool(os.getenv("AUTH_GOOGLE_ENABLED", "false"))
    auth_github_enabled: bool = _as_bool(os.getenv("AUTH_GITHUB_ENABLED", "false"))
    allowed_email_patterns: list[str] = field(
        default_factory=lambda: _split_csv(os.getenv("ALLOWED_EMAIL_PATTERNS"))
    )

    # Basic auth credentials (optional)
    basic_auth_username: str | None = os.getenv("BASIC_AUTH_USERNAME")
    basic_auth_password: str | None = os.getenv("BASIC_AUTH_PASSWORD")
    basic_auth_password_hash: str | None = os.getenv("BASIC_AUTH_PASSWORD_HASH")

    # Token management
    session_secret_key: str = os.getenv("SESSION_SECRET_KEY", "change-me")
    token_secret_key: str = os.getenv(
        "TOKEN_SECRET_KEY", os.getenv("SESSION_SECRET_KEY", "change-me")
    )
    access_token_lifetime_minutes: int = int(os.getenv("ACCESS_TOKEN_LIFETIME_MINUTES", 30))
    refresh_token_lifetime_hours: int = int(os.getenv("REFRESH_TOKEN_LIFETIME_HOURS", 24))
    # Absolute limit from sign-in; refreshing cannot extend a session past it.
    session_max_lifetime_hours: int = field(
        default_factory=lambda: int(os.getenv("SESSION_MAX_LIFETIME_HOURS", 168))
    )

    # OAuth settings
    oauth_redirect_base_url: str | None = os.getenv("OAUTH_REDIRECT_BASE_URL")
    google_client_id: str | None = os.getenv("GOOGLE_CLIENT_ID")
    google_client_secret: str | None = os.getenv("GOOGLE_CLIENT_SECRET")
    github_client_id: str | None = os.getenv("GITHUB_CLIENT_ID")
    github_client_secret: str | None = os.getenv("GITHUB_CLIENT_SECRET")
    oauth_state_ttl_minutes: int = int(os.getenv("OAUTH_STATE_TTL_MINUTES", 5))
    oauth_scope_google: list[str] = field(
        default_factory=lambda: _split_csv(os.getenv("GOOGLE_OAUTH_SCOPES", "openid,email,profile"))
    )
    oauth_scope_github: list[str] = field(
        default_factory=lambda: _split_csv(os.getenv("GITHUB_OAUTH_SCOPES", "read:user,user:email"))
    )

    @classmethod
    def from_env(cls) -> "Config":
        """Create config from environment variables."""
        return cls()

    def __post_init__(self) -> None:
        """Normalize secrets so we never operate with predictable defaults."""
        self.log_level = normalize_log_level(self.log_level)
        self.frontend_url_prefix = _normalize_path_prefix(self.frontend_url_prefix)
        self.asgi_root_path = _normalize_path_prefix(self.asgi_root_path)

        # Unset, empty (docker-compose passes "" for an unset variable) or the old sample
        # value: use a random secret, so tokens are never signed with a guessable key.
        if not self.session_secret_key or self.session_secret_key == "change-me":
            self.session_secret_key = secrets.token_urlsafe(32)

        if not self.token_secret_key or self.token_secret_key == "change-me":
            # Default to the session secret to preserve existing behaviour.
            self.token_secret_key = self.session_secret_key


LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def normalize_log_level(value: str | None) -> str:
    """``LOG_LEVEL`` in any case (``debug``, `` Info ``); an unknown level is INFO."""
    level = (value or "").strip().upper()
    if level == "WARN":
        level = "WARNING"
    if level not in LOG_LEVELS:
        if level:
            logger.warning(
                "LOG_LEVEL=%r is not one of %s; using INFO", value, ", ".join(LOG_LEVELS)
            )
        return "INFO"
    return level


# Settings that used to exist and no longer do anything, with the reason.
REMOVED_SETTINGS = {
    "ENABLE_PICKLE_SERIALIZATION": (
        "it never had an effect: Celery's event receiver accepts only JSON events, and "
        "Kanchi consumes nothing else"
    ),
}


def removed_settings_in_use(environ=None) -> list[str]:
    """Start-up warnings for removed settings that are still set."""
    environ = os.environ if environ is None else environ
    return [
        f"{name} is set but has been removed and is ignored: {reason}."
        for name, reason in REMOVED_SETTINGS.items()
        if environ.get(name, "").strip()
    ]
