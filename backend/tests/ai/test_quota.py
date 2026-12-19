"""Tests for QuotaTracker sliding-window and daily budget accounting."""

from __future__ import annotations

import asyncio
from datetime import date

import pytest
from app.ai.errors import AIQuotaExhausted
from app.ai.quota import QuotaTracker


def test_daily_budget_exhaustion_raises():
    tracker = QuotaTracker(daily_budget=3, requests_per_minute=10)

    async def run():
        await tracker.acquire()
        await tracker.acquire()
        await tracker.acquire()
        with pytest.raises(AIQuotaExhausted, match="Daily"):
            await tracker.acquire()

    asyncio.run(run())
    assert tracker.used_today() == 3
    assert tracker.remaining_today() == 0


def test_daily_budget_resets_on_utc_rollover():
    current_day = [date(2026, 12, 19)]
    tracker = QuotaTracker(
        daily_budget=2,
        requests_per_minute=10,
        date_fn=lambda: current_day[0],
    )

    async def run():
        await tracker.acquire()
        await tracker.acquire()
        with pytest.raises(AIQuotaExhausted):
            await tracker.acquire()
        current_day[0] = date(2026, 12, 20)
        await tracker.acquire()
        assert tracker.used_today() == 1
        assert tracker.remaining_today() == 1

    asyncio.run(run())


def test_per_minute_window_waits_then_allows():
    now = [100.0]
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)
        now[0] += seconds

    tracker = QuotaTracker(
        daily_budget=10,
        requests_per_minute=2,
        clock=lambda: now[0],
        sleep_fn=fake_sleep,
    )

    async def run():
        await tracker.acquire()
        now[0] += 5.0
        await tracker.acquire()
        # 3rd call hits 2/min cap and waits ~55s until oldest leaves window
        await tracker.acquire()

    asyncio.run(run())
    assert sleeps and sleeps[0] == pytest.approx(55.0, abs=0.1)
    assert tracker.used_today() == 3
