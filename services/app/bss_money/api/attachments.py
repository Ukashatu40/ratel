"""Dedicated control-VM write on the existing private reports route, separate from monitoring."""

import hmac
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, ConfigDict, Field

from app.bss_lines.api.deps import now_utc
from common.errors import ApiError

router = APIRouter(prefix="/v1")


class Connection(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    imsi: str = Field(pattern=r"^62100[0-9]{10}$", repr=False)
    # The journal time of Attach complete, not the time the collector woke up.
    at_us: int = Field(ge=1, le=4102444800000000)


class ConnectionReport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    connections: list[Connection] = Field(max_length=64)


class Acknowledgement(BaseModel):
    received: int


def require_connection_key(
    request: Request, authorization: Annotated[str | None, Header()] = None
) -> None:
    key = request.app.state.settings.welcome_attach_key
    if (
        key is None
        or len(key.get_secret_value()) < 32
        or not authorization
        or not hmac.compare_digest(
            authorization.encode(), ("Bearer " + key.get_secret_value()).encode()
        )
    ):
        raise ApiError(401, "unauthorized", "Invalid or missing connection key.")


@router.put("/network/reports", dependencies=[Depends(require_connection_key)])
def report_connections(
    request: Request,
    body: ConnectionReport,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key", max_length=100)] = None,
) -> Acknowledgement:
    """Acknowledge unknown lines and retries identically. No ability to create a grant."""
    epoch = datetime(1970, 1, 1, tzinfo=UTC)
    now = now_utc(request)
    events = sorted((c.imsi, epoch + timedelta(microseconds=c.at_us)) for c in body.connections)
    if any(t > now for _, t in events):
        raise ApiError(422, "invalid_time", "Retry after the clock catches up.")
    if events:
        request.app.state.confirm_connections(events)
    return Acknowledgement(received=len(events))
