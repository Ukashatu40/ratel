"""RatelDesk's money screens (contract `bss_get_line_wallet`, `bss_list_ledger`,
`bss_wallet_summary`, `bss_get_line_usage`, `bss_dashboard`). Read-only.

Every route needs a signed-in staff member (`bss_lines/api/deps.py`). Money is whole kobo. Nothing
here writes: the ledger is appended to by the system only, and a correction is a new entry.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel

from app.bss_lines.api.deps import now_utc, require
from app.bss_lines.api.desk_reads import LineCountsOut
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_money.domain.call_health import WrongNumber
from app.bss_money.domain.networks import Network
from app.bss_money.domain.prepaid import parse_number_prefixes
from app.bss_money.repositories.ports import (
    DeskReadScope,
    LedgerRow,
    LineCallRow,
    LineUsageRow,
    ReceiptRow,
)
from app.bss_money.services import desk_reads
from app.meter_api.repositories.sql import MAX_TIMESTAMP_EPOCH
from common.errors import ApiError
from common.timeutil import from_epoch, to_epoch

router = APIRouter(prefix="/v1")

LineReader = Annotated[StaffRecord, Depends(require(Permission.READ_LINES))]
# Who called whom is personal data, under the customer records' own permission.
CustomerReader = Annotated[StaffRecord, Depends(require(Permission.READ_CUSTOMERS))]
FinanceReader = Annotated[StaffRecord, Depends(require(Permission.READ_FINANCE))]
LineId = Annotated[int, Path(ge=1)]
PageNumber = Annotated[int, Query(ge=1)]
# TODO(contract): the largest page RatelDesk needs. 200 is a placeholder.
PageSize = Annotated[int, Query(ge=1, le=200)]
Epoch = Annotated[int, Query(ge=0)]


class LineWalletOut(BaseModel):
    line_id: int
    balance_kobo: int
    ledger_sum_kobo: int


class ReceiptOut(BaseModel):
    reference: str
    kind: str
    channel: str
    created_at: int
    amount_kobo: int
    vat_kobo: int
    balance_before_kobo: int
    balance_after_kobo: int
    offer_name: str | None
    source_kind: str | None
    data_bytes: int | None
    valid_from: int | None
    valid_to: int | None
    status: str


class ReceiptPageOut(BaseModel):
    records: list[ReceiptOut]
    next_before: int | None


class LedgerEntryOut(BaseModel):
    entry_id: int
    line_id: int
    msisdn: str
    amount_kobo: int
    kind: str
    reference: str
    created_at: int


class LedgerPageOut(BaseModel):
    entries: list[LedgerEntryOut]
    total: int
    counts: dict[str, int]


class DailyMoneyOut(BaseModel):
    date: str
    in_kobo: int
    out_kobo: int


class WalletSummaryOut(BaseModel):
    total_balance_kobo: int
    wallets_with_balance: int
    entries_today: int
    daily: list[DailyMoneyOut]


class AllowanceBucketOut(BaseModel):
    bucket_id: int
    source_kind: str
    name: str | None
    data_bytes_total: int
    data_bytes_used: int
    valid_from: int
    valid_to: int


class LineAllowanceOut(BaseModel):
    line_id: int
    data_bytes_total: int
    data_bytes_used: int
    data_bytes_left: int
    valid_to: int | None
    last_ended_at: int | None
    buckets: list[AllowanceBucketOut]


class LineUsageRecordOut(BaseModel):
    period_start: int
    period_end: int
    bytes_up: int
    bytes_down: int
    rated: bool


class LineUsageListOut(BaseModel):
    records: list[LineUsageRecordOut]
    next_cursor: str | None


class LineCallOut(BaseModel):
    call_id: str
    from_msisdn: str
    to_msisdn: str
    started_at: int
    answered_at: int | None
    ended_at: int
    end_reason: str
    network: Network | None
    wrong_number: WrongNumber | None


class LineCallListOut(BaseModel):
    records: list[LineCallOut]
    next_cursor: str | None


class AttentionItemOut(BaseModel):
    issue: str
    customer_id: int
    line_id: int | None
    customer_name: str
    msisdn: str | None
    since: int


class TopupDayOut(BaseModel):
    date: str
    amount_kobo: int


class DashboardOut(BaseModel):
    line_counts: LineCountsOut
    kyc_pending: int
    topups_today_kobo: int
    topups_yesterday_kobo: int
    topups_last_7_days: list[TopupDayOut]
    attention: list[AttentionItemOut]


def _scope(request: Request) -> DeskReadScope:
    scope: DeskReadScope = request.app.state.desk_read_scope
    return scope


def _no_such_line() -> ApiError:
    return ApiError(404, "not_found", "No such line.")


def _entry(row: LedgerRow) -> LedgerEntryOut:
    return LedgerEntryOut(
        entry_id=row.entry_id,
        line_id=row.line_id,
        msisdn=row.msisdn,
        amount_kobo=row.amount_kobo,
        kind=row.kind,
        reference=row.reference,
        created_at=to_epoch(row.created_at),
    )


def _usage(row: LineUsageRow) -> LineUsageRecordOut:
    return LineUsageRecordOut(
        period_start=to_epoch(row.period_start),
        period_end=to_epoch(row.period_end),
        bytes_up=row.bytes_up,
        bytes_down=row.bytes_down,
        rated=row.rated,
    )


@router.get("/lines/{line_id}/wallet", response_model=LineWalletOut)
def get_line_wallet(request: Request, line_id: LineId, _staff: FinanceReader) -> LineWalletOut:
    with _scope(request)() as reads:
        if reads.money.line_imsi(line_id) is None:
            raise _no_such_line()
        balance, ledger_sum = reads.money.wallet_figures(line_id)
    return LineWalletOut(line_id=line_id, balance_kobo=balance, ledger_sum_kobo=ledger_sum)


def _receipt(row: ReceiptRow, now: datetime) -> ReceiptOut:
    status = "Charged" if row.kind == "purchase" else "Credited"
    if row.kind == "welcome" and row.data_bytes and row.valid_from is None:
        status = "Waiting for connection"
    if row.valid_to is not None and row.valid_from is not None:
        if now >= row.valid_to:
            status = "Data expired"
        elif now < row.valid_from:
            status = "Scheduled"
        elif row.used_bytes == row.data_bytes:
            status = "Data used up"
        else:
            status = "Active"
    return ReceiptOut(
        reference=f"RD-{row.entry_id}",
        kind=row.kind,
        channel=row.channel,
        created_at=to_epoch(row.created_at),
        amount_kobo=row.amount_kobo,
        vat_kobo=row.vat_kobo,
        balance_before_kobo=row.balance_after_kobo - row.amount_kobo,
        balance_after_kobo=row.balance_after_kobo,
        offer_name=row.offer_name,
        source_kind=row.source_kind,
        data_bytes=row.data_bytes,
        valid_from=to_epoch(row.valid_from) if row.valid_from is not None else None,
        valid_to=to_epoch(row.valid_to) if row.valid_to is not None else None,
        status=status,
    )


@router.get("/lines/{line_id}/receipts", response_model=ReceiptPageOut)
def get_receipts(
    request: Request,
    line_id: LineId,
    _staff: FinanceReader,
    kind: Literal["all", "top_up", "purchase", "renewal", "welcome"] = "all",
    start: Annotated[int | None, Query(ge=0, le=MAX_TIMESTAMP_EPOCH)] = None,
    end: Annotated[int | None, Query(ge=0, le=MAX_TIMESTAMP_EPOCH)] = None,
    q: Annotated[str, Query(max_length=80)] = "",
    before: Annotated[int | None, Query(ge=1, le=2**63 - 1)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
) -> ReceiptPageOut:
    if start is not None and end is not None and start >= end:
        raise ApiError(422, "validation_error", "Start must precede end.")
    with _scope(request)() as reads:
        if reads.money.line_imsi(line_id) is None:
            raise _no_such_line()
        rows = reads.money.receipts(
            line_id,
            kind=kind,
            start=from_epoch(start) if start is not None else None,
            end=from_epoch(end) if end is not None else None,
            search=q.strip(),
            before=before,
            limit=limit + 1,
        )
    now = now_utc(request)
    return ReceiptPageOut(
        records=[_receipt(row, now) for row in rows[:limit]],
        next_before=rows[limit - 1].entry_id if len(rows) > limit else None,
    )


@router.get("/lines/{line_id}/allowance", response_model=LineAllowanceOut)
def get_line_allowance(
    request: Request,
    line_id: LineId,
    _staff: LineReader,
) -> LineAllowanceOut:
    now = now_utc(request)
    with _scope(request)() as reads:
        if reads.money.line_imsi(line_id) is None:
            raise _no_such_line()
        allowance = desk_reads.line_allowance(reads.money.line_allowance(line_id), now)
    return LineAllowanceOut(
        line_id=line_id,
        data_bytes_total=allowance.data_bytes_total,
        data_bytes_used=allowance.data_bytes_used,
        data_bytes_left=allowance.data_bytes_left,
        valid_to=None if allowance.valid_to is None else to_epoch(allowance.valid_to),
        last_ended_at=None if allowance.last_ended is None else to_epoch(allowance.last_ended),
        buckets=[
            AllowanceBucketOut(
                bucket_id=r.bucket.bucket_id,
                source_kind=r.bucket.source_kind.value,
                name=r.name,
                data_bytes_total=r.bucket.data_bytes_total,
                data_bytes_used=r.bucket.data_bytes_used,
                valid_from=to_epoch(r.bucket.valid_from),
                valid_to=to_epoch(r.bucket.valid_to),
            )
            for r in allowance.buckets
        ],
    )


@router.get("/lines/{line_id}/usage", response_model=LineUsageListOut)
def get_line_usage(
    request: Request,
    line_id: LineId,
    _staff: LineReader,
    from_: Annotated[Epoch, Query(alias="from")],
    to: Epoch,
    cursor: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
) -> LineUsageListOut:
    with _scope(request)() as reads:
        imsi = reads.money.line_imsi(line_id)
        if imsi is None:
            raise _no_such_line()
        try:
            page = desk_reads.line_usage(
                reads.money,
                imsi,
                start=from_epoch(min(from_, MAX_TIMESTAMP_EPOCH)),
                end=from_epoch(min(to, MAX_TIMESTAMP_EPOCH)),
                cursor=cursor,
            )
        except desk_reads.BadCursor:
            raise ApiError(422, "validation_error", "Invalid request. Fields: cursor") from None
    return LineUsageListOut(records=[_usage(r) for r in page.records], next_cursor=page.next_cursor)


def _call(row: LineCallRow) -> LineCallOut:
    return LineCallOut(
        call_id=row.call_id,
        from_msisdn=row.from_msisdn,
        to_msisdn=row.to_msisdn,
        started_at=to_epoch(row.started_at),
        answered_at=None if row.answered_at is None else to_epoch(row.answered_at),
        ended_at=to_epoch(row.ended_at),
        end_reason=row.end_reason,
        network=row.network,
        wrong_number=row.wrong_number,
    )


@router.get("/lines/{line_id}/calls", response_model=LineCallListOut)
def get_line_calls(
    request: Request,
    line_id: LineId,
    _staff: CustomerReader,
    from_: Annotated[Epoch, Query(alias="from")],
    to: Epoch,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> LineCallListOut:
    """The calls the line's number made or received (`meter_get_calls` filtered by that number).

    Call records are personal data: the same staff permission as the customer records, and nothing
    here is logged.
    """
    with _scope(request)() as reads:
        msisdn = reads.money.line_msisdn(line_id)
        if msisdn is None:
            raise _no_such_line()
        try:
            page = desk_reads.line_calls(
                reads.money,
                msisdn,
                start=from_epoch(min(from_, MAX_TIMESTAMP_EPOCH)),
                end=from_epoch(min(to, MAX_TIMESTAMP_EPOCH)),
                cursor=cursor,
                prefixes=parse_number_prefixes(request.app.state.settings.ratel_number_prefixes),
            )
        except desk_reads.BadCursor:
            raise ApiError(422, "validation_error", "Invalid request. Fields: cursor") from None
    return LineCallListOut(records=[_call(r) for r in page.records], next_cursor=page.next_cursor)


@router.get("/ledger", response_model=LedgerPageOut)
def list_ledger(
    request: Request,
    _staff: FinanceReader,
    kind: Annotated[str | None, Query(min_length=1, max_length=30)] = None,
    line_id: Annotated[int | None, Query(ge=1)] = None,
    page: PageNumber = 1,
    page_size: PageSize = 25,
) -> LedgerPageOut:
    with _scope(request)() as reads:
        found = desk_reads.ledger(
            reads.money, line_id=line_id, kind=kind, page=page, page_size=page_size
        )
    return LedgerPageOut(
        entries=[_entry(e) for e in found.entries], total=found.total, counts=found.counts
    )


@router.get("/wallet/summary", response_model=WalletSummaryOut)
def get_wallet_summary(request: Request, _staff: FinanceReader) -> WalletSummaryOut:
    with _scope(request)() as reads:
        found = desk_reads.wallet_summary(reads.money, now_utc(request))
    return WalletSummaryOut(
        total_balance_kobo=found.total_balance_kobo,
        wallets_with_balance=found.wallets_with_balance,
        entries_today=found.entries_today,
        daily=[DailyMoneyOut(**vars(d)) for d in found.daily],
    )


@router.get("/dashboard", response_model=DashboardOut)
def get_dashboard(request: Request, _staff: FinanceReader) -> DashboardOut:
    with _scope(request)() as reads:
        found = desk_reads.dashboard(reads.lines, reads.money, now_utc(request))
    return DashboardOut(
        line_counts=LineCountsOut(**found.line_counts),
        kyc_pending=found.kyc_pending,
        topups_today_kobo=found.topups_today_kobo,
        topups_yesterday_kobo=found.topups_yesterday_kobo,
        topups_last_7_days=[TopupDayOut(**vars(d)) for d in found.topups_last_7_days],
        attention=[
            AttentionItemOut(
                issue=a.issue,
                customer_id=a.customer_id,
                line_id=a.line_id,
                customer_name=a.customer_name,
                msisdn=a.msisdn,
                since=to_epoch(a.since),
            )
            for a in found.attention
        ],
    )
