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


def unauthenticated_exposure(config: Config) -> str | None:
    """Describe the exposure when authentication is off on a non-loopback address."""
    if config.auth_enabled or is_loopback_host(config.ws_host):
        return None
    return "\n".join(
        [
            _BANNER,
            f"Authentication is OFF and Kanchi listens on {config.ws_host}:{config.ws_port}.",
            "Anyone who can reach this port can, without signing in:",
            "  - read every task's arguments, keyword arguments, results and tracebacks;",
            "  - rerun any task the workers have registered, with arguments they choose;",
            "  - create workflows and webhook actions, and change or purge settings and data.",
            "Turn authentication on: AUTH_ENABLED=true, then AUTH_BASIC_ENABLED=true with",
            "BASIC_AUTH_USERNAME and BASIC_AUTH_PASSWORD_HASH, or Google or GitHub OAuth",
            "(see 'Authentication' in README.md). To keep Kanchi private instead, listen on",
            "127.0.0.1 (WS_HOST) or publish the port on 127.0.0.1 only.",
            _BANNER,
        ]
    )


def enforce_exposure_policy(config: Config) -> None:
    """Warn at start-up about an unauthenticated server reachable from the network."""
    problem = unauthenticated_exposure(config)
    if problem is None:
        return
    logger.warning(problem)  # To refuse start-up instead: raise SystemExit(problem)
