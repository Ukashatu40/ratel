"""The NOC's Calls page (ADR 0021): the figures, and the calls behind them. Read-only.

Call records are personal data (who called whom, and when): nothing here logs a number or a call.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from app.bss_money.domain.call_health import (
    NOT_REACHED,
    WATCH,
    CallPeriod,
    CallType,
    HealthState,
    Totals,
    Window,
    health,
    totals,
    window_for,
)
from app.bss_money.domain.voice import national_msisdn
from app.bss_money.repositories.ports import CallHealthScope, CallSearch, NetworkCallRow
from app.bss_money.services.desk_reads import decode_call_cursor, encode_call_cursor

PAGE = 50
TOP_CODES = 8


@dataclass(frozen=True)
class CodeCount:
    sip_code: int | None
    end_reason: str
    calls: int


@dataclass(frozen=True)
class CallSummary:
    window: Window
    totals: Totals
    bars: list[Totals]
    by_type: dict[CallType, Totals]
    codes: list[CodeCount]  # of the calls that did not get through, most frequent first
    state: HealthState
    recent: Totals
    last_record_at: datetime | None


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
        recent = totals(repo.counts(Window(now - WATCH, WATCH * 2, 1), now, prefixes))
        last = repo.last_received()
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
        codes=[CodeCount(code, reason, n) for (code, reason), n in ranked[:TOP_CODES]],
        state=health(recent),
        recent=recent,
        last_record_at=last,
    )


def calls(
    scope: CallHealthScope,
    period: CallPeriod,
    prefixes: tuple[str, ...],
    now: datetime,
    *,
    end_reasons: tuple[str, ...],
    call_type: CallType | None,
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
