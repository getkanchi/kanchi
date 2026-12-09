"""In-memory rate limiting for password sign-in.

Failed attempts are counted per (client address, user name) and per client address, in a
sliding window. While a key is over its limit, further attempts are refused without checking
the password. A successful sign-in clears the (address, user name) count. State lives in one
process; with several processes each counts on its own.
"""

import hashlib
import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable


class LoginRateLimiter:
    def __init__(
        self,
        *,
        max_failures_per_user: int = 5,
        max_failures_per_address: int = 20,
        window_seconds: float = 300.0,
        max_keys: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.max_failures_per_user = max_failures_per_user
        self.max_failures_per_address = max_failures_per_address
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._clock = clock
        self._failures: OrderedDict[tuple[str, ...], deque[float]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def _user_key(address: str, username: str) -> tuple[str, ...]:
        # Only a digest of the user name is held, since people type passwords into it.
        digest = hashlib.sha256(username.strip().lower().encode("utf-8")).hexdigest()
        return ("user", address, digest)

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

    def retry_after(self, address: str, username: str) -> int | None:
        """Seconds until another attempt is allowed, or None when it is allowed now."""
        now = self._clock()
        with self._lock:
            waits = []
            for key, limit in (
                (self._user_key(address, username), self.max_failures_per_user),
                (self._address_key(address), self.max_failures_per_address),
            ):
                attempts = self._recent(key, now)
                if len(attempts) >= limit:
                    waits.append(attempts[0] + self.window_seconds - now)
            if not waits:
                return None
            return max(1, int(max(waits) + 0.999))

    def record_failure(self, address: str, username: str) -> None:
        now = self._clock()
        with self._lock:
            for key in (self._user_key(address, username), self._address_key(address)):
                attempts = self._failures.setdefault(key, deque())
                attempts.append(now)
                self._failures.move_to_end(key)
            while len(self._failures) > self.max_keys:
                self._failures.popitem(last=False)

    def record_success(self, address: str, username: str) -> None:
        with self._lock:
            self._failures.pop(self._user_key(address, username), None)
