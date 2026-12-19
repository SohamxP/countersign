"""In-memory per-minute and per-UTC-day request budget tracker.

Note: Counters live in process memory and reset on restart (e.g. Render redeploy).
No database tables are added for quota tracking.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from datetime import date, datetime, timezone

from app.ai.errors import AIQuotaExhausted

WINDOW_SECONDS = 60.0
MAX_WAIT_SECONDS = 65.0


def _utc_today() -> date:
    return datetime.now(timezone.utc).date()


class QuotaTracker:
    """Async-safe sliding-window (RPM) and UTC-daily request counter.

    Every outbound LLM request (including retries and failed attempts) calls
    ``acquire()`` before sending, matching OpenRouter's free-tier accounting.
    """

    def __init__(
        self,
        *,
        daily_budget: int = 45,
        requests_per_minute: int = 15,
        clock: Callable[[], float] = time.monotonic,
        date_fn: Callable[[], date] = _utc_today,
        sleep_fn: Callable[[float], Awaitable[None]] = asyncio.sleep,
        max_wait_seconds: float = MAX_WAIT_SECONDS,
    ) -> None:
        if daily_budget <= 0 or requests_per_minute <= 0:
            raise ValueError("Quota limits must be positive integers")
        self.daily_budget = daily_budget
        self.requests_per_minute = requests_per_minute
        self._clock = clock
        self._date_fn = date_fn
        self._sleep = sleep_fn
        self._max_wait_seconds = max_wait_seconds

        self._lock = asyncio.Lock()
        self._daily_date: date = date_fn()
        self._daily_used: int = 0
        self._minute_window: deque[float] = deque()

    def _rollover_if_needed(self) -> None:
        today = self._date_fn()
        if today != self._daily_date:
            self._daily_date = today
            self._daily_used = 0

    def _prune_window(self, now: float) -> None:
        cutoff = now - WINDOW_SECONDS
        while self._minute_window and self._minute_window[0] <= cutoff:
            self._minute_window.popleft()

    async def acquire(self) -> None:
        """Reserve one request slot or raise AIQuotaExhausted if daily budget is spent."""
        waited = 0.0
        while True:
            async with self._lock:
                self._rollover_if_needed()
                if self._daily_used >= self.daily_budget:
                    raise AIQuotaExhausted(
                        f"Daily AI request budget exhausted ({self._daily_used}/{self.daily_budget} UTC)"
                    )
                now = self._clock()
                self._prune_window(now)
                if len(self._minute_window) < self.requests_per_minute:
                    self._minute_window.append(now)
                    self._daily_used += 1
                    return
                delay = max(0.01, (self._minute_window[0] + WINDOW_SECONDS) - now)
                if waited + delay > self._max_wait_seconds:
                    raise AIQuotaExhausted(
                        f"Per-minute AI request limit reached ({self.requests_per_minute}/min)"
                    )
            await self._sleep(delay)
            waited += delay

    def used_today(self) -> int:
        self._rollover_if_needed()
        return self._daily_used

    def remaining_today(self) -> int:
        self._rollover_if_needed()
        return max(0, self.daily_budget - self._daily_used)

    def snapshot(self) -> dict[str, int | str]:
        self._rollover_if_needed()
        now = self._clock()
        self._prune_window(now)
        return {
            "utc_date": self._daily_date.isoformat(),
            "daily_used": self._daily_used,
            "daily_budget": self.daily_budget,
            "daily_remaining": max(0, self.daily_budget - self._daily_used),
            "minute_used": len(self._minute_window),
            "requests_per_minute": self.requests_per_minute,
        }
