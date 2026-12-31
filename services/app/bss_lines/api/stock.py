"""RatelDesk's Stock tab: SIMs and numbers, read and put into stock.

Reading needs `read_stock`; adding needs `manage_stock` (admins). The rules are those of the stock
command (`stock_cli.py`): a list is all or nothing, and what is already in stock exactly as given
is skipped, so sending the same list again changes nothing (an `Idempotency-Key` is accepted, not
needed).
RatelDesk also refuses a number outside Ratelplus's own ranges (RATEL_NUMBER_PREFIXES), because a
line sold with it would have its calls sent off-net as someone else's (ADR 0018).

SIM stock holds ICCID, IMSI and batch only: a SIM's keys go to RatelLink, never here, and a field
for one is refused as an unknown field. Logs and the audit log carry who and how many, never an
identifier.
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy.orm import Session

from app.bss_lines.api.deps import get_db, get_settings, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.domain.stock import (
    MAX_ROWS,
    NoNumberRanges,
    SimEntry,
    check_desk_numbers,
    check_desk_sims,
    own_prefixes,
)
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_lines.repositories.desk_sql import record_desk_event
from app.bss_lines.repositories.stock_sql import (
    Loaded,
    SqlStockLoader,
    SqlStockReads,
    StockConflict,
)
from app.config import Settings
from common.errors import ApiError
from common.logging import log_event
from common.timeutil import to_epoch

log = logging.getLogger("ratel.bss.lines.stock")

router = APIRouter(prefix="/v1")

Db = Annotated[Session, Depends(get_db)]
Reader = Annotated[StaffRecord, Depends(require(Permission.READ_STOCK))]
Manager = Annotated[StaffRecord, Depends(require(Permission.MANAGE_STOCK))]
IdempotencyKey = Annotated[
    str | None, Header(alias="Idempotency-Key", min_length=1, max_length=120)
]
Msisdn = Annotated[str, StringConstraints(pattern=r"^234[0-9]{10}$")]

BATCHES_SHOWN = 50


class SimStockSummaryOut(BaseModel):
    in_stock: int
    in_use: int
    retired: int


class SimBatchOut(BaseModel):
    batch: str
    first_added_at: int
    total: int
    in_stock: int
    in_use: int


class SimBatchListOut(BaseModel):
    batches: list[SimBatchOut]


class StockNumberOut(BaseModel):
    msisdn: str
    state: str


class NumberCountsOut(BaseModel):
    all: int
    available: int
    in_use: int
    quarantined: int


class NumberInventoryOut(BaseModel):
    items: list[StockNumberOut]
    total: int
    counts: NumberCountsOut


class SimIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    iccid: str = Field(pattern=r"^[0-9]{18,20}$")
    imsi: str = Field(pattern=r"^[0-9]{15}$")
    batch: str = Field(min_length=1, max_length=40, pattern=r"^[\x20-\x7e]+$")


class ImportSimsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sims: list[SimIn] = Field(min_length=1, max_length=MAX_ROWS)


class ImportNumbersRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numbers: list[Msisdn] = Field(min_length=1, max_length=MAX_ROWS)


class StockAddedOut(BaseModel):
    added: int
    skipped: int


def _record(session: Session, action: str, staff: StaffRecord, done: Loaded) -> None:
    """The audit log holds changes, so a list that added nothing is not in it."""
    if done.added:
        record_desk_event(
            session,
            area="stock",
            action=action,
            actor=f"staff:{staff.staff_id}",
            detail=done.detail,
        )


@router.get("/stock/sims/summary", response_model=SimStockSummaryOut)
def sim_stock_summary(_staff: Reader, session: Db) -> SimStockSummaryOut:
    counts = SqlStockReads(session).sim_counts()
    return SimStockSummaryOut(
        in_stock=counts.get("in_stock", 0),
        in_use=counts.get("in_use", 0),
        retired=counts.get("retired", 0),
    )


@router.get("/stock/sims/batches", response_model=SimBatchListOut)
def list_sim_batches(_staff: Reader, session: Db) -> SimBatchListOut:
    rows = SqlStockReads(session).sim_batches(BATCHES_SHOWN)
    return SimBatchListOut(
        batches=[
            SimBatchOut(
                batch=r.batch,
                first_added_at=to_epoch(r.first_added),
                total=r.total,
                in_stock=r.in_stock,
                in_use=r.in_use,
            )
            for r in rows
        ]
    )


def _search_digits(q: str) -> str:
    """What a person types (0806..., +234 806..., 806...) as digits of the stored 234 form."""
    found = "".join(ch for ch in q if ch.isdigit())
    return "234" + found[1:] if found.startswith("0") else found


@router.get("/stock/numbers/inventory", response_model=NumberInventoryOut)
def number_inventory(
    _staff: Reader,
    session: Db,
    q: Annotated[str, Query(max_length=20)] = "",
    state: Literal["all", "available", "in_use", "quarantined"] = "all",
    page: Annotated[int, Query(ge=1, le=10_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> NumberInventoryOut:
    found = SqlStockReads(session).numbers_page(
        _search_digits(q), None if state == "all" else state, page, page_size
    )
    return NumberInventoryOut(
        items=[StockNumberOut(msisdn=m, state=s) for m, s in found.items],
        total=found.total,
        counts=NumberCountsOut(**found.counts),
    )


@router.post("/stock/sims/import", response_model=StockAddedOut)
def import_sims(
    body: ImportSimsRequest,
    staff: Manager,
    session: Db,
    _idempotency_key: IdempotencyKey = None,
) -> StockAddedOut:
    entries = [SimEntry(s.iccid, s.imsi, s.batch) for s in body.sims]
    try:
        check_desk_sims(entries)
        done = SqlStockLoader(session).add_sims(entries)
    except StockConflict:
        raise ApiError(
            409,
            "conflict",
            "A SIM in the list clashes with one in stock (the same ICCID with another IMSI, "
            "or the reverse). Nothing was added.",
        ) from None
    except ValueError as exc:
        raise ApiError(422, "invalid_stock", f"{exc}. Nothing was added.") from None
    _record(session, "sims_added", staff, done)
    log_event(
        log,
        logging.INFO,
        "stock.sims_added",
        staff_id=staff.staff_id,
        added=done.added,
        skipped=done.skipped,
    )
    return StockAddedOut(added=done.added, skipped=done.skipped)


@router.post("/stock/numbers/import", response_model=StockAddedOut)
def import_numbers(
    body: ImportNumbersRequest,
    staff: Manager,
    session: Db,
    settings: Annotated[Settings, Depends(get_settings)],
    _idempotency_key: IdempotencyKey = None,
) -> StockAddedOut:
    try:
        check_desk_numbers(body.numbers, own_prefixes(settings.ratel_number_prefixes))
    except NoNumberRanges as exc:
        raise ApiError(409, "conflict", f"{exc}.") from None
    except ValueError as exc:
        raise ApiError(422, "invalid_stock", f"{exc}. Nothing was added.") from None
    done = SqlStockLoader(session).add_numbers(body.numbers)
    _record(session, "numbers_added", staff, done)
    log_event(
        log,
        logging.INFO,
        "stock.numbers_added",
        staff_id=staff.staff_id,
        added=done.added,
        skipped=done.skipped,
    )
    return StockAddedOut(added=done.added, skipped=done.skipped)
