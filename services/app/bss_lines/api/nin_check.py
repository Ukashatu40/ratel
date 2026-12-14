"""`POST /v1/customers/{customer_id}/nin-check` (contract `bss_check_nin`).

Checks the customer's NIN with BIA and verifies them automatically on a match of name and date of
birth (services/nin_check.py, decided 2026-12-14). Staff who may register customers may ask for it;
RatelDesk asks right after a registration. Every check is paid, so a check of the same customer
within ten minutes, or without a date of birth or an 11-digit NIN, does not ask BIA.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Request
from pydantic import BaseModel

from app.bss_lines.api.deps import now_utc, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_lines.repositories.desk_sql import SqlCustomerRepository
from app.bss_lines.services import nin_check
from common.errors import ApiError

router = APIRouter(prefix="/v1")


class NinCheckOut(BaseModel):
    outcome: Literal[
        "matched",
        "name_mismatch",
        "dob_mismatch",
        "name_and_dob_mismatch",
        "dob_unreadable",
        "not_found",
        "no_dob",
        "not_a_nin",
        "provider_error",
        "too_soon",
    ]
    kyc_status: str
    checked: bool


@router.post("/customers/{customer_id}/nin-check", response_model=NinCheckOut)
def check_nin(
    request: Request,
    customer_id: Annotated[int, Path(ge=1)],
    staff: Annotated[StaffRecord, Depends(require(Permission.CREATE_CUSTOMER))],
    # Accepted, as every changing call does. A repeat within ten minutes answers too_soon and
    # does not ask BIA again, so a retried request is never charged twice.
    idempotency_key: Annotated[
        str | None, Header(alias="Idempotency-Key", min_length=1, max_length=120)
    ] = None,
) -> NinCheckOut:
    client = request.app.state.nin_lookup
    if client is None:
        raise ApiError(503, "not_configured", "The NIN check is not set up on this server.")

    @contextmanager
    def scope() -> Iterator[SqlCustomerRepository]:
        with request.app.state.session_factory() as session, session.begin():
            yield SqlCustomerRepository(session)

    try:
        result = nin_check.check_nin(
            scope, client, customer_id, actor=f"staff:{staff.staff_id}", now=now_utc(request)
        )
    except nin_check.NoSuchCustomer:
        raise ApiError(404, "not_found", "No such customer.") from None
    return NinCheckOut(
        outcome=result.outcome.value, kyc_status=result.kyc_status, checked=result.checked
    )
