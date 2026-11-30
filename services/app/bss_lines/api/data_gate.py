"""`GET /v1/data-blocks`: the lines whose internet core-up must stop (ADR 0016).

Read by the RatelMeter agent on core-up in gate mode, with the RatelMeter API key (the same key as
`/v1/usage`). The proxy lets only core-up and the office reach it. It lists IMSIs only: core-up
turns them into addresses with RatelLink's assignments, which it already reads for metering.
"""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Response
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from app.bss_lines.api.deps import get_db, get_settings
from app.bss_lines.domain.data_gate import block_version
from app.bss_lines.repositories.data_gate_sql import stopped_imsis
from app.config import Settings
from common.errors import ApiError

router = APIRouter(prefix="/v1", tags=["RatelMeter"])


class DataBlockList(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    count: int
    imsis: list[str]


def require_meter_key(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> None:
    """The RatelMeter API key, compared in constant time. No key configured: nobody gets in."""
    expected = settings.meter_api_key_value
    token = (authorization or "").removeprefix("Bearer ").strip()
    if (
        expected is None
        or not (authorization or "").startswith("Bearer ")
        or not token
        or not hmac.compare_digest(token.encode(), expected.encode())
    ):
        raise ApiError(
            401,
            "unauthorized",
            "Invalid or missing API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )


@router.get(
    "/data-blocks",
    operation_id="meter_get_data_blocks",
    summary="The lines whose internet core-up must stop.",
    dependencies=[Depends(require_meter_key)],
    response_model=DataBlockList,
)
def get_data_blocks(
    session: Annotated[Session, Depends(get_db)], response: Response
) -> DataBlockList:
    imsis = stopped_imsis(session)
    response.headers["Cache-Control"] = "no-store"
    return DataBlockList(version=block_version(imsis), count=len(imsis), imsis=imsis)
