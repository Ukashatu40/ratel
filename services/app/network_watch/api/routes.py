"""The network page's routes (ADR 0014).

- `POST /v1/network/reports`: a network VM's collector pushes what it sees, every 30 seconds. Its
  key says which VM it is (NETWORK_COLLECTOR_KEYS), so one VM cannot report for another.
- `GET /v1/network`: RatelDesk's Network page, for staff whose role holds `view_network`.

Nothing here changes the network, and nothing here is a customer's data.
"""

from __future__ import annotations

import hmac
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.bss_lines.api.deps import now_utc, require
from app.bss_lines.domain.staff import Permission
from app.bss_lines.repositories.desk_ports import StaffRecord
from app.network_watch.domain.reports import Host, Report, ServiceState, parse_sites
from app.network_watch.repositories.ports import NetworkScope
from app.network_watch.services import network
from common.errors import ApiError
from common.timeutil import from_epoch, to_epoch

router = APIRouter(prefix="/v1")

Viewer = Annotated[StaffRecord, Depends(require(Permission.VIEW_NETWORK))]
OptionalKey = Annotated[str | None, Header(alias="Idempotency-Key", min_length=1, max_length=100)]
Name = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9@._:-]+$")]


def _whole_number(value: object) -> object:
    """JSON integers only (5 or 5.0), never true/false or "5": the contract says integer."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ValueError("must be an integer")
    if isinstance(value, float) and not value.is_integer():
        raise ValueError("must be an integer")
    return int(value)


def _whole_or_null(value: object) -> object:
    return None if value is None else _whole_number(value)


Whole = Annotated[int, BeforeValidator(_whole_number)]
WholeOrNull = Annotated[int | None, BeforeValidator(_whole_or_null)]

_UNAUTHORIZED = ApiError(
    401, "unauthorized", "Invalid or missing API key.", headers={"WWW-Authenticate": "Bearer"}
)


class ServiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    state: Annotated[str, Field(min_length=1, max_length=32, pattern=r"^[A-Za-z0-9 ._()-]+$")]


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    taken_at: Whole = Field(ge=0, le=4_102_444_800)  # epoch seconds, before 2100
    # Any name: one this VM does not report is left out and logged (domain clean_report).
    counters: dict[str, WholeOrNull] = Field(default_factory=dict, max_length=20)
    services: list[ServiceIn] = Field(default_factory=list, max_length=40)
    enbs: list[Annotated[str, Field(max_length=45)]] | None = Field(default=None, max_length=200)


class ReportOut(BaseModel):
    kept: bool


class HostOut(BaseModel):
    host: str
    reported_at: int | None
    stale: bool
    services: list[ServiceIn]


class EnbOut(BaseModel):
    address: str
    site: str | None
    up: bool | None
    since: int | None
    last_seen: int | None


class VolteDropOut(BaseModel):
    from_count: int
    lowest: int
    since: int


class NetworkOut(BaseModel):
    generated_at: int
    hosts: list[HostOut]
    enbs: list[EnbOut]
    counters: dict[str, int | None]
    volte_drop: VolteDropOut | None = None


def _scope(request: Request) -> NetworkScope:
    scope: NetworkScope = request.app.state.network_scope
    return scope


def require_collector_key(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> Host:
    """The VM whose key this is (401 for any other). Every configured key is compared, in
    constant time, so the answer takes as long for a wrong key as for a right one."""
    if not authorization or not authorization.startswith("Bearer "):
        raise _UNAUTHORIZED
    token = authorization.removeprefix("Bearer ").strip().encode()
    found: Host | None = None
    for host, key in request.app.state.settings.network_collector_keys_value.items():
        if hmac.compare_digest(token, key.encode()):
            found = Host(host)
    if not token or found is None:
        raise _UNAUTHORIZED
    return found


Collector = Annotated[Host, Depends(require_collector_key)]


@router.post("/network/reports", response_model=ReportOut)
def post_report(
    request: Request, body: ReportIn, host: Collector, _key: OptionalKey = None
) -> ReportOut:
    """Keep a VM's report. An older report than the one kept is ignored (kept: false)."""
    report = Report(
        host=host,
        taken_at=from_epoch(body.taken_at),
        counters=dict(body.counters),
        services=tuple(ServiceState(s.name, s.state) for s in body.services),
        enbs=None if body.enbs is None else frozenset(body.enbs),
    )
    return ReportOut(kept=network.record_report(_scope(request), report, now_utc(request)))


def _epoch(value: datetime | None) -> int | None:
    return None if value is None else to_epoch(value)


@router.get("/network", response_model=NetworkOut)
def get_network(request: Request, _staff: Viewer) -> NetworkOut:
    """The Network page: each VM's last report and services, eNBs by site, and the counters."""
    now = now_utc(request)
    view = network.network_view(
        _scope(request), parse_sites(request.app.state.settings.network_sites), now
    )
    return NetworkOut(
        generated_at=to_epoch(now),
        hosts=[
            HostOut(
                host=h.host.value,
                reported_at=_epoch(h.reported_at),
                stale=h.stale,
                services=[ServiceIn(name=s.name, state=s.state) for s in h.services],
            )
            for h in view.hosts
        ],
        enbs=[
            EnbOut(
                address=e.address,
                site=e.site,
                up=e.up,
                since=_epoch(e.since),
                last_seen=_epoch(e.last_seen),
            )
            for e in view.enbs
        ],
        counters=view.counters,
        volte_drop=None
        if view.volte_drop is None
        else VolteDropOut(
            from_count=view.volte_drop.from_count,
            lowest=view.volte_drop.lowest,
            since=to_epoch(view.volte_drop.since),
        ),
    )
