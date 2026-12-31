"""`GET /v1/audit` (contract `bss_list_audit`): who changed what, for admins and auditors.

Read-only (ADR 0020). A target is a type and an id, never a customer's name or number. `reason` is
what staff typed, so it may hold personal data: it is shown and never logged.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.bss_lines.api.deps import require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_money.domain.audit_log import ActorKind, AuditArea
from app.bss_money.services import audit_log
from app.bss_money.services.desk_reads import BadCursor
from app.meter_api.repositories.sql import MAX_TIMESTAMP_EPOCH
from common.errors import ApiError
from common.timeutil import from_epoch, to_epoch

router = APIRouter(prefix="/v1")


class ActorOut(BaseModel):
    kind: ActorKind
    staff_id: int | None
    name: str


class TargetOut(BaseModel):
    type: str
    id: int | None


class EntryOut(BaseModel):
    entry_id: str
    at: int
    area: AuditArea
    action: str
    actor: ActorOut
    target: TargetOut
    reason: str
    detail: str | None


class AuditLogOut(BaseModel):
    items: list[EntryOut]
    next_cursor: str | None


def _moment(epoch: int | None) -> datetime | None:
    return None if epoch is None else from_epoch(epoch)


def _out(entry: audit_log.Entry) -> EntryOut:
    row = entry.row
    return EntryOut(
        entry_id=f"{row.area.value}-{row.row_id}",
        at=to_epoch(row.at),
        area=row.area,
        action=row.action,
        actor=ActorOut(kind=entry.kind, staff_id=entry.staff_id, name=entry.actor_name),
        target=TargetOut(type=row.target_type, id=row.target_id),
        reason=row.reason,
        detail=row.detail or None,
    )


@router.get("/audit", response_model=AuditLogOut)
def list_audit(
    request: Request,
    _staff: Annotated[StaffRecord, Depends(require(Permission.READ_STAFF))],
    area: AuditArea | None = None,
    actor_kind: ActorKind | None = None,
    staff_id: Annotated[int | None, Query(ge=1)] = None,
    start: Annotated[int | None, Query(alias="from", ge=0, le=MAX_TIMESTAMP_EPOCH)] = None,
    end: Annotated[int | None, Query(alias="to", ge=0, le=MAX_TIMESTAMP_EPOCH)] = None,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AuditLogOut:
    try:
        found = audit_log.page(
            request.app.state.audit_log_scope,
            area=area,
            kind=actor_kind,
            staff_id=staff_id,
            start=_moment(start),
            end=_moment(end),
            cursor=cursor,
            limit=limit,
        )
    except BadCursor:
        raise ApiError(422, "validation_error", "cursor is not valid.") from None
    return AuditLogOut(items=[_out(e) for e in found.entries], next_cursor=found.next_cursor)
