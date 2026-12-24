"""RatelDesk's Stock tab over HTTP: SIMs and numbers, read by anyone who may read stock, added by
admins only, all or nothing, safe to send again, and never a key or an identifier in a log.

Synthetic identifiers only: the ranges and numbers below belong to no real SIM or person.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.bss_lines.models.lines import Number, Sim
from app.bss_lines.models.staff import DeskAudit
from app.db import Base
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in

RANGE = "2347009990"  # a synthetic range of our own for these tests
OURS = [f"{RANGE}{n:03d}" for n in range(5)]
OTHER = "2348031234567"
SIMS = [
    {"iccid": "892340000099900001", "imsi": "621009999900001", "batch": "TEST-A"},
    {"iccid": "892340000099900002", "imsi": "621009999900002", "batch": "TEST-A"},
]


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)


@pytest.fixture
def app(factory: sessionmaker[Session]) -> FastAPI:
    app = make_app(factory)
    app.state.settings = app.state.settings.model_copy(update={"ratel_number_prefixes": RANGE})
    return app


@pytest.fixture
def admin(app: FastAPI, factory: sessionmaker[Session]) -> TestClient:
    return signed_in(app, add_staff(factory, "admin"))


@pytest.fixture
def care(app: FastAPI, factory: sessionmaker[Session]) -> TestClient:
    return signed_in(app, add_staff(factory, "agent"))


def _count(factory: sessionmaker[Session], model: type[Sim] | type[Number]) -> int:
    with factory() as s:
        return s.scalar(select(func.count()).select_from(model)) or 0


# ---- Numbers


def test_an_admin_adds_numbers_and_the_same_list_again_changes_nothing(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    first = admin.post("/v1/stock/numbers/import", json={"numbers": OURS[:3]})
    assert first.status_code == 200, first.text
    assert first.json() == {"added": 3, "skipped": 0}
    again = admin.post("/v1/stock/numbers/import", json={"numbers": OURS[:4]})
    assert again.json() == {"added": 1, "skipped": 3}
    with factory() as s:
        assert {n.state for n in s.scalars(select(Number))} == {"available"}
    assert _count(factory, Number) == 4


def test_a_number_outside_our_ranges_adds_nothing_and_is_not_named(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    r = admin.post("/v1/stock/numbers/import", json={"numbers": [OURS[0], OTHER]})
    assert r.status_code == 422
    assert "1 number(s) are outside" in r.json()["error"]["message"]
    assert OTHER not in r.text
    assert _count(factory, Number) == 0


def test_a_number_twice_in_the_list_adds_nothing(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    r = admin.post("/v1/stock/numbers/import", json={"numbers": [OURS[0], OURS[0]]})
    assert r.status_code == 422
    assert _count(factory, Number) == 0


@pytest.mark.parametrize("bad", ["07009990001", "+2347009990001", "234700999000", "x"])
def test_a_number_not_in_the_stored_form_is_refused(admin: TestClient, bad: str) -> None:
    assert admin.post("/v1/stock/numbers/import", json={"numbers": [bad]}).status_code == 422


def test_with_no_ranges_set_no_number_can_be_added(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session]
) -> None:
    app.state.settings = app.state.settings.model_copy(update={"ratel_number_prefixes": ""})
    r = admin.post("/v1/stock/numbers/import", json={"numbers": OURS[:1]})
    assert r.status_code == 409
    assert "RATEL_NUMBER_PREFIXES" in r.json()["error"]["message"]
    assert _count(factory, Number) == 0


def test_customer_care_may_read_stock_but_not_add_to_it(care: TestClient) -> None:
    assert care.post("/v1/stock/numbers/import", json={"numbers": OURS[:1]}).status_code == 403
    assert care.post("/v1/stock/sims/import", json={"sims": SIMS}).status_code == 403
    assert care.get("/v1/stock/numbers/inventory").status_code == 200
    assert care.get("/v1/stock/sims/summary").status_code == 200


def test_the_inventory_finds_a_number_as_people_type_it_and_counts_each_state(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    admin.post("/v1/stock/numbers/import", json={"numbers": OURS})
    with factory() as s, s.begin():
        s.get_one(Number, OURS[1]).state = "in_use"
        s.get_one(Number, OURS[2]).state = "quarantined"

    everything = admin.get("/v1/stock/numbers/inventory").json()
    assert everything["counts"] == {"all": 5, "available": 3, "in_use": 1, "quarantined": 1}
    assert everything["total"] == 5
    assert [i["msisdn"] for i in everything["items"]] == OURS

    national = "0" + OURS[1][3:]  # 0700 999 0001, as dialled
    found = admin.get("/v1/stock/numbers/inventory", params={"q": national}).json()
    assert found["items"] == [{"msisdn": OURS[1], "state": "in_use"}]
    assert found["counts"]["all"] == 1

    in_use = admin.get("/v1/stock/numbers/inventory", params={"state": "in_use"}).json()
    assert in_use["total"] == 1 and in_use["counts"]["all"] == 5

    page_two = admin.get("/v1/stock/numbers/inventory", params={"page": 2, "page_size": 2}).json()
    assert [i["msisdn"] for i in page_two["items"]] == OURS[2:4]


# ---- SIMs


def test_an_admin_imports_sims_and_the_same_list_again_changes_nothing(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    first = admin.post("/v1/stock/sims/import", json={"sims": SIMS})
    assert first.status_code == 200, first.text
    assert first.json() == {"added": 2, "skipped": 0}
    assert admin.post("/v1/stock/sims/import", json={"sims": SIMS}).json() == {
        "added": 0,
        "skipped": 2,
    }
    with factory() as s:
        assert {x.state for x in s.scalars(select(Sim))} == {"in_stock"}


def test_a_sim_that_clashes_with_stock_adds_nothing(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    admin.post("/v1/stock/sims/import", json={"sims": SIMS[:1]})
    # A new ICCID with an IMSI already in stock, next to a good SIM: neither goes in.
    clash = {**SIMS[1], "iccid": "892340000099900009", "imsi": SIMS[0]["imsi"]}
    r = admin.post("/v1/stock/sims/import", json={"sims": [clash, SIMS[1]]})
    assert r.status_code == 409
    assert SIMS[0]["imsi"] not in r.text
    assert _count(factory, Sim) == 1


def test_a_key_in_the_body_is_refused_before_anything_is_stored(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    with_key = [{**SIMS[0], "ki": "0" * 32}]
    r = admin.post("/v1/stock/sims/import", json={"sims": with_key})
    assert r.status_code == 422
    assert "0" * 32 not in r.text
    assert _count(factory, Sim) == 0


def test_the_same_sim_twice_in_the_list_adds_nothing(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    r = admin.post("/v1/stock/sims/import", json={"sims": [SIMS[0], SIMS[0]]})
    assert r.status_code == 422
    assert _count(factory, Sim) == 0


def test_the_summary_and_the_batches_count_each_state(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    admin.post("/v1/stock/sims/import", json={"sims": SIMS})
    newer = {"iccid": "892340000099900003", "imsi": "621009999900003", "batch": "TEST-B"}
    admin.post("/v1/stock/sims/import", json={"sims": [newer]})
    with factory() as s, s.begin():
        s.get_one(Sim, SIMS[0]["iccid"]).state = "in_use"
        later = datetime.now(UTC) + timedelta(minutes=5)
        s.get_one(Sim, newer["iccid"]).created_at = later

    assert admin.get("/v1/stock/sims/summary").json() == {
        "in_stock": 2,
        "in_use": 1,
        "retired": 0,
    }
    batches = admin.get("/v1/stock/sims/batches").json()["batches"]
    assert [(b["batch"], b["total"], b["in_stock"], b["in_use"]) for b in batches] == [
        ("TEST-B", 1, 1, 0),
        ("TEST-A", 2, 1, 1),
    ]


def test_logs_say_who_and_how_many_never_which(
    admin: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level("DEBUG"):
        admin.post("/v1/stock/numbers/import", json={"numbers": OURS[:2]})
        admin.post("/v1/stock/sims/import", json={"sims": SIMS})
    logged = " ".join(
        r.getMessage() + str(r.__dict__) for r in caplog.records if r.name.startswith("ratel")
    )
    assert "stock.numbers_added" in logged and "stock.sims_added" in logged
    for value in [*OURS[:2], *(v for s in SIMS for v in (s["iccid"], s["imsi"]))]:
        assert value not in logged


def test_an_import_that_adds_something_is_in_the_audit_log_as_counts(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    for _ in range(2):  # the second time adds nothing, so it is not a change
        admin.post("/v1/stock/numbers/import", json={"numbers": OURS[:2]})
        admin.post("/v1/stock/sims/import", json={"sims": SIMS})
    with factory() as session:
        rows = session.scalars(select(DeskAudit).where(DeskAudit.area == "stock")).all()
    assert [(r.action, r.actor, r.detail) for r in rows] == [
        ("numbers_added", "staff:1", "2 added, 0 already in stock"),
        ("sims_added", "staff:1", f"{len(SIMS)} added, 0 already in stock"),
    ]
