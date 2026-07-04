from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from typing import Callable


@dataclass
class _FailureBucket:
    failures: list[float]
    locked_until: float = 0


class LoginGuard:
    def __init__(
        self,
        max_failures: int = 5,
        lock_seconds: int = 300,
        window_seconds: int = 900,
        now_func: Callable[[], float] | None = None,
    ) -> None:
        self.max_failures = max(1, int(max_failures or 5))
        self.lock_seconds = max(1, int(lock_seconds or 300))
        self.window_seconds = max(1, int(window_seconds or 900))
        self._now = now_func or time.time
        self._lock = threading.Lock()
        self._buckets: dict[str, _FailureBucket] = {}

    @classmethod
    def from_env(cls) -> "LoginGuard":
        return cls(
            max_failures=_int_env("LIPPI_OPS_LOGIN_MAX_FAILURES", 5),
            lock_seconds=_int_env("LIPPI_OPS_LOGIN_LOCK_SECONDS", 300),
            window_seconds=_int_env("LIPPI_OPS_LOGIN_WINDOW_SECONDS", 900),
        )

    def locked_for(self, username: str, ip: str) -> int:
        key = self._key(username, ip)
        now = self._now()
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket or bucket.locked_until <= now:
                return 0
            return int(bucket.locked_until - now + 0.999)

    def record_failure(self, username: str, ip: str) -> int:
        key = self._key(username, ip)
        now = self._now()
        with self._lock:
            bucket = self._buckets.setdefault(key, _FailureBucket(failures=[]))
            bucket.failures = [item for item in bucket.failures if item >= now - self.window_seconds]
            bucket.failures.append(now)
            if len(bucket.failures) >= self.max_failures:
                bucket.locked_until = now + self.lock_seconds
                return self.lock_seconds
            return 0

    def record_success(self, username: str, ip: str) -> None:
        key = self._key(username, ip)
        with self._lock:
            self._buckets.pop(key, None)

    @staticmethod
    def _key(username: str, ip: str) -> str:
        return f"{str(username or '').strip().lower()}|{str(ip or '').strip()}"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except (TypeError, ValueError):
        return default

