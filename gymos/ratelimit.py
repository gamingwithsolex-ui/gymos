"""In-memory sliding-window rate limiter (per process). Good for a single-instance
deployment; documented in DEPLOYMENT.md (use a reverse-proxy limit if you scale out)."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque


class RateLimiter:
    def __init__(self, now=time.monotonic):
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()
        self._now = now
        self._calls = 0

    def hit(self, key: str, limit: int, window: float = 60.0) -> tuple[bool, int]:
        """Record a hit. Returns (allowed, retry_after_seconds)."""
        t = self._now()
        with self._lock:
            self._calls += 1
            if self._calls % 2000 == 0:
                self._prune(t, window)
            q = self._hits[key]
            while q and q[0] <= t - window:
                q.popleft()
            if len(q) >= limit:
                return False, max(1, int(q[0] + window - t) + 1)
            q.append(t)
            return True, 0

    def _prune(self, t: float, window: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] <= t - window]:
            del self._hits[k]

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()
