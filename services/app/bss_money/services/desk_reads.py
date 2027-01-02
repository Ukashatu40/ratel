"""What RatelDesk's money screens show: a line's wallet, the ledger, usage, totals, the front page.

Read-only. The ledger is append-only and nothing here changes it.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from app.bss_lines.domain.state_machine import LineState
from app.bss_lines.repositories.desk_ports import AttentionRow, DeskReadRepository
from app.bss_lines.services.desk_reads import KYC_STATUSES, offset_of, with_all  # noqa: F401
from app.bss_money.domain.days import last_days
from app.bss_money.repositories.ports import (
    AllowanceRow,
    LedgerRow,
    LineCallRow,
    LineUsageRow,
    MoneyReadRepository,
)

ATTENTION_LIMIT = 20
USAGE_PAGE = 500
CALL_PAGE = 500


@dataclass(frozen=True)
class LedgerPage:
    entries: list[LedgerRow]
    total: int
    counts: dict[str, int]


@dataclass(frozen=True)
class DayMoney:
    date: str
    in_kobo: int
    out_kobo: int


@dataclass(frozen=True)
class WalletSummary:
    total_balance_kobo: int
    wallets_with_balance: int
    entries_today: int
    daily: list[DayMoney]


@dataclass(frozen=True)
class DayTopups:
    date: str
    amount_kobo: int


@dataclass(frozen=True)
class Dashboard:
    line_counts: dict[str, int]
    kyc_pending: int
    topups_today_kobo: int
    topups_yesterday_kobo: int
    topups_last_7_days: list[DayTopups]
    attention: list[AttentionRow]


@dataclass(frozen=True)
class UsagePage:
    records: list[LineUsageRow]
    next_cursor: str | None


@dataclass(frozen=True)
class CallsPage:
    records: list[LineCallRow]
    next_cursor: str | None


class BadCursor(ValueError):
    """The cursor is not one this service gave out."""


def ledger(
    money: MoneyReadRepository, *, line_id: int | None, kind: str | None, page: int, page_size: int
) -> LedgerPage:
    rows, total = money.ledger_page(
        line_id=line_id, kind=kind, offset=offset_of(page, page_size), limit=page_size
    )
    found = money.ledger_kind_counts(line_id)
    return LedgerPage(rows, total, {"all": sum(found.values()), **found})


def wallet_summary(money: MoneyReadRepository, now: datetime) -> WalletSummary:
    days = last_days(now, 7)
    daily = []
    for day in days:
        moved = money.moved_between(day.start, day.end)
        daily.append(DayMoney(day.label, moved.in_kobo, moved.out_kobo))
    total, holding = money.wallet_totals()
    today = money.moved_between(days[-1].start, days[-1].end)
    return WalletSummary(total, holding, today.entries, daily)


def dashboard(lines: DeskReadRepository, money: MoneyReadRepository, now: datetime) -> Dashboard:
    days = last_days(now, 7)
    topups = [DayTopups(d.label, money.topped_up_between(d.start, d.end)) for d in days]
    waiting = lines.attention(ATTENTION_LIMIT)
    waiting.sort(key=lambda item: item.since)
    return Dashboard(
        line_counts=with_all(lines.line_state_counts(), [s.value for s in LineState]),
        kyc_pending=lines.kyc_pending_count(),
        topups_today_kobo=topups[-1].amount_kobo,
        topups_yesterday_kobo=topups[-2].amount_kobo,
        topups_last_7_days=topups,
        attention=waiting[:ATTENTION_LIMIT],
    )


def _decode(cursor: str) -> datetime:
    try:
        return datetime.fromtimestamp(int(cursor), tz=UTC)
    except (ValueError, OverflowError, OSError):
        raise BadCursor from None


@dataclass(frozen=True)
class LineAllowance:
    """A line's data as the rating job sees it, from its allowance buckets.

    The totals count the buckets valid now (started, not yet ended), as the rating job uses them,
    including ones already used up. `valid_to` is the latest end among them. `last_ended` is the
    latest end of a bucket that has ended, for a line with nothing valid now ("ended 26 Nov").
    `buckets` are the ones valid now or still to come, soonest end first.
    """

    data_bytes_total: int
    data_bytes_used: int
    valid_to: datetime | None
    last_ended: datetime | None
    buckets: list[AllowanceRow]

    @property
    def data_bytes_left(self) -> int:
        return self.data_bytes_total - self.data_bytes_used


def line_allowance(rows: list[AllowanceRow], now: datetime) -> LineAllowance:
    current = [r for r in rows if r.bucket.is_valid_at(now)]
    ended = [r.bucket.valid_to for r in rows if r.bucket.valid_to <= now]
    return LineAllowance(
        data_bytes_total=sum(r.bucket.data_bytes_total for r in current),
        data_bytes_used=sum(r.bucket.data_bytes_used for r in current),
        valid_to=max((r.bucket.valid_to for r in current), default=None),
        last_ended=max(ended, default=None),
        buckets=[r for r in rows if r.bucket.valid_to > now],
    )


def line_usage(
    money: MoneyReadRepository,
    imsi: str,
    *,
    start: datetime,
    end: datetime,
    cursor: str | None,
) -> UsagePage:
    """A line's usage records, newest first. The cursor is the last `period_start` given out."""
    before = None if cursor is None else _decode(cursor)
    rows = money.line_usage(imsi, start=start, end=end, before=before, limit=USAGE_PAGE + 1)
    more = len(rows) > USAGE_PAGE
    page = rows[:USAGE_PAGE]
    next_cursor = str(int(page[-1].period_start.timestamp())) if more else None
    return UsagePage(page, next_cursor)


def encode_call_cursor(started_at: datetime, call_id: str) -> str:
    return f"{int(started_at.timestamp())}:{call_id}"


def decode_call_cursor(cursor: str) -> tuple[datetime, str]:
    """`<epoch>:<call_id>`: the last call given out. A call id may hold a colon; an epoch never."""
    epoch, separator, call_id = cursor.partition(":")
    if not separator or not call_id:
        raise BadCursor
    return _decode(epoch), call_id


def line_calls(
    money: MoneyReadRepository,
    msisdn: str,
    *,
    start: datetime,
    end: datetime,
    cursor: str | None,
    prefixes: tuple[str, ...],
) -> CallsPage:
    """A line's calls, made or received, newest first. The cursor is the last call given out."""
    before = None if cursor is None else decode_call_cursor(cursor)
    rows = money.line_calls(
        msisdn, start=start, end=end, before=before, limit=CALL_PAGE + 1, prefixes=prefixes
    )
    page = rows[:CALL_PAGE]
    more = len(rows) > CALL_PAGE
    next_cursor = encode_call_cursor(page[-1].started_at, page[-1].call_id) if more else None
    return CallsPage(page, next_cursor)
