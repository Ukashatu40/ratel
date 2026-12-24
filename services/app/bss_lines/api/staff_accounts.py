"""Staff accounts in RatelDesk (contract `bss_list_staff`, `bss_create_staff`,
`bss_set_staff_access`, `bss_reset_staff_password`) and `bss_staff_set_password`. See ADR 0020.

Reading needs `read_staff`; changing needs `manage_staff` and the admin's own password again. A
wrong one is **returned** as 403, never raised, so the failed attempt is saved and counts.

Nothing here logs an email, a password, a setup code or a reason.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Self

from fastapi import APIRouter, Depends, Header, Path, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.orm import Session

from app.bss_lines.api.deps import get_db, now_utc, require
from app.bss_lines.domain.staff import MIN_PASSWORD_LENGTH, Permission, Role
from app.bss_lines.repositories.desk_ports import DuplicateStaff, StaffRecord
from app.bss_lines.repositories.desk_sql import SqlStaffRepository
from app.bss_lines.services import staff_accounts
from common.errors import ApiError, error_body
from common.timeutil import to_epoch

router = APIRouter(prefix="/v1")

Db = Annotated[Session, Depends(get_db)]
Now = Annotated[datetime, Depends(now_utc)]
Reader = Annotated[StaffRecord, Depends(require(Permission.READ_STAFF))]
Manager = Annotated[StaffRecord, Depends(require(Permission.MANAGE_STAFF))]
StaffId = Annotated[int, Path(ge=1)]
Key = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=100)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
MAX_ID = 2**31 - 1  # the largest the column holds: beyond it is simply no such account

NO_STORE = {"Cache-Control": "no-store"}


class _AdminAction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_password: str = Field(min_length=1, max_length=1024, repr=False)


class CreateRequest(_AdminAction):
    email: str = Field(min_length=3, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    role: Role


class AccessRequest(_AdminAction):
    role: Role | None = None
    active: bool | None = None
    reason: Reason

    @model_validator(mode="after")
    def _something_changes(self) -> Self:
        if self.role is None and self.active is None:
            raise ValueError("send a role, active, or both")
        return self


class ResetRequest(_AdminAction):
    reason: Reason


class SetPasswordRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=120)
    setup_code: str = Field(min_length=1, max_length=64, repr=False)
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256, repr=False)


class StaffMemberOut(BaseModel):
    staff_id: int
    email: str
    name: str
    role: str
    active: bool
    setup_pending: bool
    locked_until: int | None
    last_sign_in_at: int | None
    created_at: int


class StaffListOut(BaseModel):
    staff: list[StaffMemberOut]


class StaffWithSetupCodeOut(BaseModel):
    staff: StaffMemberOut
    setup_code: str | None = Field(repr=False)
    setup_code_expires_at: int | None


def _member(r: StaffRecord, now: datetime) -> StaffMemberOut:
    locked = r.locked_until is not None and r.locked_until > now
    return StaffMemberOut(
        staff_id=r.staff_id,
        email=r.email,
        name=r.name,
        role=r.role,
        active=r.active,
        setup_pending=r.setup_pending,
        locked_until=to_epoch(r.locked_until) if locked and r.locked_until else None,
        last_sign_in_at=None if r.last_sign_in_at is None else to_epoch(r.last_sign_in_at),
        created_at=to_epoch(r.created_at),
    )


def _issued(done: staff_accounts.Issued, now: datetime, status: int) -> Response:
    body = StaffWithSetupCodeOut(
        staff=_member(done.staff, now),
        setup_code=done.setup_code,
        setup_code_expires_at=None if done.expires_at is None else to_epoch(done.expires_at),
    )
    return JSONResponse(status_code=status, content=body.model_dump(), headers=NO_STORE)


def _wrong_password() -> Response:
    return JSONResponse(
        status_code=403,
        content=error_body(
            "wrong_password",
            "Your own password is not right, or too many wrong tries have locked your account "
            "for 15 minutes. Nothing was changed.",
        ),
        headers=NO_STORE,
    )


def _refused(exc: Exception) -> ApiError:
    if isinstance(exc, staff_accounts.UnknownStaff):
        return ApiError(404, "not_found", "No such staff account.")
    return ApiError(409, "conflict", str(exc))


@router.post("/auth/password", status_code=204)
def set_password(body: SetPasswordRequest, session: Db, now: Now) -> Response:
    """Choose a password with a setup code. Open, like sign-in: the code is the credential."""
    try:
        done = staff_accounts.choose_password(
            SqlStaffRepository(session),
            email=body.email,
            code=body.setup_code,
            password=body.password,
            now=now,
        )
    except ValueError as exc:
        raise ApiError(422, "weak_password", f"Not saved: {exc}.") from None
    if not done:
        return JSONResponse(
            status_code=401,
            content=error_body(
                "unauthorized", "The email or the setup code is not right, or the code has expired."
            ),
            headers=NO_STORE,
        )
    return Response(status_code=204, headers=NO_STORE)


@router.get("/staff", response_model=StaffListOut)
def list_staff(_staff: Reader, session: Db, now: Now) -> StaffListOut:
    records = SqlStaffRepository(session).all_staff()
    records.sort(key=lambda r: (r.name.casefold(), r.staff_id))
    return StaffListOut(staff=[_member(r, now) for r in records])


@router.post("/staff", status_code=201, response_model=StaffWithSetupCodeOut)
def create_staff(body: CreateRequest, admin: Manager, session: Db, now: Now, key: Key) -> Response:
    staff = SqlStaffRepository(session)
    if not staff_accounts.confirm_admin(staff, admin.staff_id, body.current_password, now):
        return _wrong_password()
    try:
        done = staff_accounts.create_account(
            staff,
            admin_id=admin.staff_id,
            email=body.email,
            name=body.name,
            role=body.role,
            key=key,
            now=now,
        )
    except DuplicateStaff:
        raise ApiError(409, "conflict", "An account with that email exists already.") from None
    except (staff_accounts.StaffChangeRefused, staff_accounts.UnknownStaff) as exc:
        raise _refused(exc) from None
    except ValueError as exc:
        raise ApiError(422, "validation_error", f"Not saved: {exc}.") from None
    return _issued(done, now, 201)


@router.post("/staff/{staff_id}/access", response_model=StaffMemberOut)
def set_staff_access(
    staff_id: StaffId, body: AccessRequest, admin: Manager, session: Db, now: Now, key: Key
) -> StaffMemberOut | Response:
    staff = SqlStaffRepository(session)
    if not staff_accounts.confirm_admin(staff, admin.staff_id, body.current_password, now):
        return _wrong_password()
    try:
        record = staff_accounts.set_access(
            staff,
            admin_id=admin.staff_id,
            staff_id=_known(staff_id),
            role=body.role,
            active=body.active,
            reason=body.reason,
            key=key,
        )
    except (staff_accounts.StaffChangeRefused, staff_accounts.UnknownStaff) as exc:
        raise _refused(exc) from None
    return _member(record, now)


@router.post("/staff/{staff_id}/password-reset", response_model=StaffWithSetupCodeOut)
def reset_staff_password(
    staff_id: StaffId, body: ResetRequest, admin: Manager, session: Db, now: Now, key: Key
) -> Response:
    staff = SqlStaffRepository(session)
    if not staff_accounts.confirm_admin(staff, admin.staff_id, body.current_password, now):
        return _wrong_password()
    try:
        done = staff_accounts.reset_account(
            staff,
            admin_id=admin.staff_id,
            staff_id=_known(staff_id),
            reason=body.reason,
            key=key,
            now=now,
        )
    except (staff_accounts.StaffChangeRefused, staff_accounts.UnknownStaff) as exc:
        raise _refused(exc) from None
    return _issued(done, now, 200)


def _known(staff_id: int) -> int:
    if staff_id > MAX_ID:
        raise staff_accounts.UnknownStaff
    return staff_id
