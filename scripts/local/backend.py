"""Local-only entry point: the production application with a loopback OAuth fixture."""

import os

from security.auth import AuthManager

original_provider = AuthManager.get_oauth_provider


def local_provider(self, provider):
    config = original_provider(self, provider)
    fixture_url = os.environ["KANCHI_LOCAL_OAUTH_URL"]
    config.authorize_url = f"{fixture_url}/authorize"
    config.token_url = f"{fixture_url}/token"
    config.userinfo_url = f"{fixture_url}/userinfo"
    return config


AuthManager.get_oauth_provider = local_provider

# Import after installing the fixture; no production auth code is altered.
from app import app  # noqa: E402,F401
