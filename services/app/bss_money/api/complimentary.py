"""Super Admin grants from the data bundle catalogue."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from app.bss_lines.api.deps import now_utc, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.bss_money.domain.complimentary import GrantConflict, GrantReason, GrantRequest
from app.bss_money.services.complimentary import grant_bundle
from app.bss_money.services.purchase import LineCannotBuy, LineNotFound, OfferNotAvailable
from common.errors import ApiError
from common.timeutil import to_epoch

router = APIRouter(prefix="/v1")


class GrantIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    bundle_id: int = Field(strict=True, ge=1, le=2147483647)
    reason: GrantReason
    expected_name: str = Field(min_length=1, max_length=80)
    expected_data_bytes: int = Field(strict=True, ge=1)
    expected_validity_days: int = Field(strict=True, ge=1)


class GrantOut(BaseModel):
    bucket_id: int
    name: str
    data_bytes: int
    valid_to: int
    replayed: bool


@router.post("/lines/{line_id}/complimentary-bundles")
def grant(
    request: Request,
    line_id: Annotated[int, Path(ge=1)],
    body: GrantIn,
    staff: Annotated[StaffRecord, Depends(require(Permission.GRANT_DATA))],
    key: Annotated[
        str,
        Header(alias="Idempotency-Key", min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_-]+$"),
    ],
) -> GrantOut:
    confirmed = GrantRequest(
        staff.staff_id,
        line_id,
        body.bundle_id,
        body.expected_name,
        body.expected_data_bytes,
        body.expected_validity_days,
        body.reason,
    )
    try:
        result = grant_bundle(request.app.state.grant_scope, confirmed, key, now_utc(request))
    except LineNotFound:
        raise ApiError(404, "not_found", "No such line.") from None
    except LineCannotBuy:
        raise ApiError(409, "conflict", "Only a provisioned line can receive a grant.") from None
    except OfferNotAvailable:
        raise ApiError(
            409, "conflict", "Bundle changed or retired. Review the catalogue again."
        ) from None
    except GrantConflict:
        raise ApiError(
            409, "conflict", "This key belongs to another grant. Check line history."
        ) from None
    if not result.replayed:
        # The allowance must commit before restoration and the data gate refresh.
        request.app.state.restore_line_now(line_id, now_utc(request))
    return GrantOut(
        bucket_id=result.bucket_id,
        name=result.request.name,
        data_bytes=result.request.data_bytes,
        valid_to=to_epoch(result.valid_to),
        replayed=result.replayed,
    )
