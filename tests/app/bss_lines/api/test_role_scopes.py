"""What each role may read and change, over HTTP (ADR 0014).

The permission is checked before anything is looked up, so a role that may not read something gets
403 even for an id that does not exist; a role that may gets past the check (200, 404 or 422, never
403). The table below is the scope of each role; `domain/staff.py` holds the rules.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.domain.staff import Role, permissions_of
from app.db import Base
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in
from tests.app.bss_money.sqlite_database import sqlite_engine

# (route, the permission it needs)
READS = [
    ("/v1/customers", "read_customers"),
    ("/v1/customers/1", "read_customers"),
    ("/v1/customers/1/history", "read_customers"),
    ("/v1/lines", "read_lines"),
    ("/v1/lines/1", "read_lines"),
    ("/v1/lines/1/history", "read_lines"),
    ("/v1/lines/1/allowance", "read_lines"),
    ("/v1/lines/1/usage", "read_lines"),
    ("/v1/lines/1/receipts", "read_finance"),
    ("/v1/lines/1/wallet", "read_finance"),  # money
    ("/v1/lines/1/calls", "read_customers"),  # who called whom: the customer records' rule
    ("/v1/plans", "read_catalogue"),
    ("/v1/catalogue", "read_catalogue"),
    ("/v1/stock/sims", "read_stock"),
    ("/v1/stock/sims/summary", "read_stock"),
    ("/v1/stock/sims/batches", "read_stock"),
    ("/v1/stock/numbers/inventory", "read_stock"),
    ("/v1/voucher-batches", "read_stock"),
    ("/v1/ledger", "read_finance"),
    ("/v1/wallet/summary", "read_finance"),
    ("/v1/dashboard", "read_finance"),
    ("/v1/staff", "read_staff"),
    ("/v1/audit", "read_staff"),
    ("/v1/network/calls", "read_calls"),  # everyone's calls (ADR 0021)
    ("/v1/network/calls/summary", "read_calls"),
    ("/v1/network/call-records", "read_calls"),  # with their carrier and cost (ADR 0023)
    ("/v1/network/call-records/summary", "read_calls"),
]


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "roles.db"))
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def _client(factory: sessionmaker[Session], role: Role) -> TestClient:
    return signed_in(make_app(factory), add_staff(factory, role.value))


@pytest.mark.parametrize("role", list(Role))
def test_each_role_reads_exactly_what_its_permissions_allow(
    factory: sessionmaker[Session], role: Role
) -> None:
    client = _client(factory, role)
    held = set(permissions_of(role))
    for route, needs in READS:
        status = client.get(route).status_code
        if needs in held:
            assert status != 403, f"{role}: {route} refused"
        else:
            assert status == 403, f"{role}: {route} answered {status}"


def test_the_signed_in_role_and_its_permissions_come_with_me(
    factory: sessionmaker[Session],
) -> None:
    me = _client(factory, Role.NOC).get("/v1/auth/me").json()
    assert me["role"] == "noc"
    assert me["permissions"] == [
        "read_calls",
        "read_catalogue",
        "read_lines",
        "view_device_location",
        "view_network",
    ]


@pytest.mark.parametrize("role", [Role.NOC, Role.AUDITOR])
def test_noc_and_auditors_change_nothing(factory: sessionmaker[Session], role: Role) -> None:
    client = _client(factory, role)
    key = {"Idempotency-Key": "k1"}
    attempts = [
        client.post("/v1/customers", json={}, headers=key),
        client.post("/v1/lines", json={}, headers=key),
        client.post("/v1/lines/1/suspend", json={"reason": "test"}, headers=key),
        client.post(
            "/v1/lines/1/renewal",
            json={"plan_id": 1, "price_kobo": 70000, "version": 0, "enabled": True},
            headers=key,
        ),
        client.post("/v1/lines/1/terminate", json={"reason": "test"}, headers=key),
        client.post("/v1/voucher-batches", json={}, headers=key),
        client.post("/v1/stock/sims/import", json={}, headers=key),
        client.post("/v1/stock/numbers/import", json={}, headers=key),
        client.put("/v1/catalogue/settings", json={}, headers=key),
        client.post("/v1/staff", json={}, headers=key),
        client.post("/v1/staff/1/access", json={}, headers=key),
        client.post("/v1/staff/1/password-reset", json={}, headers=key),
    ]
    assert [r.status_code for r in attempts] == [403] * len(attempts)


def test_every_route_in_the_table_exists_and_needs_a_session(
    factory: sessionmaker[Session],
) -> None:
    anonymous = TestClient(make_app(factory))
    assert {route: anonymous.get(route).status_code for route, _ in READS} == {
        route: 401 for route, _ in READS
    }
