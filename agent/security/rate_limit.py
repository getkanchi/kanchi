"""In-memory rate limiting for password sign-in.

Failed attempts are counted in a sliding window per (client address, user name), per user
name from any address, and per client address. While a key is over its limit, further
attempts are refused without checking the password. A successful sign-in clears the
(address, user name) count. State lives in one process; with several processes each counts
on its own.

Behind a reverse proxy, the client address is the proxy's unless Uvicorn trusts the proxy
(``FORWARDED_ALLOW_IPS``) and takes the address from ``X-Forwarded-For``. Every client then
shares one address, and the per-address limit would lock everyone out after a few failures.
So when a request carries ``X-Forwarded-For`` that does not contain its client address (the
proxy was not trusted), the per-address limit is not applied and a warning says what to set;
the per-user-name limit still protects the account.
"""

import hashlib
import logging
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

_warned_proxies: set[str] = set()


def sign_in_address(request: Any) -> tuple[str, bool]:
    """The client address to count sign-in failures against, and whether it is shared.

    Shared: the request came through a proxy Kanchi does not trust, so the address is the
    proxy's, the same for every client.
    """
    address = request.client.host if request.client else "unknown"
    forwarded = [
        part.strip()
        for value in request.headers.getlist("x-forwarded-for")
        for part in value.split(",")
        if part.strip()
    ]
    shared = bool(forwarded) and address not in forwarded
    if shared and address not in _warned_proxies and len(_warned_proxies) < 100:
        _warned_proxies.add(address)
        logger.warning(
            "Sign-in requests arrive through a proxy at %s that Kanchi does not trust, so every "
            "client has that address. The per-address sign-in limit is off for them; the "
            "per-user limit still applies. Set FORWARDED_ALLOW_IPS=%s (or the proxy's "
            "network) so Kanchi takes the client address from X-Forwarded-For.",
            address,
            address,
        )
    return address, shared


class LoginRateLimiter:
    def __init__(
        self,
        *,
        max_failures_per_user: int = 5,
        max_failures_per_username: int = 50,
        max_failures_per_address: int = 20,
        window_seconds: float = 300.0,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.max_failures_per_user = max_failures_per_user
        # From any address: guessing from many addresses (or through an untrusted proxy)
        # still ends. It can lock the account for one window; that is the price.
        self.max_failures_per_username = max_failures_per_username
        self.max_failures_per_address = max_failures_per_address
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._failures: OrderedDict[tuple[str, ...], deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _digest(username: str) -> str:
        # Only a digest of the user name is held, since people type passwords into it.
        return hashlib.sha256(username.strip().lower().encode("utf-8")).hexdigest()

    @classmethod
    def _user_key(cls, address: str, username: str) -> tuple[str, ...]:
        return ("user", address, cls._digest(username))

    @classmethod
    def _username_key(cls, username: str) -> tuple[str, ...]:
        return ("username", cls._digest(username))

    def _keys(
        self, address: str, username: str, shared_address: bool
    ) -> list[tuple[tuple[str, ...], int]]:
        keys = [
            (self._user_key(address, username), self.max_failures_per_user),
            (self._username_key(username), self.max_failures_per_username),
        ]
        if not shared_address:
            keys.append((self._address_key(address), self.max_failures_per_address))
        return keys

    @staticmethod
    def _address_key(address: str) -> tuple[str, ...]:
        return ("address", address)

    def _recent(self, key: tuple[str, ...], now: float) -> deque[float]:
        attempts = self._failures.get(key)
        if attempts is None:
            return deque()
        while attempts and attempts[0] <= now - self.window_seconds:
            attempts.popleft()
        if not attempts:
            del self._failures[key]
        return attempts

    def retry_after(
        self, address: str, username: str, *, shared_address: bool = False
    ) -> int | None:
        """Seconds until another attempt is allowed, or None when it is allowed now."""
        now = self._clock()
        with self._lock:
            waits = []
            for key, limit in self._keys(address, username, shared_address):
                attempts = self._recent(key, now)
                if len(attempts) >= limit:
                    waits.append(attempts[0] + self.window_seconds - now)
            if not waits:
                return None
            return max(1, int(max(waits) + 0.999))

    def record_failure(self, address: str, username: str, *, shared_address: bool = False) -> None:
        now = self._clock()
        with self._lock:
            for key, _limit in self._keys(address, username, shared_address):
                attempts = self._failures.setdefault(key, deque())
                attempts.append(now)
                self._failures.move_to_end(key)
            while len(self._failures) > self.max_keys:
                self._failures.popitem(last=False)

    def record_success(self, address: str, username: str) -> None:
        with self._lock:
            self._failures.pop(self._user_key(address, username), None)
