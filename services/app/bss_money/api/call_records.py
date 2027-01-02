"""The Call records page (ADR 0023): `bss_list_call_records`, `bss_get_call_records_summary` and
`bss_export_call_records`.

Every finished call with its carrier, what it is rated at and what was charged, over whole Lagos
days. Reading needs `read_calls` (admins, network operations, auditors). The export needs
`export_calls`, which only the auditor role holds, and a reason: each one is in the audit log with
it. Call records say who called whom: nothing here is logged but that line.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.bss_lines.api.deps import now_utc, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_money.domain.call_health import CallType, WrongNumber
from app.bss_money.domain.call_records import (
    MAX_DAYS,
    MAX_EXPORT_ROWS,
    BadRange,
    CallLine,
    DateRange,
    TooManyRows,
    attempts,
    date_range,
)
from app.bss_money.domain.catalogue import REASON_MAX_LENGTH
from app.bss_money.domain.networks import Network
from app.bss_money.domain.prepaid import parse_number_prefixes
from app.bss_money.services import call_records
from app.bss_money.services.call_records import Export, Filters, RouteSummary
from app.bss_money.services.desk_reads import BadCursor
from common.errors import ApiError
from common.timeutil import to_epoch

router = APIRouter(prefix="/v1/network")

CallReader = Annotated[StaffRecord, Depends(require(Permission.READ_CALLS))]
CallExporter = Annotated[StaffRecord, Depends(require(Permission.EXPORT_CALLS))]
EndReason = Literal["completed", "cancelled", "declined", "not_answered", "unavailable", "failed"]
_CHUNK = 64 * 1024


class AttemptOut(BaseModel):
    carrier: str
    sip_code: int | None


class CallRecordOut(BaseModel):
    call_id: str
    from_msisdn: str
    to_msisdn: str
    type: CallType
    started_at: int
    answered_at: int | None
    ended_at: int
    end_reason: str
    sip_code: int | None
    route: str | None
    attempts: list[AttemptOut]
    seconds: int
    rate_kobo_per_min: int | None
    rated_kobo: int | None
    tariff_revision: int | None
    charged_kobo: int | None
    network: Network | None
    wrong_number: WrongNumber | None


class CallRecordsOut(BaseModel):
    records: list[CallRecordOut]
    next_cursor: str | None


class OutcomeOut(BaseModel):
    carrier_code: int | None
    sip_code: int | None
    end_reason: str
    calls: int


class RouteTotalsOut(BaseModel):
    calls: int
    answered: int
    seconds: int
    rated_kobo: int
    unrated: int


class RouteOut(RouteTotalsOut):
    route: str | None
    outcomes: list[OutcomeOut]


class CallRecordsSummaryOut(BaseModel):
    generated_at: int
    first_day: date
    last_day: date
    totals: RouteTotalsOut
    routes: list[RouteOut]


class ExportIn(BaseModel):
    """The days and filters of `bss_list_call_records`, and why the file is wanted."""

    model_config = ConfigDict(extra="forbid")

    first_day: date | None = None
    last_day: date | None = None
    end_reason: list[EndReason] = Field(default_factory=list, max_length=6)
    type: CallType | None = None
    network: Network | None = None
    route: str | None = Field(default=None, pattern=r"^[A-Za-z0-9]{1,12}$")
    number: str | None = Field(default=None, pattern=r"^[0-9]{4,15}$")
    prefix: str | None = Field(default=None, pattern=r"^(0|234)[0-9]{1,10}$")
    reason: str = Field(min_length=3, max_length=REASON_MAX_LENGTH, pattern=r"\S")


def _prefixes(request: Request) -> tuple[str, ...]:
    return parse_number_prefixes(request.app.state.settings.ratel_number_prefixes)


def _checked(
    request: Request,
    first_day: date | None,
    last_day: date | None,
    filters: Filters,
) -> tuple[DateRange, Filters]:
    if filters.number is not None and filters.prefix is not None:
        raise ApiError(422, "validation_error", "Invalid request. Fields: number, prefix")
    try:
        days = date_range(first_day, last_day, now_utc(request))
    except BadRange:
        raise ApiError(
            422,
            "validation_error",
            f"Invalid request. Fields: first_day, last_day (at most {MAX_DAYS} days)",
        ) from None
    return days, filters


def _wanted(
    request: Request,
    first_day: date | None = None,
    last_day: date | None = None,
    end_reason: Annotated[list[EndReason] | None, Query(max_length=6)] = None,
    call_type: Annotated[CallType | None, Query(alias="type")] = None,
    network: Network | None = None,
    route: Annotated[str | None, Query(pattern=r"^[A-Za-z0-9]{1,12}$")] = None,
    number: Annotated[str | None, Query(pattern=r"^[0-9]{4,15}$")] = None,
    prefix: Annotated[str | None, Query(pattern=r"^(0|234)[0-9]{1,10}$")] = None,
) -> tuple[DateRange, Filters]:
    """The days and filters of the two reads. `route=none`: calls with no carrier."""
    filters = Filters(
        end_reasons=tuple(end_reason or ()),
        call_type=call_type,
        network=network,
        route=route,
        number=number,
        prefix=prefix,
    )
    return _checked(request, first_day, last_day, filters)


Wanted = Annotated[tuple[DateRange, Filters], Depends(_wanted)]


def _record(call: CallLine) -> CallRecordOut:
    return CallRecordOut(
        call_id=call.call_id,
        from_msisdn=call.from_msisdn,
        to_msisdn=call.to_msisdn,
        type=call.type,
        started_at=to_epoch(call.started_at),
        answered_at=None if call.answered_at is None else to_epoch(call.answered_at),
        ended_at=to_epoch(call.ended_at),
        end_reason=call.end_reason,
        sip_code=call.sip_code,
        route=call.route,
        attempts=[
            AttemptOut(carrier=a.carrier, sip_code=a.code) for a in attempts(call.route_attempts)
        ],
        seconds=call.seconds,
        rate_kobo_per_min=call.rate_kobo_per_min,
        rated_kobo=call.rated_kobo,
        tariff_revision=call.tariff_revision,
        charged_kobo=call.charged_kobo,
        network=call.network,
        wrong_number=call.wrong_number,
    )


def _totals(found: RouteSummary) -> dict[str, int]:
    return {
        "calls": found.calls,
        "answered": found.answered,
        "seconds": found.seconds,
        "rated_kobo": found.rated_kobo,
        "unrated": found.unrated,
    }


@router.get("/call-records", response_model=CallRecordsOut)
def list_call_records(
    request: Request,
    _staff: CallReader,
    wanted: Wanted,
    cursor: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
) -> CallRecordsOut:
    days, filters = wanted
    try:
        found = call_records.page(
            request.app.state.call_records_scope, days, _prefixes(request), filters, cursor=cursor
        )
    except BadCursor:
        raise ApiError(422, "validation_error", "Invalid request. Fields: cursor") from None
    return CallRecordsOut(records=[_record(c) for c in found.calls], next_cursor=found.next_cursor)


@router.get("/call-records/summary", response_model=CallRecordsSummaryOut)
def get_call_records_summary(
    request: Request, _staff: CallReader, wanted: Wanted
) -> CallRecordsSummaryOut:
    days, filters = wanted
    found = call_records.summary(
        request.app.state.call_records_scope, days, _prefixes(request), filters
    )
    return CallRecordsSummaryOut(
        generated_at=to_epoch(now_utc(request)),
        first_day=days.first,
        last_day=days.last,
        totals=RouteTotalsOut(**_totals(found.totals)),
        routes=[
            RouteOut(
                route=r.route,
                outcomes=[OutcomeOut(**vars(o)) for o in r.outcomes],
                **_totals(r),
            )
            for r in found.routes
        ],
    )


def _sent(export: Export) -> Iterator[bytes]:
    with export.file as file:
        while chunk := file.read(_CHUNK):
            yield chunk


@router.post("/call-records/export")
def export_call_records(
    request: Request,
    staff: CallExporter,
    body: ExportIn,
    _key: Annotated[str | None, Header(alias="Idempotency-Key", min_length=1)] = None,
) -> StreamingResponse:
    """A repeat makes a second file and a second line in the audit log: every file handed over is
    recorded, so the Idempotency-Key is accepted and not used."""
    filters = Filters(
        end_reasons=tuple(body.end_reason),
        call_type=body.type,
        network=body.network,
        route=body.route,
        number=body.number,
        prefix=body.prefix,
    )
    days, filters = _checked(request, body.first_day, body.last_day, filters)
    reason = " ".join(body.reason.split())
    if len(reason) < 3:
        raise ApiError(422, "validation_error", "Invalid request. Fields: reason")
    try:
        export = call_records.export(
            request.app.state.call_records_scope,
            days,
            _prefixes(request),
            filters,
            actor=f"staff:{staff.staff_id}",
            reason=reason,
        )
    except TooManyRows:
        raise ApiError(
            422,
            "validation_error",
            f"Invalid request. Fields: first_day, last_day (more than {MAX_EXPORT_ROWS} calls: "
            "ask for fewer days)",
        ) from None
    return StreamingResponse(
        _sent(export),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{export.name}"',
            "Content-Length": str(export.size),
            "Cache-Control": "no-store",
            "X-Ratel-Rows": str(export.rows),
            "X-Ratel-Sha256": export.sha256,
        },
    )
