"""RatelDesk manages an explicit choice. The carrier gateway only reads it for new calls."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session

from app.bss_lines.api.deps import get_db, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_lines.repositories.interconnect import Access, access, permitted

desk = APIRouter(prefix="/v1")
gateway = APIRouter(prefix="/v1/pay")
Db = Annotated[Session, Depends(get_db)]
Id = Annotated[int, Path(ge=1)]


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    version: int = Field(ge=0, strict=True)


class Caller(BaseModel):
    model_config = ConfigDict(extra="forbid")
    caller: str = Field(pattern=r"^234206473[0-9]{4}$", repr=False)


@desk.get("/lines/{line_id}/interconnect")
def show(
    line_id: Id, staff: Annotated[StaffRecord, Depends(require(Permission.READ_LINES))], db: Db
) -> Access:
    return access(db, line_id)


@desk.post("/lines/{line_id}/interconnect")
def update_access(
    line_id: Id,
    body: Choice,
    staff: Annotated[StaffRecord, Depends(require(Permission.MANAGE_INTERCONNECT))],
    db: Db,
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=120)
    ] = None,
) -> Access:
    return access(db, line_id, change=(body.enabled, body.version, staff.staff_id))


@gateway.post("/calls/interconnect", response_class=PlainTextResponse)
def check_caller(body: Caller, db: Db) -> PlainTextResponse:
    return PlainTextResponse(
        "allow" if permitted(db, body.caller) else "deny", headers={"Cache-Control": "no-store"}
    )
