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
from app.bss_money.domain.networks import Network

NOT_REACHED = ("unavailable", "failed")

# When the page shows its red banner. TODO(network lead): confirm both numbers (ADR 0021).
WATCH = timedelta(minutes=30)
ENOUGH_CALLS = 10  # fewer say nothing: two phones that are off would look like an outage
FAILING_PERCENT = 50


# The voice VM reports the calls going on every minute. Older than this, the page says it does not
# know, never the old number.
LIVE_STALE_AFTER = timedelta(minutes=3)
# The agent gives up on a call with no hang-up after six hours (its CALL_OPEN_MAX_SECONDS), so no
# call started earlier than this before a moment can still be going on then.
LONGEST_CALL = timedelta(hours=6, minutes=10)


class CallPeriod(StrEnum):
    HOUR = "hour"
    DAY = "day"
    WEEK = "week"


class CallType(StrEnum):
    ON_NET = "on_net"  # both numbers are Ratelplus's
    OUTGOING = "outgoing"  # from Ratelplus to another network
    INCOMING = "incoming"  # from another network to Ratelplus
    OTHER = "other"  # a short code, or neither number is known to be ours
    WRONG_NUMBER = "wrong_number"  # one of ours dialled it wrongly: it never left our network


class WrongNumber(StrEnum):
    """What is wrong with the number that was dialled."""

    NO_ZERO = "no_zero"  # 803 123 4567: whole, but for the 0 in front
    TOO_FEW_DIGITS = "too_few_digits"
    TOO_MANY_DIGITS = "too_many_digits"


# What each looks like, as the agent stores a called number: a whole one is 234 and ten digits, any
# other is kept as dialled. Only forms that cannot be a right number: a short code, a number
# abroad, a longer 0700 or 0800 number and anything with a letter or a sign in it are left alone.
WRONG_FORMS: dict[WrongNumber, str] = {
    WrongNumber.NO_ZERO: "^([789][0-9]|20)[0-9]{8}$",
    WrongNumber.TOO_FEW_DIGITS: (
        "^(0[1-9][0-9]{0,8}|[+]234[0-9]{0,9}|234[0-9]{4,9}|[1-9][0-9]{6,8})$"
    ),
    WrongNumber.TOO_MANY_DIGITS: "^(0(?!0|700|800)|[+]?234(?!700|800))[0-9]{11,}$",
}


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
    """How many calls share a bar, a type, a result, a code and a network."""

    bar: int
    type: CallType
    end_reason: str
    sip_code: int | None
    calls: int
    network: Network | None = None  # the other side's; None: the call joined no other network


@dataclass(frozen=True)
class Totals:
    calls: int = 0
    answered: int = 0
    not_reached: int = 0

    @property
    def reached(self) -> int:
        return self.calls - self.not_reached


@dataclass(frozen=True)
class MostAtOnce:
    """The most calls being talked on at the same moment. A call waiting for an answer is not
    counted, nor is one whose hang-up was never recorded."""

    bars: tuple[int, ...]
    by_type: dict[CallType, int]

    @property
    def period(self) -> int:
        return max(self.bars, default=0)


def live_is_stale(received_at: datetime | None, now: datetime) -> bool:
    return received_at is None or now - received_at > LIVE_STALE_AFTER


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
