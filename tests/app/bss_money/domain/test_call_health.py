"""The Calls page's rules: the windows, what counts as reached, and when the banner shows."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.bss_money.domain.call_health import (
    CallCount,
    CallPeriod,
    CallType,
    HealthState,
    Totals,
    health,
    totals,
    window_for,
)

NOW = datetime(2026, 12, 30, 23, 17, 42, 5, tzinfo=UTC)  # 31 December already in Lagos


@pytest.mark.parametrize(
    ("period", "start"),
    [
        (CallPeriod.HOUR, datetime(2026, 12, 30, 22, 20, tzinfo=UTC)),
        (CallPeriod.DAY, datetime(2026, 12, 30, 0, 0, tzinfo=UTC)),
        (CallPeriod.WEEK, datetime(2026, 12, 24, 23, 0, tzinfo=UTC)),
    ],
)
def test_now_falls_in_the_last_bar_of_each_window(period: CallPeriod, start: datetime) -> None:
    window = window_for(period, NOW)
    assert window.start == start
    assert (NOW - window.start) // window.step == window.bars - 1


def test_only_unavailable_and_failed_are_not_reached() -> None:
    reasons = ("completed", "cancelled", "declined", "not_answered", "unavailable", "failed")
    counts = [CallCount(0, CallType.ON_NET, r, None, n) for n, r in enumerate(reasons, 1)]
    found = totals(counts)
    assert (found.calls, found.answered, found.reached, found.not_reached) == (21, 1, 10, 11)


@pytest.mark.parametrize(
    ("calls", "missed", "state"),
    [
        (0, 0, HealthState.TOO_FEW),
        (9, 9, HealthState.TOO_FEW),
        (10, 4, HealthState.OK),
        (10, 5, HealthState.FAILING),
        (201, 100, HealthState.OK),
        (201, 101, HealthState.FAILING),
    ],
)
def test_the_banner_needs_ten_calls_and_half_of_them_missed(
    calls: int, missed: int, state: HealthState
) -> None:
    assert health(Totals(calls=calls, not_reached=missed)) is state


def test_a_window_needs_a_time_zone_for_the_lagos_week() -> None:
    with pytest.raises(ValueError, match="naive"):
        window_for(CallPeriod.WEEK, NOW.replace(tzinfo=None))
    assert window_for(CallPeriod.HOUR, NOW).step == timedelta(minutes=5)
