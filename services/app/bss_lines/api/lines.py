"""FastAPI endpoints for the line lifecycle: activate, suspend, reinstate and terminate.

`/lines/{line_id}/activate|suspend|reinstate|terminate` are the contract's `bss_activate_line`,
`bss_suspend_line`, `bss_reinstate_line` and `bss_terminate_line`. The lookups are internal to
RatelBSS and not in contracts/openapi.yaml.

Every route needs a signed-in staff member whose role allows the action (`api/deps.py`), and the
audit `actor` is taken from that session, never from the request.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.orm import Session

from app.bss_lines.api.deps import get_db, get_settings, now_utc, require
from app.bss_lines.api.desk import LineOut, line_out
from app.bss_lines.domain.network_check import NetworkView, PlanSpeeds, differences
from app.bss_lines.domain.staff import Permission
from app.bss_lines.domain.state_machine import LineState
from app.bss_lines.models.lines import Line
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_lines.repositories.desk_sql import SqlLineSalesRepository
from app.bss_lines.repositories.idempotency import (
    IdempotencyConflictError,
    IdempotencyStore,
)
from app.bss_lines.repositories.ports import PaidPlanCheck
from app.bss_lines.repositories.sql import SqlLinesRepository
from app.bss_lines.services import line_sales, plan_change
from app.bss_lines.services.activation import ActivationError, activate_line
from app.bss_lines.services.activation import LineNotFoundError as ActivationLineNotFound
from app.bss_lines.services.lifecycle import (
    LifecycleError,
    LineNotFoundError,
    StoredDataError,
    reinstate_line,
    suspend_line,
    terminate_line,
)
from app.bss_lines.services.ratel_link_client import RatelLinkClient, RatelLinkError
from app.bss_lines.services.router_line import LineNotFound as RouterLineNotFound
from app.bss_lines.services.router_line import LineTerminated, set_router_device
from app.config import Settings
from common.errors import ApiError

__all__ = ["get_client", "get_db", "get_lines_repo", "get_settings", "router"]

router = APIRouter(prefix="/v1")


def get_client(
    settings: Annotated[Settings, Depends(get_settings)],
) -> RatelLinkClient:
    """Create the RatelLink API client using application settings."""
    key = settings.ratel_link_api_key

    if key is None:
        raise HTTPException(
            status_code=503,
            detail="RatelLink API key is not configured",
        )

    return RatelLinkClient(
        settings.ratel_link_base_url,
        key.get_secret_value(),
    )


def get_lines_repo(
    session: Annotated[Session, Depends(get_db)],
) -> SqlLinesRepository:
    """Wrap the session in the repository the service expects."""
    return SqlLinesRepository(session, request_commits=True)


def get_idempotency_store(request: Request) -> IdempotencyStore:
    """The Idempotency-Key store, set on app.state by create_app."""
    store = getattr(request.app.state, "idempotency_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Idempotency store not configured")
    return store  # type: ignore[no-any-return]


def get_paid_plan_check(
    request: Request, session: Annotated[Session, Depends(get_db)]
) -> PaidPlanCheck:
    """Whether a line has paid for data, answered by BSS: money (wired in create_app)."""
    factory = getattr(request.app.state, "paid_plan_check", None)
    if factory is None:
        # Fail closed: without the answer a line must not be activated.
        raise HTTPException(status_code=503, detail="Payment check not configured")
    return factory(session)  # type: ignore[no-any-return]


Reason = Literal["fraud", "non_payment", "customer_request", "lost_sim", "other"]
IdempotencyKeyHeader = Annotated[
    str | None, Header(alias="Idempotency-Key", min_length=1, max_length=120)
]
LineId = Annotated[int, Path(ge=1)]
Db = Annotated[Session, Depends(get_db)]


class ActivateLineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    welcome: StrictBool = False
    speed_ul_mbps: float | None = Field(default=None, gt=0)
    speed_dl_mbps: float | None = Field(default=None, gt=0)


class ChangePlanRequest(BaseModel):
    """The body of `bss_change_line_plan`."""

    model_config = ConfigDict(extra="forbid")

    plan_id: int = Field(ge=1)


class RouterModeRequest(BaseModel):
    """The body of `bss_set_line_router_mode` (ADR 0019)."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool


class CareActionRequest(BaseModel):
    """The body of suspend and reinstate: why, from the fixed list, plus free text."""

    model_config = ConfigDict(extra="forbid")

    reason: Reason
    reason_text: str | None = Field(default=None, max_length=200)


def _key(header: str | None) -> str:
    """The caller's Idempotency-Key, or a fresh one: without a key a repeat is a new operation."""
    return header if header is not None else uuid.uuid4().hex


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "No such line.")


def _refused(exc: Exception) -> ApiError:
    return ApiError(409, "conflict", str(exc))


def _same_key_other_line() -> ApiError:
    return ApiError(409, "conflict", "This Idempotency-Key was used for another line.")


def _network_said_no() -> ApiError:
    # Nothing was changed. The caller repeats the call with the same Idempotency-Key.
    return ApiError(
        502, "bad_gateway", "The network service did not accept the change. Nothing was changed."
    )


def _the_line(session: Session, line_id: int) -> LineOut:
    line = line_sales.get_line(SqlLineSalesRepository(session), line_id)
    if line is None:
        raise _not_found()
    return line_out(line)


@router.post("/lines/{line_id}/activate", response_model=LineOut)
def activate(
    request: Request,
    line_id: LineId,
    body: ActivateLineRequest,
    staff: Annotated[StaffRecord, Depends(require(Permission.ACTIVATE_LINE))],
    session: Db,
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency_store)],
    paid_plan: Annotated[PaidPlanCheck, Depends(get_paid_plan_check)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> LineOut:
    """Activate a line (contract `bss_activate_line`).

    A repeat with the same Idempotency-Key for the same line returns the first result and changes
    nothing. The same key for another line is 409. The audit actor is the signed-in staff member.
    """
    if body.speed_ul_mbps is not None or body.speed_dl_mbps is not None:
        # TODO(contract): whether a caller may override the plan's speeds is not decided.
        raise ApiError(422, "validation_error", "Overriding the plan's speeds is not supported.")

    def grant(line_id: int, plan_id: int, now: datetime) -> bool:
        if plan_id != get_settings(request).welcome_plan_id:
            return False
        return bool(request.app.state.welcome_grant(session, line_id, plan_id, now))

    try:
        activate_line(
            lines,
            client,
            idempotency,
            line_id,
            actor=f"staff:{staff.staff_id}",
            idempotency_key=_key(idempotency_key),
            paid_plan=paid_plan,
            welcome=grant if body.welcome else None,
            now=now_utc(request),
        )
    except ActivationLineNotFound:
        raise _not_found() from None
    except ActivationError as exc:
        raise _refused(exc) from None
    except IdempotencyConflictError:
        raise _same_key_other_line() from None
    except RatelLinkError:
        raise _network_said_no() from None
    return _the_line(session, line_id)


@router.post("/lines/{line_id}/router-mode", response_model=LineOut)
def set_router_mode(
    line_id: LineId,
    body: RouterModeRequest,
    staff: Annotated[StaffRecord, Depends(require(Permission.CREATE_LINE))],
    session: Db,
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> LineOut:
    """Mark the line as a desk phone with WiFi, or not (contract `bss_set_line_router_mode`).

    Anyone who can sell lines may do it. RatelLink is told first; the phone picks it up at its next
    attach (power it off and on). A repeat changes nothing.
    """
    try:
        set_router_device(
            lines,
            client,
            line_id,
            enabled=body.enabled,
            actor=f"staff:{staff.staff_id}",
            idempotency_key=_key(idempotency_key),
        )
    except RouterLineNotFound:
        raise _not_found() from None
    except LineTerminated:
        raise ApiError(409, "conflict", "The line is terminated.") from None
    except RatelLinkError:
        raise _network_said_no() from None
    return _the_line(session, line_id)


class RenewalOut(BaseModel):
    plan_id: int
    name: str
    price_kobo: int
    enabled: bool
    version: int
    can_enable: bool


class RenewalChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: StrictBool
    plan_id: int = Field(ge=1, strict=True)
    price_kobo: int = Field(ge=0, strict=True)
    version: int = Field(ge=0, strict=True)


def renewal_status(
    lines: SqlLinesRepository,
    line_id: int,
    *,
    change: RenewalChange | None = None,
    actor: str | None = None,
    msisdn: str | None = None,
) -> RenewalOut:
    line = lines.get(line_id)
    if line is None or (msisdn and (line.msisdn != msisdn or line.state == LineState.TERMINATED)):
        raise _not_found()
    plan = line.plan
    available = (
        line.state in (LineState.ACTIVE, LineState.OUT_OF_DATA, LineState.EXPIRED)
        and plan.state == "on_sale"
        and plan.price_kobo > 0
    )
    if change is not None:
        if (
            not actor
            or line.state == LineState.TERMINATED
            or change.version != line.renewal_version
            or change.plan_id != line.plan_id
            or (change.enabled and (not available or change.price_kobo != plan.price_kobo))
        ):
            raise ApiError(409, "conflict", "Line or plan changed. Check renewal status again.")
        plan_change.record_renewal(lines, line, plan, actor, change.enabled)
        lines.commit()
    return RenewalOut(
        plan_id=line.plan_id,
        name=plan.name,
        price_kobo=plan.price_kobo,
        enabled=line.renewal_price_kobo == plan.price_kobo and plan.state == "on_sale",
        version=line.renewal_version,
        can_enable=available,
    )


@router.get("/lines/{line_id}/renewal")
def get_renewal(
    line_id: LineId,
    staff: Annotated[StaffRecord, Depends(require(Permission.READ_LINES))],
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
) -> RenewalOut:
    return renewal_status(lines, line_id)


@router.post("/lines/{line_id}/renewal")
def set_renewal(
    line_id: LineId,
    body: RenewalChange,
    staff: Annotated[StaffRecord, Depends(require(Permission.SELL_OFFER))],
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> RenewalOut:
    return renewal_status(lines, line_id, change=body, actor=f"staff:{staff.staff_id}")


@router.post("/lines/{line_id}/plan", response_model=LineOut)
def change_plan(
    line_id: LineId,
    body: ChangePlanRequest,
    staff: Annotated[StaffRecord, Depends(require(Permission.SELL_OFFER))],
    session: Db,
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> LineOut:
    """Move the line to another plan on sale (contract `bss_change_line_plan`).

    Anyone who can sell a plan may do it. It moves no money: buying the new plan is the purchase
    that follows. RatelLink is told the new speeds first when the line's state has speeds of its
    own; the phone picks them up at its next attach. A repeat changes nothing.
    """
    try:
        plan_change.change_plan(
            lines,
            client,
            line_id,
            plan_id=body.plan_id,
            actor=f"staff:{staff.staff_id}",
            idempotency_key=_key(idempotency_key),
        )
    except plan_change.LineNotFound:
        raise _not_found() from None
    except plan_change.LineTerminated:
        raise ApiError(409, "conflict", "The line is terminated.") from None
    except plan_change.PlanNotFound:
        raise ApiError(404, "not_found", "No such plan.") from None
    except plan_change.PlanNotOnSale:
        raise ApiError(409, "conflict", "That plan is no longer on sale.") from None
    except plan_change.PlanHasNoSlowSpeeds:
        raise ApiError(409, "conflict", "That plan slows data but has no slow speeds.") from None
    except RatelLinkError:
        raise _network_said_no() from None
    return _the_line(session, line_id)


@router.post("/lines/{line_id}/suspend", response_model=LineOut)
def suspend(
    line_id: LineId,
    body: CareActionRequest,
    staff: Annotated[StaffRecord, Depends(require(Permission.SUSPEND_LINE))],
    session: Db,
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency_store)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> LineOut:
    """Suspend a line with a reason (contract `bss_suspend_line`)."""
    try:
        suspend_line(
            lines,
            client,
            idempotency,
            line_id,
            actor=f"staff:{staff.staff_id}",
            reason=body.reason,
            reason_text=body.reason_text,
            idempotency_key=_key(idempotency_key),
        )
    except LineNotFoundError:
        raise _not_found() from None
    except StoredDataError:
        raise ApiError(500, "internal_error", "The stored data for this line is wrong.") from None
    except LifecycleError as exc:
        raise _refused(exc) from None
    except IdempotencyConflictError:
        raise _same_key_other_line() from None
    except RatelLinkError:
        raise _network_said_no() from None
    return _the_line(session, line_id)


@router.post("/lines/{line_id}/reinstate", response_model=LineOut)
def reinstate(
    line_id: LineId,
    body: CareActionRequest,
    staff: Annotated[StaffRecord, Depends(require(Permission.SUSPEND_LINE))],
    session: Db,
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency_store)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> LineOut:
    """Reinstate a suspended line (contract `bss_reinstate_line`).

    If the stored `state_before_suspension` is wrong the answer is 500 and the caller does not
    retry: repeating the call cannot fix the data.
    """
    try:
        reinstate_line(
            lines,
            client,
            idempotency,
            line_id,
            actor=f"staff:{staff.staff_id}",
            reason=body.reason,
            reason_text=body.reason_text,
            idempotency_key=_key(idempotency_key),
        )
    except LineNotFoundError:
        raise _not_found() from None
    except StoredDataError:
        raise ApiError(500, "internal_error", "The stored data for this line is wrong.") from None
    except LifecycleError as exc:
        raise _refused(exc) from None
    except IdempotencyConflictError:
        raise _same_key_other_line() from None
    except RatelLinkError:
        raise _network_said_no() from None
    return _the_line(session, line_id)


@router.post("/lines/{line_id}/terminate", response_model=LineOut)
def terminate(
    line_id: LineId,
    body: CareActionRequest,
    staff: Annotated[StaffRecord, Depends(require(Permission.TERMINATE_LINE))],
    session: Db,
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
    idempotency: Annotated[IdempotencyStore, Depends(get_idempotency_store)],
    idempotency_key: IdempotencyKeyHeader = None,
) -> LineOut:
    """Terminate a line, admin only (contract `bss_terminate_line`). The SIM is retired with it."""
    try:
        terminate_line(
            lines,
            client,
            idempotency,
            line_id,
            actor=f"staff:{staff.staff_id}",
            reason=body.reason,
            reason_text=body.reason_text,
            idempotency_key=_key(idempotency_key),
        )
    except LineNotFoundError:
        raise _not_found() from None
    except LifecycleError as exc:
        raise _refused(exc) from None
    except IdempotencyConflictError:
        raise _same_key_other_line() from None
    except RatelLinkError:
        raise _network_said_no() from None
    return _the_line(session, line_id)


# --- M-26 line lookup ------------------------------------------------------------


class LineLookupResponse(BaseModel):
    """One line's identifying and state fields. No keys, no usage."""

    line_id: int
    imsi: str
    iccid: str
    msisdn: str
    plan_id: int
    state: str
    state_before_suspension: str | None
    expires_at: str | None


def _line_lookup_response(line: Line) -> LineLookupResponse:
    return LineLookupResponse(
        line_id=line.line_id,
        imsi=line.imsi,
        iccid=line.iccid,
        msisdn=line.msisdn,
        plan_id=line.plan_id,
        state=line.state,
        state_before_suspension=line.state_before_suspension,
        expires_at=line.expires_at.isoformat() if line.expires_at is not None else None,
    )


@router.get("/lines/lookup", response_model=LineLookupResponse)
def get_line_by_identifier(
    _staff: Annotated[StaffRecord, Depends(require(Permission.READ_LINES))],
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
    msisdn: str | None = None,
    iccid: str | None = None,
    imsi: str | None = None,
) -> LineLookupResponse:
    """Look a line up by exactly one of msisdn, iccid or imsi.

    Answers 422 if zero or more than one identifier is given, 404 if no line
    matches. The indexes on line.msisdn, line.iccid and line.imsi make each
    lookup one indexed read, so the under-a-second criterion holds with
    100,000 rows in the table.
    """
    supplied = sum(x is not None for x in (msisdn, iccid, imsi))
    if supplied != 1:
        raise HTTPException(
            status_code=422,
            detail="exactly one of msisdn, iccid, imsi must be given",
        )
    line = lines.find_by_identifier(msisdn=msisdn, iccid=iccid, imsi=imsi)
    if line is None:
        raise HTTPException(status_code=404, detail="No line with that identifier")
    return _line_lookup_response(line)


@router.get("/lines/lookup/{line_id}", response_model=LineLookupResponse)
def get_line_by_id(
    line_id: int,
    _staff: Annotated[StaffRecord, Depends(require(Permission.READ_LINES))],
    lines: Annotated[SqlLinesRepository, Depends(get_lines_repo)],
) -> LineLookupResponse:
    """Look a line up by its id."""
    line = lines.find_by_identifier(line_id=line_id)
    if line is None:
        raise HTTPException(status_code=404, detail=f"No line with id {line_id}")
    return _line_lookup_response(line)


class LineNetworkResponse(BaseModel):
    """RatelLink's view of a line next to what RatelBSS expects (`bss_get_line_network`)."""

    line_id: int
    status: Literal["provisioned", "active", "barred", "unknown"]
    msisdn: str | None
    apns: list[str]
    ue_ip: str | None
    speed_ul_mbps: float | None
    speed_dl_mbps: float | None
    matches: bool
    differences: list[str]
    checked_at: int


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _speed(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _network_view(body: dict[str, object]) -> NetworkView:
    """RatelLink's `LineStatus`, read defensively: an unexpected field type is treated as absent."""
    status = body.get("status")
    apns = body.get("apns")
    return NetworkView(
        status=status if status in ("provisioned", "active", "barred") else "provisioned",
        msisdn=_str_or_none(body.get("msisdn")),
        apns=tuple(a for a in apns if isinstance(a, str)) if isinstance(apns, list) else (),
        ue_ip=_str_or_none(body.get("ue_ip")),
        speed_ul_mbps=_speed(body.get("speed_ul_mbps")),
        speed_dl_mbps=_speed(body.get("speed_dl_mbps")),
    )


@router.get("/lines/{line_id}/network", response_model=LineNetworkResponse)
def get_line_network(
    request: Request,
    line_id: Annotated[int, Path(ge=1)],
    _staff: Annotated[StaffRecord, Depends(require(Permission.READ_LINES))],
    session: Annotated[Session, Depends(get_db)],
    client: Annotated[RatelLinkClient, Depends(get_client)],
) -> LineNetworkResponse:
    """Ask RatelLink for the line (read only) and compare it with the line's state and plan.

    Nothing is changed on either side: a difference is for a person to look at. RatelLink not
    answering is a 503, so the page says "not checked" instead of guessing.
    """
    sales = SqlLineSalesRepository(session)
    line = sales.get_line(line_id)
    if line is None:
        raise ApiError(404, "not_found", "No such line.")
    plan = sales.get_plan(line.plan_id)
    if plan is None:  # a line's plan is never deleted (foreign key)
        raise ApiError(500, "internal_error", "The line's plan is missing.")
    try:
        view = _network_view(client.get_line(line.imsi))
    except RatelLinkError as exc:
        if exc.status != 404:
            raise ApiError(
                503, "unavailable", "RatelLink did not answer. Try again later."
            ) from None
        view = NetworkView(None, None, (), None, None, None)
    except ValueError:  # not JSON
        raise ApiError(503, "unavailable", "RatelLink did not answer. Try again later.") from None
    found = differences(
        LineState(line.state),
        line.msisdn,
        PlanSpeeds(
            speed_ul_mbps=plan.speed_ul_mbps,
            speed_dl_mbps=plan.speed_dl_mbps,
            slow_ul_mbps=plan.slow_ul_mbps,
            slow_dl_mbps=plan.slow_dl_mbps,
            on_exhaustion=plan.on_exhaustion,
        ),
        view,
    )
    return LineNetworkResponse(
        line_id=line.line_id,
        status="unknown" if view.status is None else view.status,  # type: ignore[arg-type]
        msisdn=view.msisdn,
        apns=list(view.apns),
        ue_ip=view.ue_ip,
        speed_ul_mbps=view.speed_ul_mbps,
        speed_dl_mbps=view.speed_dl_mbps,
        matches=not found,
        differences=[d.value for d in found],
        checked_at=int(now_utc(request).timestamp()),
    )
