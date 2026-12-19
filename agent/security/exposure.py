"""Start-up checks for configurations that expose Kanchi more than the operator may expect."""

import ipaddress
import logging

from config import Config

logger = logging.getLogger(__name__)

_BANNER = "*" * 78


def is_loopback_host(host: str) -> bool:
    """True when a bind address only accepts connections from this machine."""
    candidate = (host or "").strip().strip("[]").lower()
    if candidate == "localhost":
        return True
    try:
        return ipaddress.ip_address(candidate).is_loopback
    except ValueError:
        return False


def is_wildcard_host(host: str) -> bool:
    """True for 0.0.0.0 and ::, which listen on every interface of the machine."""
    candidate = (host or "").strip().strip("[]")
    try:
        return ipaddress.ip_address(candidate).is_unspecified
    except ValueError:
        return False


def unauthenticated_exposure(config: Config) -> str | None:
    """Describe the exposure when authentication is off on a non-loopback address.

    On 0.0.0.0 or :: (the Docker image's default) Kanchi cannot tell who can reach it: in
    a container that depends on how the port is published, which it cannot see. The text
    says so instead of claiming the port is open to everyone, and still says what anyone
    who can reach it may do.
    """
    if config.auth_enabled or is_loopback_host(config.ws_host):
        return None
    address = f"{config.ws_host}:{config.ws_port}"
    if is_wildcard_host(config.ws_host):
        where = [
            f"Authentication is OFF and Kanchi listens on every network interface ({address}).",
            "In a container that is normal: who can reach it depends on how the port is",
            "published (docker run -p, Compose ports, a Kubernetes Service or Ingress), which",
            "Kanchi cannot see. Anyone who can reach this port can, without signing in:",
        ]
        private = [
            "publish the port on 127.0.0.1 only, or, outside a container, listen on",
            "127.0.0.1 (WS_HOST).",
        ]
    else:
        where = [
            f"Authentication is OFF and Kanchi listens on {address}.",
            "Anyone who can reach this address can, without signing in:",
        ]
        private = ["listen on 127.0.0.1 (WS_HOST) or publish the port on 127.0.0.1 only."]
    return "\n".join(
        [
            _BANNER,
            *where,
            "  - read every task's arguments, keyword arguments, results and tracebacks;",
            "  - rerun any task the workers have registered, with arguments they choose;",
            "  - create workflows and webhook actions, and change or purge settings and data.",
            "Turn authentication on: AUTH_ENABLED=true, then AUTH_BASIC_ENABLED=true with",
            "BASIC_AUTH_USERNAME and BASIC_AUTH_PASSWORD_HASH, or Google or GitHub OAuth",
            "(see https://kanchi.io/docs/access/). To keep Kanchi private instead,",
            *private,
            _BANNER,
        ]
    )


def enforce_exposure_policy(config: Config) -> None:
    """Warn at start-up about an unauthenticated server reachable from the network."""
    problem = unauthenticated_exposure(config)
    if problem is None:
        return
    logger.warning(problem)  # To refuse start-up instead: raise SystemExit(problem)


def oauth_policy_warning(config: Config) -> str | None:
    """Describe what an OAuth configuration lets through, when it deserves attention."""
    oauth_on = config.auth_enabled and (config.auth_google_enabled or config.auth_github_enabled)
    if not oauth_on or config.allowed_email_patterns:
        return None
    return (
        "OAuth is enabled and ALLOWED_EMAIL_PATTERNS is empty: any Google or GitHub account "
        "with a verified email can sign in to Kanchi. Set ALLOWED_EMAIL_PATTERNS (for "
        "example *@example.com) to admit only your own addresses."
    )


def warn_about_oauth_policy(config: Config) -> None:
    message = oauth_policy_warning(config)
    if message:
        logger.warning(message)
