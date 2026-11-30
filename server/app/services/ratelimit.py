"""메모리 속도 제한(PLAN 4.4). uvicorn 워커가 1개라는 전제에서만 맞다."""

from __future__ import annotations

import math
import threading
from collections import defaultdict, deque

from app import clock


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, q: deque[float], now: float, window_s: int) -> None:
        while q and q[0] <= now - window_s:
            q.popleft()

    def retry_after(self, bucket: str, key: str, limit: int, window_s: int) -> int | None:
        """한도를 넘었으면 남은 초, 아니면 None. 기록하지 않는다."""
        now = clock.now().timestamp()
        with self._lock:
            q = self._hits[(bucket, key)]
            self._prune(q, now, window_s)
            if len(q) >= limit:
                return max(1, math.ceil(q[0] + window_s - now))
            return None

    def hit(self, bucket: str, key: str) -> None:
        with self._lock:
            self._hits[(bucket, key)].append(clock.now().timestamp())

    def check_and_hit(self, bucket: str, key: str, limit: int, window_s: int) -> int | None:
        with self._lock:
            now = clock.now().timestamp()
            q = self._hits[(bucket, key)]
            self._prune(q, now, window_s)
            if len(q) >= limit:
                return max(1, math.ceil(q[0] + window_s - now))
            q.append(now)
            return None

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
