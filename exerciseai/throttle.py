"""Space out model calls so a rate-limited service (Gemini's free tier says "limit: 15" requests, taken to be per minute) is not flooded."""

from __future__ import annotations

import threading
import time
from typing import Callable


class Throttle:
    def __init__(self, min_interval: float, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.min_interval = min_interval
        self._clock, self._sleep = clock, sleep
        self._next_free = 0.0
        self._lock = threading.Lock()

    def wait(self) -> float:
        """Block until a call is allowed; returns how long it waited. An interval of 0 never waits."""
        if self.min_interval <= 0:
            return 0.0
        with self._lock:
            now = self._clock()
            delay = max(0.0, self._next_free - now)
            self._next_free = max(now, self._next_free) + self.min_interval
        if delay:
            self._sleep(delay)
        return delay
