"""The NOC's Calls page (ADR 0021): the figures, and the calls behind them. Read-only.

Call records are personal data (who called whom, and when): nothing here logs a number or a call.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from app.bss_money.domain.call_health import (
    NOT_REACHED,
    WATCH,
    CallPeriod,
    CallType,
    HealthState,
    MostAtOnce,
    Totals,
    Window,
    health,
    live_is_stale,
    totals,
    window_for,
)
from app.bss_money.domain.networks import Network
from app.bss_money.domain.voice import national_msisdn
from app.bss_money.repositories.ports import (
    CallHealthScope,
    CallSearch,
    LiveCallRow,
    NetworkCallRow,
)
from app.bss_money.services.desk_reads import decode_call_cursor, encode_call_cursor

PAGE = 50
TOP_CODES = 8
LIVE_SHOWN = 200


@dataclass(frozen=True)
class CodeCount:
    sip_code: int | None
    end_reason: str
    calls: int


@dataclass(frozen=True)
class NetworkTotals:
    """The calls between us and one other network, each way."""

    network: Network
    outgoing: Totals
    incoming: Totals


@dataclass(frozen=True)
class CallSummary:
    window: Window
    totals: Totals
    bars: list[Totals]
    by_type: dict[CallType, Totals]
    by_network: list[NetworkTotals]  # those with calls, the most calls first
    codes: list[CodeCount]  # of the calls that did not get through, most frequent first
    state: HealthState
    recent: Totals
    last_record_at: datetime | None
    most_at_once: MostAtOnce


@dataclass(frozen=True)
class CallPage:
    calls: list[NetworkCallRow]
    next_cursor: str | None


def summary(
    scope: CallHealthScope, period: CallPeriod, prefixes: tuple[str, ...], now: datetime
) -> CallSummary:
    window = window_for(period, now)
    with scope() as repo:
        counts = repo.counts(window, now, prefixes)
        latest = repo.counts(Window(now - WATCH, WATCH * 2, 1), now, prefixes)
        last = repo.last_received()
        fresh = not live_is_stale(repo.live_received(), now)
        most = repo.most_at_once(window, now, prefixes, with_live=fresh)
    # A customer's wrong number says nothing about the network, so it cannot raise the banner.
    recent = totals(c for c in latest if c.type is not CallType.WRONG_NUMBER)
    networks = [
        NetworkTotals(
            n,
            totals(c for c in counts if c.network is n and c.type is CallType.OUTGOING),
            totals(c for c in counts if c.network is n and c.type is CallType.INCOMING),
        )
        for n in Network
    ]
    codes: dict[tuple[int | None, str], int] = {}
    for c in counts:
        if c.end_reason in NOT_REACHED:
            key = (c.sip_code, c.end_reason)
            codes[key] = codes.get(key, 0) + c.calls
    ranked = sorted(codes.items(), key=lambda kv: (-kv[1], kv[0][0] or 0, kv[0][1]))
    return CallSummary(
        window=window,
        totals=totals(counts),
        bars=[totals(c for c in counts if c.bar == n) for n in range(window.bars)],
        by_type={t: totals(c for c in counts if c.type is t) for t in CallType},
        by_network=sorted(
            (n for n in networks if n.outgoing.calls + n.incoming.calls > 0),
            key=lambda n: -(n.outgoing.calls + n.incoming.calls),
        ),
        codes=[CodeCount(code, reason, n) for (code, reason), n in ranked[:TOP_CODES]],
        state=health(recent),
        recent=recent,
        last_record_at=last,
        most_at_once=most,
    )


@dataclass(frozen=True)
class NetworkLive:
    """The calls going on between us and one other network, each way."""

    network: Network
    outgoing: int
    incoming: int


@dataclass(frozen=True)
class LiveCalls:
    reported_at: datetime | None
    calls: int | None  # None: not known (the voice VM is silent)
    by_type: dict[CallType, int]
    by_network: list[NetworkLive]  # those with calls, the most calls first
    shown: list[LiveCallRow]


def live(scope: CallHealthScope, prefixes: tuple[str, ...], now: datetime) -> LiveCalls:
    """The calls going on now (ADR 0022). From a silent voice VM: unknown, never its last list."""
    with scope() as repo:
        reported = repo.live_received()
        if live_is_stale(reported, now):
            return LiveCalls(reported, None, {}, [], [])
        going = repo.live_calls(prefixes)
    by_type = {t: sum(1 for c in going if c.type is t) for t in CallType}
    each = Counter((c.network, c.type) for c in going)
    networks = [
        NetworkLive(n, each[n, CallType.OUTGOING], each[n, CallType.INCOMING])
        for n in Network
        if each[n, CallType.OUTGOING] + each[n, CallType.INCOMING] > 0
    ]
    networks.sort(key=lambda n: -(n.outgoing + n.incoming))
    return LiveCalls(reported, len(going), by_type, networks, going[:LIVE_SHOWN])


def calls(
    scope: CallHealthScope,
    period: CallPeriod,
    prefixes: tuple[str, ...],
    now: datetime,
    *,
    end_reasons: tuple[str, ...],
    call_type: CallType | None,
    network: Network | None,
    number: str | None,
    cursor: str | None,
) -> CallPage:
    """One page, newest first. A whole Nigerian number matches exactly, fewer digits match its end.
    Raises BadCursor."""
    before = None if cursor is None else decode_call_cursor(cursor)
    whole = None if number is None else national_msisdn(number)
    wanted = CallSearch(
        start=window_for(period, now).start,
        end=now,
        end_reasons=end_reasons,
        call_type=call_type,
        network=network,
        number=whole,
        number_end=number if whole is None else None,
    )
    with scope() as repo:
        rows = repo.calls(wanted, prefixes, before, PAGE + 1)
    page = rows[:PAGE]
    more = len(rows) > PAGE
    return CallPage(
        page, encode_call_cursor(page[-1].started_at, page[-1].call_id) if more else None
    )
