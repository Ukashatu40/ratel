"""The Call records page, the rating job and the route naming command on a real PostgreSQL, built
by the real migrations (ADR 0023). SQLite, which the other tests use, is more forgiving."""

from __future__ import annotations

import csv
import hashlib
import io
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.bss_money.models.catalogue import VoiceTariffEvent
from app.bss_money.repositories.ports import CallRatingRepositories
from app.bss_money.repositories.sql import (
    SqlCallRatingRepository,
    SqlCallRouteRepository,
    SqlCatalogueRepository,
)
from app.bss_money.services.call_rating import CallRatingRun, rate_calls
from app.meter_api.models import CallRecordModel
from tests.app.bss_lines.desk_helpers import PASSWORD, add_staff
from tests.app.bss_money.api.desk_postgres import Desk
from tests.app.bss_money.postgres import Database, db  # noqa: F401 - a fixture

pytestmark = pytest.mark.integration

LINE, IN_RANGE, MTN, GLO = "2348000000001", "2340000000077", "2348030000009", "2348050000007"
RECORDS = "/v1/network/call-records"
DAY = datetime.now(UTC).replace(hour=10, minute=0, second=0, microsecond=0) - timedelta(days=1)


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def desk(db: Database) -> Desk:  # noqa: F811 - the fixture
    desk = Desk(db)
    desk.app.state.settings.ratel_number_prefixes = "234000"
    desk.lines(1)
    return desk


def sign_in(desk: Desk, role: str) -> TestClient:
    email = add_staff(sessionmaker(desk.db.engine, expire_on_commit=False), role)
    client = TestClient(desk.app)
    client.headers["x-ratel-desk"] = "1"
    login = client.post("/v1/auth/login", json={"email": email, "password": PASSWORD})
    assert login.status_code == 200, login.text
    return client


def call(
    desk: Desk, name: str, frm: str, to: str, *, minute: int, talk: int | None = 61,
    reason: str = "unavailable", sip: int | None = 200, route: str | None = None,
) -> None:  # fmt: skip
    at = DAY + timedelta(minutes=minute)
    last = None if route is None else route.split(",")[-1].split("=")[0]
    with Session(desk.db.engine) as session, session.begin():
        session.add(
            CallRecordModel(
                call_id=name, from_msisdn=frm, to_msisdn=to, started_at=at,
                answered_at=None if talk is None else at + timedelta(seconds=5),
                ended_at=at + timedelta(seconds=5 + (talk or 0)),
                end_reason="completed" if talk is not None else reason, sip_code=sip,
                route_attempts=route, route=last,
            )
        )  # fmt: skip


def rate(desk: Desk) -> CallRatingRun:
    @contextmanager
    def scope() -> Iterator[CallRatingRepositories]:
        with Session(desk.db.engine) as session, session.begin():
            yield CallRatingRepositories(
                calls=SqlCallRatingRepository(session), catalogue=SqlCatalogueRepository(session)
            )

    return rate_calls(scope, own_prefixes=("234000",))


def test_the_page_the_rating_job_and_the_export_agree_on_postgres(desk: Desk) -> None:
    when = int((DAY - timedelta(days=1)).timestamp())
    with Session(desk.db.engine) as session, session.begin():
        session.add(
            VoiceTariffEvent(
                revision=2, action="approve", onnet=300, offnet=800, effective_at=when,
                approval_ref="TEST-REF", actor="staff:1", reason="test", recorded_at=when,
            )
        )  # fmt: skip
    call(desk, "out-ok", LINE, MTN, minute=1, route="ICN=200")
    call(desk, "out-503", LINE, GLO, minute=2, talk=None, sip=500, route="ICN=503")
    call(desk, "in-ok", MTN[3:], LINE, minute=3, talk=30, route="MKEL")
    call(desk, "on-ok", LINE, IN_RANGE, minute=4, talk=120)
    noc = sign_in(desk, "noc")
    days = {"first_day": str(DAY.date()), "last_day": str((DAY + timedelta(days=1)).date())}

    before = noc.get(RECORDS + "/summary", params=days).json()
    assert before["totals"] == {
        "calls": 4, "answered": 3, "seconds": 211, "rated_kobo": 0, "unrated": 4,
    }  # fmt: skip
    assert rate(desk) == CallRatingRun(handled=4, failed=0)
    assert rate(desk) == CallRatingRun(handled=0, failed=0)

    page = noc.get(RECORDS, params=days)
    assert page.status_code == 200, page.text
    by_id = {c["call_id"]: c for c in page.json()["records"]}
    assert [c["call_id"] for c in page.json()["records"]] == ["on-ok", "in-ok", "out-503", "out-ok"]
    assert [by_id["out-ok"][k] for k in ("type", "seconds", "rate_kobo_per_min", "rated_kobo")] == [
        "outgoing", 61, 800, 814,
    ]  # fmt: skip
    assert (by_id["on-ok"]["type"], by_id["on-ok"]["rated_kobo"]) == ("on_net", 600)
    assert by_id["in-ok"]["from_msisdn"] == MTN  # stored as the carrier sent it, without its 234
    found = noc.get(RECORDS, params={**days, "number": MTN}).json()["records"]
    assert [c["call_id"] for c in found] == ["in-ok", "out-ok"]
    assert (by_id["in-ok"]["type"], by_id["in-ok"]["rated_kobo"]) == ("incoming", 0)
    assert by_id["out-503"]["attempts"] == [{"carrier": "ICN", "sip_code": 503}]
    assert all(
        c["tariff_revision"] in (2, None) and c["charged_kobo"] is None for c in by_id.values()
    )
    assert [
        c["call_id"] for c in noc.get(RECORDS, params={**days, "prefix": "0805"}).json()["records"]
    ] == ["out-503"]
    health = noc.get("/v1/network/calls/summary", params={"period": "week"}).json()
    each = [(n["network"], n["outgoing"]["calls"], n["incoming"]["calls"])
            for n in health["by_network"]]  # fmt: skip
    assert each == [("mtn", 1, 1), ("glo", 1, 0)]
    for network, calls in (("mtn", ["in-ok", "out-ok"]), ("glo", ["out-503"])):
        for url, more in ((RECORDS, days), ("/v1/network/calls", {"period": "week"})):
            found = noc.get(url, params={**more, "network": network}).json()["records"]
            assert [c["call_id"] for c in found] == calls

    summary = noc.get(RECORDS + "/summary", params=days).json()
    assert [r["route"] for r in summary["routes"]] == ["ICN", "MKEL", None]
    icn = summary["routes"][0]
    assert (icn["calls"], icn["answered"], icn["seconds"], icn["rated_kobo"], icn["unrated"]) == (
        2, 1, 61, 814, 0,
    )  # fmt: skip
    assert icn["outcomes"] == [
        {"carrier_code": 503, "sip_code": 500, "end_reason": "unavailable", "calls": 1}
    ]
    assert summary["totals"]["rated_kobo"] == 814 + 600

    body = {**days, "reason": "integration test"}
    assert noc.post(RECORDS + "/export", json=body).status_code == 403
    assert desk.admin.post(RECORDS + "/export", json=body).status_code == 403
    file = sign_in(desk, "auditor").post(RECORDS + "/export", json=body)
    assert file.status_code == 200, file.text
    rows = list(csv.reader(io.StringIO(file.content.decode())))
    assert [r[-2:] for r in rows[1:-1]] == [
        ["out-ok", "mtn"], ["out-503", "glo"], ["in-ok", "mtn"], ["on-ok", ""],
    ]  # fmt: skip
    assert rows[-1] == ["#rows", "4"]
    digest = hashlib.sha256(file.content).hexdigest()
    # The append-only audit table took the line, with the reason and the checksum.
    logged = desk.db.rows(
        "SELECT action, reason, detail FROM desk_audit WHERE area = 'report' ORDER BY id"
    )
    assert logged == [
        (
            "call_records_exported",
            "integration test",
            f"{days['first_day']} to {days['last_day']}, no filters, 4 rows, sha256 {digest}",
        )
    ]


def test_wrong_numbers_are_told_apart_on_postgres(desk: Desk) -> None:
    dialled = {
        "8090000009": "no_zero", "0806000009": "too_few_digits", "+23400000051": "too_few_digits",
        "+23408030000009": "too_many_digits", "080300000091": "too_many_digits",
        "0700482666328": None, "+447000000001": None, MTN: None,
    }  # fmt: skip
    for minute, number in enumerate(dialled):
        call(desk, number, LINE, number, minute=minute, talk=None, sip=500)
    call(desk, "offered", LINE, "8090000009", minute=20, talk=None, sip=500, route="ICN=503")
    noc = sign_in(desk, "noc")
    week = {"period": "week"}
    found = {c["call_id"]: c for c in noc.get("/v1/network/calls", params=week).json()["records"]}
    assert {n: found[n]["wrong_number"] for n in dialled} == dialled
    assert (found["offered"]["type"], found["offered"]["wrong_number"]) == ("outgoing", None)
    days = {"first_day": str(DAY.date()), "last_day": str((DAY + timedelta(days=1)).date())}
    page = noc.get(RECORDS, params={**days, "type": "wrong_number"}).json()["records"]
    assert {c["call_id"] for c in page} == {n for n, wrong in dialled.items() if wrong}


def test_old_outgoing_calls_are_named_on_postgres(desk: Desk) -> None:
    call(desk, "old-out", LINE, MTN, minute=1)
    call(desk, "old-out-failed", IN_RANGE, GLO, minute=2, talk=None)
    call(desk, "old-in", MTN, LINE, minute=3)
    call(desk, "misdialled", LINE, "234803000000", minute=4, talk=None, reason="failed")
    call(desk, "named", LINE, MTN, minute=5, route="MKEL=200")
    start, end = DAY - timedelta(days=1), DAY + timedelta(days=1)
    with Session(desk.db.engine) as session, session.begin():
        repo = SqlCallRouteRepository(session)
        assert repo.without_route(start, end, ("234000",)).by_end_reason == {
            "completed": 1, "unavailable": 1,
        }  # fmt: skip
        assert repo.name_route(start, end, ("234000",), "ICN") == 2
        assert repo.without_route(start, end, ("234000",)).calls == 0
    found = desk.db.rows("SELECT call_id, route, route_attempts FROM call_record ORDER BY call_id")
    assert found == [
        ("misdialled", None, None),
        ("named", "MKEL", "MKEL=200"),
        ("old-in", None, None),
        ("old-out", "ICN", "ICN"),
        ("old-out-failed", "ICN", "ICN"),
    ]


def test_the_rating_table_comes_and_goes_with_its_migration(db: Database) -> None:  # noqa: F811
    assert db.scalar("SELECT to_regclass('call_rating') IS NOT NULL") is True
    db.alembic("downgrade", "5d20c7e9ab14")
    assert db.scalar("SELECT to_regclass('call_rating') IS NOT NULL") is False
    assert db.scalar("SELECT to_regclass('call_record') IS NOT NULL") is True
    db.alembic("upgrade", "head")
    assert db.scalar("SELECT count(*) FROM call_rating") == 0
