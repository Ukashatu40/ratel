"""Are calls going through? What the NOC's Calls page counts (ADR 0021). Pure: no I/O, no clock.

"Reached" means the network did its job: the other phone answered, refused, was busy, rang out, or
the caller gave up while it rang. "Not reached" is `unavailable` or `failed`. A phone that is off is
"not reached" too, so a few are normal; many at once are not.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from app.bss_money.domain.days import last_days

NOT_REACHED = ("unavailable", "failed")

# When the page shows its red banner. TODO(network lead): confirm both numbers (ADR 0021).
WATCH = timedelta(minutes=30)
ENOUGH_CALLS = 10  # fewer say nothing: two phones that are off would look like an outage
FAILING_PERCENT = 50


class CallPeriod(StrEnum):
    HOUR = "hour"
    DAY = "day"
    WEEK = "week"


class CallType(StrEnum):
    ON_NET = "on_net"  # both numbers are Ratelplus's
    OUTGOING = "outgoing"  # from Ratelplus to another network
    INCOMING = "incoming"  # from another network to Ratelplus
    OTHER = "other"  # a short code, or neither number is known to be ours


class HealthState(StrEnum):
    OK = "ok"
    FAILING = "failing"
    TOO_FEW = "too_few"


@dataclass(frozen=True)
class Window:
    """The period shown, cut into equal bars. It starts on a bar's edge, so every bar is whole
    except the last, which is still filling."""

    start: datetime
    step: timedelta
    bars: int


def window_for(period: CallPeriod, now: datetime) -> Window:
    if period is CallPeriod.HOUR:
        edge = now.replace(minute=now.minute - now.minute % 5, second=0, microsecond=0)
        return Window(edge - timedelta(minutes=55), timedelta(minutes=5), 12)
    if period is CallPeriod.DAY:
        edge = now.replace(minute=0, second=0, microsecond=0)
        return Window(edge - timedelta(hours=23), timedelta(hours=1), 24)
    return Window(last_days(now, 7)[0].start, timedelta(days=1), 7)  # Lagos days


@dataclass(frozen=True)
class CallCount:
    """How many calls share a bar, a type, a result and a code."""

    bar: int
    type: CallType
    end_reason: str
    sip_code: int | None
    calls: int


@dataclass(frozen=True)
class Totals:
    calls: int = 0
    answered: int = 0
    not_reached: int = 0

    @property
    def reached(self) -> int:
        return self.calls - self.not_reached


def totals(counts: Iterable[CallCount]) -> Totals:
    calls = answered = missed = 0
    for c in counts:
        calls += c.calls
        answered += c.calls if c.end_reason == "completed" else 0
        missed += c.calls if c.end_reason in NOT_REACHED else 0
    return Totals(calls, answered, missed)


def health(recent: Totals) -> HealthState:
    if recent.calls < ENOUGH_CALLS:
        return HealthState.TOO_FEW
    failing = recent.not_reached * 100 >= recent.calls * FAILING_PERCENT
    return HealthState.FAILING if failing else HealthState.OK
