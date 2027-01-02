"""The Call records page over HTTP (ADR 0023): the calls, the figures per carrier, the export."""

from __future__ import annotations

import csv
import hashlib
import io
import logging
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.models.staff import DeskAudit
from app.bss_money.domain.call_records import EXPORT_COLUMNS
from app.bss_money.models.catalogue import CallCharge, CallRating
from app.db import Base
from app.meter_api.models import CallRecordModel
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in, utc
from tests.app.bss_money.sqlite_database import sqlite_engine

NOW = utc(2026, 12, 31, 12, 0, 30)  # 13:00 in Lagos
OURS, OURS2, OTHER, OTHER2 = "2340000000001", "2340000000002", "2348030000009", "2348050000007"
RECORDS = "/v1/network/call-records"
SUMMARY, EXPORT = RECORDS + "/summary", RECORDS + "/export"


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "records.db"))
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def client_for(factory: sessionmaker[Session], role: str) -> TestClient:
    app = make_app(factory, clock=lambda: NOW)
    app.state.settings.ratel_number_prefixes = "234000"
    return signed_in(app, add_staff(factory, role))


@pytest.fixture
def noc(factory: sessionmaker[Session]) -> TestClient:
    return client_for(factory, "noc")


@pytest.fixture
def auditor(factory: sessionmaker[Session]) -> TestClient:
    return client_for(factory, "auditor")


def get(client: TestClient, url: str, **params: Any) -> dict[str, Any]:
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def call(
    factory: sessionmaker[Session], name: str, frm: str, to: str, *, ago: int,
    talk: int | None = None, reason: str = "completed", sip: int | None = 200,
    route: str | None = None, rated: tuple[int, int, int | None] | None = None,
    charged: int | None = None,
) -> None:  # fmt: skip
    """A call that started `ago` seconds before NOW. `talk`: answered seconds, None if never.
    `route`: the trunk's list of attempts. `rated`: (rate, cost, tariff revision)."""
    started = NOW - timedelta(seconds=ago)
    answered = None if talk is None else started + timedelta(seconds=5)
    ended = started + timedelta(seconds=5 + (talk or 0))
    last = None if route is None else route.split(",")[-1].split("=")[0]
    with factory() as session, session.begin():
        row = CallRecordModel(
            call_id=name, from_msisdn=frm, to_msisdn=to, started_at=started, answered_at=answered,
            ended_at=ended, end_reason=reason if talk is None else "completed", sip_code=sip,
            route_attempts=route, route=last,
        )  # fmt: skip
        session.add(row)
        session.flush()
        if rated is not None:
            rate, cost, revision = rated
            session.add(
                CallRating(
                    call_record_id=row.id, seconds=talk or 0, rate_kobo_per_min=rate,
                    rated_kobo=cost, tariff_revision=revision,
                )
            )  # fmt: skip
        if charged is not None:
            session.add(
                CallCharge(
                    call_record_id=row.id, line_id=None, seconds=talk or 0, on_net=False,
                    rate_kobo_per_min=800, charged_kobo=charged, uncovered_kobo=0,
                )
            )  # fmt: skip


def a_day_of_calls(factory: sessionmaker[Session]) -> None:
    call(factory, "out-ok", OURS, OTHER, ago=600, talk=61, route="ICN=200", rated=(800, 814, 5),
         charged=814)  # fmt: skip
    call(factory, "out-503", OURS, OTHER, ago=500, reason="unavailable", sip=500, route="ICN=503",
         rated=(800, 0, 5))  # fmt: skip
    call(factory, "out-503b", OURS2, OTHER2, ago=400, reason="unavailable", sip=500,
         route="ICN=503")  # fmt: skip
    call(factory, "out-busy", OURS, OTHER, ago=300, reason="declined", sip=486, route="ICN=486")
    call(factory, "in-ok", OTHER, OURS, ago=200, talk=30, route="MKEL", rated=(0, 0, None))
    call(factory, "on-ok", OURS, OURS2, ago=100, talk=120, rated=(300, 600, 5))


def test_a_call_comes_with_its_carrier_its_attempts_its_cost_and_what_was_charged(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    a_day_of_calls(factory)
    body = get(noc, RECORDS)
    assert [c["call_id"] for c in body["records"]] == [
        "on-ok", "in-ok", "out-busy", "out-503b", "out-503", "out-ok",
    ]  # fmt: skip
    assert body["next_cursor"] is None
    by_id = {c["call_id"]: c for c in body["records"]}
    start = int(NOW.timestamp()) - 600
    assert by_id["out-ok"] == {
        "call_id": "out-ok", "from_msisdn": OURS, "to_msisdn": OTHER, "type": "outgoing",
        "started_at": start, "answered_at": start + 5, "ended_at": start + 66,
        "end_reason": "completed", "sip_code": 200, "route": "ICN",
        "attempts": [{"carrier": "ICN", "sip_code": 200}], "seconds": 61,
        "rate_kobo_per_min": 800, "rated_kobo": 814, "tariff_revision": 5, "charged_kobo": 814,
        "network": "mtn", "wrong_number": None,
    }  # fmt: skip
    # The carrier's own code is kept beside the one the call server saw.
    assert (by_id["out-503"]["sip_code"], by_id["out-503"]["attempts"]) == (
        500, [{"carrier": "ICN", "sip_code": 503}],
    )  # fmt: skip
    assert by_id["in-ok"]["attempts"] == [{"carrier": "MKEL", "sip_code": None}]
    assert (by_id["on-ok"]["route"], by_id["on-ok"]["attempts"]) == (None, [])
    # Not rated yet and not charged: unknown, never zero.
    unrated = by_id["out-503b"]
    assert [unrated[k] for k in ("rate_kobo_per_min", "rated_kobo", "charged_kobo")] == [None] * 3
    assert {n: c["network"] for n, c in by_id.items() if n != "out-ok"} == {
        "on-ok": None, "in-ok": "mtn", "out-busy": "mtn", "out-503b": "glo", "out-503": "mtn",
    }  # fmt: skip
    assert by_id["on-ok"]["charged_kobo"] is None and by_id["on-ok"]["rated_kobo"] == 600


def ids(client: TestClient, **params: Any) -> list[str]:
    return [c["call_id"] for c in get(client, RECORDS, **params)["records"]]


def test_the_filters_narrow_the_calls(noc: TestClient, factory: sessionmaker[Session]) -> None:
    a_day_of_calls(factory)
    assert ids(noc, route="ICN") == ["out-busy", "out-503b", "out-503", "out-ok"]
    assert ids(noc, route="MKEL") == ["in-ok"]
    assert ids(noc, route="none") == ["on-ok"]
    assert ids(noc, type="incoming") == ["in-ok"]
    assert ids(noc, type="on_net") == ["on-ok"]
    assert ids(noc, network="mtn") == ["in-ok", "out-busy", "out-503", "out-ok"]
    assert ids(noc, network="mtn", type="incoming") == ["in-ok"]
    assert ids(noc, network="glo") == ["out-503b"] and ids(noc, network="airtel") == []
    assert get(noc, SUMMARY, network="mtn")["totals"]["calls"] == 4
    assert ids(noc, end_reason=["unavailable", "declined"]) == ["out-busy", "out-503b", "out-503"]
    assert ids(noc, route="ICN", end_reason="completed") == ["out-ok"]
    # A whole number in either form, the end of one, or the beginning of one.
    assert ids(noc, number="08050000007") == ["out-503b"]
    assert ids(noc, number="0002") == ["on-ok", "out-503b"]
    assert ids(noc, prefix="0805") == ["out-503b"]
    assert ids(noc, prefix="234803") == ["in-ok", "out-busy", "out-503", "out-ok"]
    assert ids(noc, prefix="0701") == []


def test_a_caller_the_carrier_sent_as_ten_digits_is_whole_on_the_page_and_in_the_file(
    auditor: TestClient, factory: sessionmaker[Session]
) -> None:
    short, full = "8090000009", "2348090000009"
    call(factory, "in", short, OURS, ago=100, talk=30, route="ICN")
    (record,) = get(auditor, RECORDS)["records"]
    assert (record["from_msisdn"], record["network"]) == (full, "t2")
    for found in ({"number": "0" + short}, {"prefix": "0809"}, {"prefix": "234809"}):
        assert ids(auditor, **found) == ["in"], found
    assert ids(auditor, prefix="0803") == []
    rows = list(csv.reader(io.StringIO(export(auditor).content.decode())))
    assert (rows[1][3], rows[1][-1]) == (full, "t2")


def test_a_wrong_number_is_named_on_the_page_and_in_the_file(
    auditor: TestClient, factory: sessionmaker[Session]
) -> None:
    call(factory, "wrong", OURS, "8090000009", ago=100, reason="unavailable", sip=500)
    (record,) = get(auditor, RECORDS, type="wrong_number")["records"]
    assert [record[k] for k in ("type", "wrong_number", "network", "route")] == [
        "wrong_number", "no_zero", None, None,
    ]  # fmt: skip
    rows = list(csv.reader(io.StringIO(export(auditor, type="wrong_number").content.decode())))
    cells = dict(zip(rows[0], rows[1], strict=True))
    assert (cells["direction"], cells["network"], cells["to"]) == ("wrong_number", "", "8090000009")


def test_days_are_whole_lagos_days(noc: TestClient, factory: sessionmaker[Session]) -> None:
    # 23:30 UTC on the 29th is 00:30 on the 30th in Lagos; 22:59 UTC is still the 29th there.
    midnight = int((NOW - utc(2026, 12, 29, 23, 0, 0)).total_seconds())
    call(factory, "the-30th", OURS, OTHER, ago=midnight - 1800, talk=10)
    call(factory, "the-29th", OURS, OTHER, ago=midnight + 60, talk=10)
    call(factory, "long-ago", OURS, OTHER, ago=40 * 86400, talk=10)
    assert ids(noc, first_day="2026-12-30", last_day="2026-12-30") == ["the-30th"]
    assert ids(noc, first_day="2026-12-29", last_day="2026-12-29") == ["the-29th"]
    assert ids(noc) == ["the-30th", "the-29th"]  # today and the six days before
    assert ids(noc, first_day="2026-11-01", last_day="2026-12-31") == [
        "the-30th", "the-29th", "long-ago",
    ]  # fmt: skip


def test_pages_follow_one_another_without_a_gap_or_a_repeat(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    for n in range(120):  # two share every second, so the call id decides within one
        call(factory, f"c{n:03d}", OURS, OTHER, ago=1000 - n // 2, talk=1)
    seen: list[str] = []
    cursor = None
    for _ in range(4):
        body = get(noc, RECORDS, **({"cursor": cursor} if cursor else {}))
        seen += [c["call_id"] for c in body["records"]]
        cursor = body["next_cursor"]
        if cursor is None:
            break
    assert seen == [f"c{n:03d}" for n in range(119, -1, -1)]


@pytest.mark.parametrize(
    "params",
    [
        {"number": "0803", "prefix": "0803"},
        {"first_day": "2026-12-31", "last_day": "2026-12-30"},
        {"first_day": "2026-01-01", "last_day": "2026-12-31"},
        {"first_day": "0001-01-01"},
        {"last_day": "9999-12-31"},
        {"first_day": "yesterday"},
        {"route": "IC N"},
        {"prefix": "803"},
        {"number": "08A"},
        {"end_reason": "busy"},
        {"type": "roaming"},
        {"network": "vodafone"},
        {"cursor": "not-a-cursor"},
    ],
)
def test_what_cannot_be_asked_is_refused(noc: TestClient, params: dict[str, str]) -> None:
    for url in (RECORDS, SUMMARY):
        if "cursor" in params and url == SUMMARY:
            continue
        assert noc.get(url, params=params).status_code == 422, (url, params)


def test_the_summary_adds_the_search_up_for_each_carrier(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    a_day_of_calls(factory)
    body = get(noc, SUMMARY)
    assert (body["first_day"], body["last_day"]) == ("2026-12-25", "2026-12-31")
    assert body["generated_at"] == int(NOW.timestamp())
    assert [r["route"] for r in body["routes"]] == ["ICN", "MKEL", None]
    icn, mkel, none = body["routes"]
    assert {k: icn[k] for k in ("calls", "answered", "seconds", "rated_kobo", "unrated")} == {
        "calls": 4, "answered": 1, "seconds": 61, "rated_kobo": 814, "unrated": 2,
    }  # fmt: skip
    # What ICN itself answered, not the 500 the call server saw. The most frequent first.
    assert icn["outcomes"] == [
        {"carrier_code": 503, "sip_code": 500, "end_reason": "unavailable", "calls": 2},
        {"carrier_code": 486, "sip_code": 486, "end_reason": "declined", "calls": 1},
    ]
    assert (mkel["calls"], mkel["answered"], mkel["seconds"], mkel["outcomes"]) == (1, 1, 30, [])
    assert (none["calls"], none["seconds"], none["rated_kobo"]) == (1, 120, 600)
    assert body["totals"] == {
        "calls": 6, "answered": 3, "seconds": 211, "rated_kobo": 1414, "unrated": 2,
    }  # fmt: skip
    # The same filters as the list.
    only = get(noc, SUMMARY, route="MKEL")
    assert [r["route"] for r in only["routes"]] == ["MKEL"] and only["totals"]["calls"] == 1
    assert get(noc, SUMMARY, prefix="0701") == {**only, "routes": [], "totals": {
        "calls": 0, "answered": 0, "seconds": 0, "rated_kobo": 0, "unrated": 0,
    }}  # fmt: skip


def test_seconds_are_counted_before_a_call_is_rated(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    call(factory, "fresh", OURS, OTHER, ago=100, talk=45, route="ICN=200")
    icn = get(noc, SUMMARY)["routes"][0]
    assert (icn["seconds"], icn["unrated"], icn["rated_kobo"]) == (45, 1, 0)
    assert get(noc, RECORDS)["records"][0]["seconds"] == 45


def ours(caplog: pytest.LogCaptureFixture) -> str:
    """Everything our own loggers wrote, fields included. The test client's own request line is
    not ours: it prints the address it called."""
    return " ".join(str(vars(r)) for r in caplog.records if r.name.startswith("ratel"))


def export(client: TestClient, **body: Any) -> Any:
    return client.post(EXPORT, json={"reason": "December invoice from ICN", **body})


def audit(factory: sessionmaker[Session]) -> list[DeskAudit]:
    """The report lines of the audit log (creating the test's staff accounts leaves others)."""
    with factory() as session:
        found = select(DeskAudit).where(DeskAudit.area == "report").order_by(DeskAudit.id)
        return list(session.scalars(found))


def test_an_auditor_takes_the_search_away_as_one_checked_file(
    auditor: TestClient, factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    a_day_of_calls(factory)
    with caplog.at_level(logging.DEBUG):
        response = export(auditor, route="ICN", number=OTHER, network="mtn")
    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == (
        'attachment; filename="ratelplus-call-records-2026-12-25-to-2026-12-31.csv"'
    )
    assert response.headers["cache-control"] == "no-store"
    assert int(response.headers["content-length"]) == len(response.content)
    digest = hashlib.sha256(response.content).hexdigest()
    assert response.headers["x-ratel-sha256"] == digest
    rows = list(csv.reader(io.StringIO(response.content.decode())))
    assert tuple(rows[0]) == EXPORT_COLUMNS
    assert rows[0][-2:] == ["call_id", "network"]  # the newest column is the last
    assert rows[-1] == ["#rows", "3"] and response.headers["x-ratel-rows"] == "3"
    calls = [dict(zip(EXPORT_COLUMNS, r, strict=True)) for r in rows[1:-1]]
    assert [c["call_id"] for c in calls] == ["out-ok", "out-503", "out-busy"]  # oldest first
    assert calls[0] == {
        "started_at": "2026-12-31T12:50:30+01:00", "answered_at": "2026-12-31T12:50:35+01:00",
        "ended_at": "2026-12-31T12:51:36+01:00", "from": OURS, "to": OTHER,
        "direction": "outgoing", "route": "ICN", "attempts": "ICN=200", "result": "completed",
        "sip_code": "200", "seconds": "61", "rate_kobo_per_min": "800", "rated_kobo": "814",
        "tariff_revision": "5", "charged_kobo": "814", "call_id": "out-ok",
        "network": "mtn",
    }  # fmt: skip
    assert (calls[2]["answered_at"], calls[2]["rated_kobo"], calls[2]["charged_kobo"]) == (
        "", "", "",
    )  # fmt: skip
    # Who, why, which days and filters, how many and the checksum: never a number.
    (line,) = audit(factory)
    assert (line.area, line.action, line.reason) == (
        "report", "call_records_exported", "December invoice from ICN",
    )  # fmt: skip
    assert line.actor.startswith("staff:") and line.staff_id is None
    assert line.detail == (
        "2026-12-25 to 2026-12-31, network mtn, route ICN, a number filter, "
        f"3 rows, sha256 {digest}"
    )
    assert OTHER not in ours(caplog) and OURS not in ours(caplog)


def test_only_an_auditor_may_export_and_only_with_a_reason(
    factory: sessionmaker[Session],
) -> None:
    a_day_of_calls(factory)
    for role in ("admin", "noc", "agent"):
        assert export(client_for(factory, role)).status_code == 403, role
    auditor = client_for(factory, "auditor")
    for body in ({}, {"reason": ""}, {"reason": "  "}, {"reason": "a  "}, {"reason": "x" * 201}):
        assert auditor.post(EXPORT, json=body).status_code == 422, body
    assert export(auditor, surprise=1).status_code == 422  # nothing it does not know
    assert export(auditor, number="0803", prefix="0803").status_code == 422
    assert export(auditor, first_day="2026-01-01", last_day="2026-12-31").status_code == 422
    del auditor.headers["x-ratel-desk"]  # a forged form cannot add the header
    assert export(auditor).status_code == 403
    assert audit(factory) == []  # nothing was handed over, so nothing is recorded


def test_an_empty_search_is_still_a_file_and_still_recorded(
    auditor: TestClient, factory: sessionmaker[Session]
) -> None:
    response = export(
        auditor, first_day="2026-12-01", last_day="2026-12-01", reason=" spot  check "
    )
    assert response.status_code == 200
    assert response.content.decode().splitlines() == [",".join(EXPORT_COLUMNS), "#rows,0"]
    (line,) = audit(factory)
    assert line.reason == "spot check"
    assert line.detail.startswith("2026-12-01 to 2026-12-01, no filters, 0 rows, sha256 ")


def test_an_export_too_large_is_refused_whole_and_leaves_no_line(
    auditor: TestClient, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    a_day_of_calls(factory)
    monkeypatch.setattr("app.bss_money.services.call_records.MAX_EXPORT_ROWS", 5)
    assert export(auditor).status_code == 422
    assert audit(factory) == []
    monkeypatch.setattr("app.bss_money.services.call_records.MAX_EXPORT_ROWS", 6)
    assert export(auditor).headers["x-ratel-rows"] == "6"


def test_a_file_with_more_calls_than_one_read_is_whole(
    auditor: TestClient, factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.bss_money.services.call_records.EXPORT_BATCH", 7)
    for n in range(30):
        call(factory, f"c{n:02d}", OURS, OTHER, ago=1000 - n // 2, talk=1)
    rows = list(csv.reader(io.StringIO(export(auditor).content.decode())))
    assert [r[-2] for r in rows[1:-1]] == [f"c{n:02d}" for n in range(30)]
    assert rows[-1] == ["#rows", "30"]


def test_auditors_admins_and_the_noc_read_the_page_and_customer_care_does_not(
    factory: sessionmaker[Session],
) -> None:
    a_day_of_calls(factory)
    for role in ("admin", "noc", "auditor"):
        client = client_for(factory, role)
        assert client.get(RECORDS).status_code == 200, role
        assert client.get(SUMMARY).status_code == 200, role
    agent = client_for(factory, "agent")
    assert agent.get(RECORDS).status_code == 403 and agent.get(SUMMARY).status_code == 403
    signed_out = TestClient(make_app(factory, clock=lambda: NOW))
    assert signed_out.get(RECORDS).status_code == 401
    assert signed_out.post(EXPORT, json={"reason": "why"}).status_code in (401, 403)


def test_reading_the_page_logs_no_number_and_records_nothing(
    noc: TestClient, factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    a_day_of_calls(factory)
    with caplog.at_level(logging.DEBUG):
        get(noc, RECORDS, number=OTHER)
        get(noc, SUMMARY, prefix="0803")
    assert ours(caplog)
    for number in (OURS, OURS2, OTHER, OTHER2, "0803"):
        assert number not in ours(caplog)
    assert audit(factory) == []
