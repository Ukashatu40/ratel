"""The Call records page (ADR 0023): its dates, its words for a route, what a call is rated at,
and the lines of its export. Pure: no I/O, no clock.

A call record says who called whom, and when: personal data. Nothing here is logged.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from app.bss_money.domain.call_health import CallType, WrongNumber
from app.bss_money.domain.days import LAGOS
from app.bss_money.domain.networks import Network
from app.bss_money.domain.voice import answered_seconds, call_cost

# One request reads at most this many days, and an export holds at most this many calls. Both
# keep a single request small; neither limits how far back the page can look.
MAX_DAYS = 92
DEFAULT_DAYS = 7
MAX_EXPORT_ROWS = 200_000

# The filter value for "no carrier": on-net calls, and calls from before the route was kept.
NO_ROUTE = "none"
ROUTE_NAME = re.compile(r"^[A-Za-z0-9]{1,12}$")
_ATTEMPT = re.compile(r"^([A-Za-z0-9]{1,12})(?:=([1-6][0-9]{2}))?$")


# No call record is older or newer than these, and dates near year 1 or 9999 have no UTC form.
EARLIEST, LATEST = date(2020, 1, 1), date(2100, 12, 31)


class BadRange(ValueError):
    """The dates are the wrong way round, more than MAX_DAYS apart, or not a day there are call
    records for."""


class TooManyRows(ValueError):
    """More calls than one export may hold: ask for fewer days."""


@dataclass(frozen=True)
class DateRange:
    """Whole days in Lagos, both included."""

    first: date
    last: date

    @property
    def start(self) -> datetime:  # UTC, included
        return datetime.combine(self.first, time.min, LAGOS).astimezone(UTC)

    @property
    def end(self) -> datetime:  # UTC, not included
        return datetime.combine(self.last + timedelta(days=1), time.min, LAGOS).astimezone(UTC)


def date_range(first: date | None, last: date | None, now: datetime) -> DateRange:
    """With nothing given: today and the six days before it. Raises BadRange."""
    if now.tzinfo is None:
        raise ValueError("naive datetime rejected: time must be timezone-aware")
    if any(day is not None and not EARLIEST <= day <= LATEST for day in (first, last)):
        raise BadRange
    if last is None:
        today = now.astimezone(LAGOS).date()
        last = today if first is None else first + timedelta(days=DEFAULT_DAYS - 1)
    if first is None:
        first = last - timedelta(days=DEFAULT_DAYS - 1)
    if first > last or (last - first).days >= MAX_DAYS:
        raise BadRange
    return DateRange(first, last)


@dataclass(frozen=True)
class Attempt:
    """One carrier a call was offered to, and that carrier's own final code once it gave one."""

    carrier: str
    code: int | None


def attempts(route_attempts: str | None) -> list[Attempt]:
    """`ICN=503,MKEL=200` in the order tried. Anything it cannot read is left out."""
    found = []
    for part in (route_attempts or "").split(","):
        m = _ATTEMPT.match(part)
        if m:
            found.append(Attempt(m[1], int(m[2]) if m[2] else None))
    return found


def carrier_code(route_attempts: str | None) -> int | None:
    """The last carrier's own code: what ended the call, as that carrier said it."""
    tried = attempts(route_attempts)
    return tried[-1].code if tried else None


@dataclass(frozen=True)
class Rated:
    seconds: int
    rate_kobo_per_min: int
    rated_kobo: int
    tariff_revision: int | None


def rate_call(
    *,
    answered_at: datetime | None,
    ended_at: datetime,
    caller_ours: bool,
    callee_ours: bool,
    free: bool,
    onnet_kobo_per_min: int,
    offnet_kobo_per_min: int,
    tariff_revision: int | None,
) -> Rated:
    """What a call costs under the rates given, by the charging job's own sum (`call_cost`).

    The caller pays. A call from another network, or to a free number, costs nothing here: rate 0
    and no tariff named.
    """
    seconds = answered_seconds(answered_at, ended_at)
    if not caller_ours or free:
        return Rated(seconds, 0, 0, None)
    rate = onnet_kobo_per_min if callee_ours else offnet_kobo_per_min
    cost = call_cost(seconds, rate, on_net=callee_ours)
    return Rated(seconds, rate, cost.cost_kobo, tariff_revision)


# The export. Times are Lagos time with the offset written out, so a reader cannot take them for
# UTC. Money is whole kobo. Empty: not known, or not there (a call nobody answered has no answer
# time; a call not yet rated has no cost).
EXPORT_COLUMNS = (
    "started_at",
    "answered_at",
    "ended_at",
    "from",
    "to",
    "direction",
    "route",
    "attempts",
    "result",
    "sip_code",
    "seconds",
    "rate_kobo_per_min",
    "rated_kobo",
    "tariff_revision",
    "charged_kobo",
    "call_id",
    "network",  # added 2027-01-02, last so that the others keep their places
)
ROW_COUNT_MARK = "#rows"  # the last line: this, then the number of calls above it


@dataclass(frozen=True)
class CallLine:
    """One call as the page and the export show it."""

    call_id: str
    from_msisdn: str
    to_msisdn: str
    type: CallType
    started_at: datetime
    answered_at: datetime | None
    ended_at: datetime
    end_reason: str
    sip_code: int | None
    route: str | None
    route_attempts: str | None
    seconds: int
    rate_kobo_per_min: int | None  # None: not rated yet
    rated_kobo: int | None
    tariff_revision: int | None
    charged_kobo: int | None  # None: the charging job has not handled it (charging is off)
    network: Network | None  # who the other side's number was given to; None: no other network
    wrong_number: WrongNumber | None = None  # not in the export: `direction` says wrong_number


def lagos_text(at: datetime | None) -> str:
    """2026-12-31T12:45:07+01:00, or nothing."""
    return "" if at is None else at.astimezone(LAGOS).isoformat(timespec="seconds")


def safe_cell(value: object) -> str:
    """Text a spreadsheet will not run. A Call-ID is whatever a phone sent, and a cell that starts
    with =, +, - or @ is a formula to Excel: such a cell gets a leading apostrophe."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def export_row(call: CallLine) -> list[str]:
    cells: list[object] = [
        lagos_text(call.started_at),
        lagos_text(call.answered_at),
        lagos_text(call.ended_at),
        call.from_msisdn,
        call.to_msisdn,
        call.type.value,
        call.route,
        call.route_attempts,
        call.end_reason,
        call.sip_code,
        call.seconds,
        call.rate_kobo_per_min,
        call.rated_kobo,
        call.tariff_revision,
        call.charged_kobo,
        call.call_id,
        call.network,
    ]
    return [safe_cell(c) for c in cells]
