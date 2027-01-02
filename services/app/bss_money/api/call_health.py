"""The NOC's Calls page (ADR 0021): `bss_get_network_calls_summary` and `bss_list_network_calls`;
and the calls going on now (ADR 0022): `bss_get_live_calls`.

For staff whose role holds `read_calls` (admins, network operations). Read-only, the last 7 days at
most, 50 calls a page and no export: call records say who called whom. Nothing here is logged.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.bss_lines.api.deps import now_utc, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_money.domain.call_health import (
    WATCH,
    CallPeriod,
    CallType,
    HealthState,
    Totals,
    WrongNumber,
)
from app.bss_money.domain.networks import Network
from app.bss_money.domain.prepaid import parse_number_prefixes
from app.bss_money.repositories.ports import NetworkCallRow
from app.bss_money.services import call_health
from app.bss_money.services.desk_reads import BadCursor
from common.errors import ApiError
from common.timeutil import to_epoch

router = APIRouter(prefix="/v1/network")

CallReader = Annotated[StaffRecord, Depends(require(Permission.READ_CALLS))]
EndReason = Literal["completed", "cancelled", "declined", "not_answered", "unavailable", "failed"]


class TotalsOut(BaseModel):
    calls: int
    answered: int
    reached: int
    not_reached: int


class BarOut(BaseModel):
    start: int
    reached: int
    not_reached: int
    most_at_once: int


class TypeOut(TotalsOut):
    type: CallType
    most_at_once: int


class NetworkOut(BaseModel):
    network: Network
    outgoing: TotalsOut
    incoming: TotalsOut


class CodeOut(BaseModel):
    sip_code: int | None
    end_reason: str
    calls: int


class HealthOut(BaseModel):
    state: HealthState
    minutes: int
    calls: int
    not_reached: int


class SummaryOut(BaseModel):
    generated_at: int
    period: CallPeriod
    start: int
    totals: TotalsOut
    bars: list[BarOut]
    by_type: list[TypeOut]
    by_network: list[NetworkOut]
    codes: list[CodeOut]
    health: HealthOut
    last_record_at: int | None
    most_at_once: int


class CallOut(BaseModel):
    call_id: str
    from_msisdn: str
    to_msisdn: str
    type: CallType
    started_at: int
    answered_at: int | None
    ended_at: int
    end_reason: str
    sip_code: int | None
    network: Network | None
    wrong_number: WrongNumber | None


class LiveCallOut(BaseModel):
    call_id: str
    from_msisdn: str
    to_msisdn: str
    type: CallType
    started_at: int
    answered_at: int
    network: Network | None


class LiveTypeOut(BaseModel):
    type: CallType
    calls: int


class LiveNetworkOut(BaseModel):
    network: Network
    outgoing: int
    incoming: int


class LiveOut(BaseModel):
    generated_at: int
    reported_at: int | None
    calls: int | None
    by_type: list[LiveTypeOut]
    by_network: list[LiveNetworkOut]
    records: list[LiveCallOut]


class CallsOut(BaseModel):
    records: list[CallOut]
    next_cursor: str | None


def _totals(t: Totals) -> dict[str, int]:
    return {
        "calls": t.calls,
        "answered": t.answered,
        "reached": t.reached,
        "not_reached": t.not_reached,
    }


def _prefixes(request: Request) -> tuple[str, ...]:
    return parse_number_prefixes(request.app.state.settings.ratel_number_prefixes)


@router.get("/calls/summary", response_model=SummaryOut)
def get_summary(
    request: Request, _staff: CallReader, period: CallPeriod = CallPeriod.HOUR
) -> SummaryOut:
    now = now_utc(request)
    found = call_health.summary(
        request.app.state.call_health_scope, period, _prefixes(request), now
    )
    return SummaryOut(
        generated_at=to_epoch(now),
        period=period,
        start=to_epoch(found.window.start),
        totals=TotalsOut(**_totals(found.totals)),
        bars=[
            BarOut(
                start=to_epoch(found.window.start + n * found.window.step),
                reached=bar.reached,
                not_reached=bar.not_reached,
                most_at_once=found.most_at_once.bars[n],
            )
            for n, bar in enumerate(found.bars)
        ],
        by_type=[
            TypeOut(type=t, most_at_once=found.most_at_once.by_type[t], **_totals(v))
            for t, v in found.by_type.items()
        ],
        by_network=[
            NetworkOut(
                network=n.network,
                outgoing=TotalsOut(**_totals(n.outgoing)),
                incoming=TotalsOut(**_totals(n.incoming)),
            )
            for n in found.by_network
        ],
        codes=[CodeOut(**vars(c)) for c in found.codes],
        health=HealthOut(
            state=found.state,
            minutes=int(WATCH.total_seconds() // 60),
            calls=found.recent.calls,
            not_reached=found.recent.not_reached,
        ),
        last_record_at=None if found.last_record_at is None else to_epoch(found.last_record_at),
        most_at_once=found.most_at_once.period,
    )


@router.get("/calls/live", response_model=LiveOut)
def get_live(request: Request, _staff: CallReader) -> LiveOut:
    now = now_utc(request)
    found = call_health.live(request.app.state.call_health_scope, _prefixes(request), now)
    return LiveOut(
        generated_at=to_epoch(now),
        reported_at=None if found.reported_at is None else to_epoch(found.reported_at),
        calls=found.calls,
        by_type=[LiveTypeOut(type=t, calls=n) for t, n in found.by_type.items()],
        by_network=[LiveNetworkOut(**vars(n)) for n in found.by_network],
        records=[
            LiveCallOut(
                call_id=c.call_id,
                from_msisdn=c.from_msisdn,
                to_msisdn=c.to_msisdn,
                type=c.type,
                started_at=to_epoch(c.started_at),
                answered_at=to_epoch(c.answered_at),
                network=c.network,
            )
            for c in found.shown
        ],
    )


def _call(row: NetworkCallRow) -> CallOut:
    return CallOut(
        call_id=row.call_id,
        from_msisdn=row.from_msisdn,
        to_msisdn=row.to_msisdn,
        type=row.type,
        started_at=to_epoch(row.started_at),
        answered_at=None if row.answered_at is None else to_epoch(row.answered_at),
        ended_at=to_epoch(row.ended_at),
        end_reason=row.end_reason,
        sip_code=row.sip_code,
        network=row.network,
        wrong_number=row.wrong_number,
    )


@router.get("/calls", response_model=CallsOut)
def list_calls(
    request: Request,
    _staff: CallReader,
    period: CallPeriod = CallPeriod.HOUR,
    end_reason: Annotated[list[EndReason] | None, Query(max_length=6)] = None,
    call_type: Annotated[CallType | None, Query(alias="type")] = None,
    network: Network | None = None,
    number: Annotated[str | None, Query(pattern=r"^[0-9]{4,15}$")] = None,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> CallsOut:
    try:
        page = call_health.calls(
            request.app.state.call_health_scope,
            period,
            _prefixes(request),
            now_utc(request),
            end_reasons=tuple(end_reason or ()),
            call_type=call_type,
            network=network,
            number=number,
            cursor=cursor,
        )
    except BadCursor:
        raise ApiError(422, "validation_error", "Invalid request. Fields: cursor") from None
    return CallsOut(records=[_call(r) for r in page.calls], next_cursor=page.next_cursor)
