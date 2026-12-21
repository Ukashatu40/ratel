"""`GET /v1/data-blocks`: the lines whose internet core-up must stop (ADR 0016).

Read by the RatelMeter agent on core-up in gate mode, with the RatelMeter API key (the same key as
`/v1/usage`). The proxy lets only core-up and the office reach it. It lists IMSIs only: core-up
turns them into addresses with RatelLink's assignments, which it already reads for metering.
"""

from __future__ import annotations

import asyncio
import hmac
from threading import Lock
from typing import Annotated, cast
from uuid import uuid4

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.api.deps import get_settings
from app.bss_lines.domain.data_gate import block_version
from app.bss_lines.repositories.data_gate_sql import stopped_imsis
from app.config import Settings
from common.errors import ApiError

router = APIRouter(prefix="/v1", tags=["RatelMeter"])


class GateChanges:
    """Wake the gate after a purchase. The full block list remains authoritative.

    One instance per app process. A restart changes the prefix. A missed wake-up
    (including during a rolling switch) is covered by the regular meter poll.
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._prefix = uuid4().hex
        self._revision = 0

    def purchased(self) -> None:
        # Runs in a request worker after commit. Never call the gateway from billing.
        with self._lock:
            self._revision += 1

    def cursor(self) -> str:
        with self._lock:
            return f"{self._prefix}-{self._revision}"

    async def wait(self, previous: str, seconds: float = 15) -> str:
        # No SQL session, worker thread or per-purchase queue during the long poll.
        # Compare a retained cursor so purchases between requests are seen too.
        deadline = asyncio.get_running_loop().time() + seconds
        while (current := self.cursor()) == previous:
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                break
            await asyncio.sleep(min(remaining, 0.1))
        return current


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


def _snapshot(factory: sessionmaker[Session]) -> DataBlockList:
    with factory() as session, session.begin():
        imsis = stopped_imsis(session)
    return DataBlockList(version=block_version(imsis), count=len(imsis), imsis=imsis)


@router.get(
    "/data-blocks",
    operation_id="meter_get_data_blocks",
    summary="The lines whose internet core-up must stop.",
    dependencies=[Depends(require_meter_key)],
    response_model=DataBlockList,
    responses={204: {"description": "Refresh cursor only, no subscriber data."}},
)
async def get_data_blocks(
    request: Request,
    response: Response,
    watch: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
) -> DataBlockList | Response:
    if watch is not None:
        changes: GateChanges = request.app.state.gate_changes
        cursor = await changes.wait(watch)
        return Response(
            status_code=204,
            headers={"Cache-Control": "no-store", "X-Ratel-Gate-Cursor": cursor},
        )
    response.headers["Cache-Control"] = "no-store"
    return await run_in_threadpool(
        _snapshot, cast(sessionmaker[Session], request.app.state.session_factory)
    )
