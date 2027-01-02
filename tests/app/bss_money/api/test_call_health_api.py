"""The NOC's Calls page over HTTP (ADR 0021): the figures agree with the list, and nothing leaks."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.models.lines import Line, Number
from app.db import Base
from app.meter_api.models import CallRecordModel
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in, utc
from tests.app.bss_money.rating_data import seed_line
from tests.app.bss_money.sqlite_database import sqlite_engine

NOW = utc(2026, 12, 30, 12, 0, 30)
OURS, LINE = "2340000000001", "2347000000002"  # in our range; a live line outside it
OTHER = "2348000000009"
LIST, SUMMARY = "/v1/network/calls", "/v1/network/calls/summary"


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "calls.db"))
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def noc(factory: sessionmaker[Session]) -> TestClient:
    app = make_app(factory, clock=lambda: NOW)
    app.state.settings.ratel_number_prefixes = "234000"
    with factory() as session, session.begin():
        line = seed_line(session)
        session.add(Number(msisdn=LINE, state="in_use"))
        session.flush()
        session.get_one(Line, line.line_id).msisdn = LINE
    return signed_in(app, add_staff(factory, "noc"))


def add(factory: sessionmaker[Session], name: str, minutes_ago: float, reason: str = "completed",
        *, frm: str = OURS, to: str = LINE, code: int | None = None,
        route: str | None = None) -> None:  # fmt: skip
    start = NOW - timedelta(minutes=minutes_ago)
    answered = start + timedelta(seconds=5) if reason == "completed" else None
    with factory() as session, session.begin():
        session.add(
            CallRecordModel(
                call_id=name, from_msisdn=frm, to_msisdn=to, started_at=start,
                answered_at=answered, ended_at=start + timedelta(seconds=20), end_reason=reason,
                sip_code=code, route=route, route_attempts=route,
                created_at=start + timedelta(seconds=80),
            )
        )  # fmt: skip


def get(client: TestClient, url: str, **params: Any) -> dict[str, Any]:
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def ids(client: TestClient, **params: Any) -> list[str]:
    return [c["call_id"] for c in get(client, LIST, **params)["records"]]


def test_an_empty_network_says_so_and_never_says_all_is_well(noc: TestClient) -> None:
    body = get(noc, SUMMARY)
    assert body["totals"] == {"calls": 0, "answered": 0, "reached": 0, "not_reached": 0}
    assert body["health"] == {"state": "too_few", "minutes": 30, "calls": 0, "not_reached": 0}
    assert body["last_record_at"] is None and len(body["bars"]) == 12
    assert get(noc, LIST) == {"records": [], "next_cursor": None}


def test_the_figures_agree_with_the_list_for_every_period(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    add(factory, "a", 1)
    add(factory, "b", 40, "declined", code=603)
    add(factory, "c", 50, "failed", code=503)
    add(factory, "d", 300, "unavailable", code=408)
    add(factory, "e", 3 * 1440, "failed", code=503)
    add(factory, "f", 3 * 1440, "failed")
    add(factory, "old", 8 * 1440, "failed", code=500)
    for period, calls, bars in (("hour", 3, 12), ("day", 4, 24), ("week", 6, 7)):
        body = get(noc, SUMMARY, period=period)
        assert body["totals"]["calls"] == calls == len(ids(noc, period=period))
        assert len(body["bars"]) == bars
        for field in ("reached", "not_reached"):
            assert sum(b[field] for b in body["bars"]) == body["totals"][field]
            assert sum(t[field] for t in body["by_type"]) == body["totals"][field]
    week = get(noc, SUMMARY, period="week")
    assert week["totals"] == {"calls": 6, "answered": 1, "reached": 2, "not_reached": 4}
    assert week["codes"] == [
        {"sip_code": 503, "end_reason": "failed", "calls": 2},
        {"sip_code": None, "end_reason": "failed", "calls": 1},
        {"sip_code": 408, "end_reason": "unavailable", "calls": 1},
    ]
    # It is 12:00:30: "a" (11:59:30) is in the bar before the one that is filling.
    assert [b["reached"] for b in get(noc, SUMMARY)["bars"][-2:]] == [1, 0]


def test_the_type_comes_from_whose_numbers_they_are(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    for name, frm, to in (
        ("on_net", OURS, LINE),
        ("outgoing", LINE, OTHER),
        ("incoming", OTHER, OURS),
        ("short", OURS, "112"),
        ("neither", OTHER, "2348000000008"),
    ):
        add(factory, name, 2, frm=frm, to=to)
    assert {c["call_id"]: c["type"] for c in get(noc, LIST)["records"]} == {
        "on_net": "on_net", "outgoing": "outgoing", "incoming": "incoming",
        "short": "other", "neither": "other",
    }  # fmt: skip
    assert ids(noc, type="outgoing") == ["outgoing"]
    by_type = {t["type"]: t["calls"] for t in get(noc, SUMMARY)["by_type"]}
    assert by_type == {"on_net": 1, "outgoing": 1, "incoming": 1, "other": 2, "wrong_number": 0}


def test_the_network_is_the_other_sides_by_its_first_digits(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    expected = {
        "2348030000001": "mtn", "2347025000001": "mtn", "2347020000001": "smile",
        "2347021000001": "unknown", "2348020000001": "airtel", "2348050000001": "glo",
        "2349090000001": "t2", "2348040000001": "ntel", "2348010000001": "mafab",
        "2342012490001": "landline", "2348000000001": "shared", "2347120000001": "other_nigerian",
        "+447000000001": "international", "00447000000001": "international",
        "+23480300000": "unknown",  # Nigerian, but not a whole number
        "0023480300000": "unknown", "234803000000": "unknown", "anonymous": "unknown",
    }  # fmt: skip
    for n, number in enumerate(expected):
        add(factory, f"out:{number}", 2 + n / 100, frm=OURS, to=number)
        add(factory, f"in:{number}", 2 + n / 100, frm=number, to=LINE)
    add(factory, "on_net", 3)
    add(factory, "short", 3, to="112")
    add(factory, "neither", 3, frm="2348030000001", to="2348050000001")
    found = {c["call_id"]: c["network"] for c in get(noc, LIST)["records"]}
    for number, network in expected.items():
        assert (found[f"out:{number}"], found[f"in:{number}"]) == (network, network), number
    assert [found[n] for n in ("on_net", "short", "neither")] == [None] * 3


def test_a_caller_the_carrier_sent_as_ten_digits_is_shown_named_and_found_in_full(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    short, full = "8060000009", "2348060000009"
    add(factory, "in", 2, frm=short, to=LINE)
    add(factory, "misdialled", 3, "failed", to=short)  # without its 0: it never left our network
    shown = {c["call_id"]: c for c in get(noc, LIST)["records"]}
    assert (shown["in"]["from_msisdn"], shown["in"]["network"]) == (full, "mtn")
    assert (shown["misdialled"]["to_msisdn"], shown["misdialled"]["network"]) == (short, None)
    assert ids(noc, number="0" + short) == ids(noc, number=full) == ["in"]
    assert ids(noc, number=short) == ["in", "misdialled"]  # the last digits of either
    assert ids(noc, network="mtn") == ["in"]
    assert [n["network"] for n in get(noc, SUMMARY)["by_network"]] == ["mtn"]


WRONG = {
    "8091000009": "no_zero", "9125000009": "no_zero", "2064730001": "no_zero",
    "0806000009": "too_few_digits", "0201249000": "too_few_digits", "080600": "too_few_digits",
    "803000009": "too_few_digits", "234803000000": "too_few_digits", "2348030": "too_few_digits",
    "+23400000051": "too_few_digits",  # one of our own range, short of digits
    "23400000051": "too_few_digits", "+234": "too_few_digits",
    "080300000091": "too_many_digits", "23480300000091": "too_many_digits",
    "+23408030000009": "too_many_digits",  # the 0 kept after 234
}  # fmt: skip


def test_a_wrong_number_is_its_own_type_with_what_is_wrong(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    for number in WRONG:
        add(factory, number, 2, "unavailable", to=number, code=500)
    found = {c["call_id"]: c for c in get(noc, LIST)["records"]}
    for number, wrong in WRONG.items():
        call = found[number]
        assert (call["type"], call["wrong_number"]) == ("wrong_number", wrong), number
        assert (call["network"], call["to_msisdn"]) == (None, number)
    assert sorted(ids(noc, type="wrong_number")) == sorted(WRONG)
    assert ids(noc, type="outgoing") == ids(noc, type="on_net") == ids(noc, network="unknown") == []
    body = get(noc, SUMMARY)
    types = {t["type"]: t["calls"] for t in body["by_type"]}
    assert types["wrong_number"] == body["totals"]["calls"] == len(WRONG)
    assert body["by_network"] == []


def test_what_is_not_surely_wrong_is_not_called_wrong(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    expected = {
        "2348030000009": "outgoing", "2340000000099": "on_net", "112": "other", "55512": "other",
        "+447000000001": "outgoing", "00447000000001": "outgoing", "+4470000": "outgoing",
        "14155550100": "outgoing", "4155550100": "outgoing", "anonymous": "outgoing",
        "*12345678#": "outgoing", "0700482666328": "outgoing", "234700482666328": "outgoing",
    }  # fmt: skip
    for number in expected:
        add(factory, number, 2, "failed", to=number)
    add(factory, "answered", 3, to="8091000009")  # it went through, so it was right
    add(factory, "offered", 3, "unavailable", to="8091000009", route="ICN")
    add(factory, "incoming", 3, "failed", frm="803000009", to=LINE)
    add(factory, "neither", 3, "failed", frm=OTHER, to="8091000009")
    found = {c["call_id"]: c for c in get(noc, LIST)["records"]}
    assert {c["wrong_number"] for c in found.values()} == {None}
    assert {n: found[n]["type"] for n in expected} == expected
    others = [found[n]["type"] for n in ("answered", "offered", "incoming", "neither")]
    assert others == ["outgoing", "outgoing", "incoming", "other"]


def test_wrong_numbers_do_not_raise_the_banner_or_hide_a_fault(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    for n in range(8):
        add(factory, f"ok{n}", 2)
    for n in range(20):
        add(factory, f"wrong{n}", 3, "unavailable", to="8091000009")
    body = get(noc, SUMMARY)
    assert body["totals"]["not_reached"] == 20  # still counted on the page
    assert body["health"] == {"state": "too_few", "minutes": 30, "calls": 8, "not_reached": 0}
    for n in range(8):
        add(factory, f"bad{n}", 4, "failed", to=OTHER)
    health = {"state": "failing", "minutes": 30, "calls": 16, "not_reached": 8}
    assert get(noc, SUMMARY)["health"] == health


def test_by_network_agrees_with_the_types_and_with_the_list(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    mtn, airtel = "2348030000001", "2348020000001"
    for n in range(3):
        add(factory, f"mtn-out{n}", 2, to=mtn)
    add(factory, "mtn-out-bad", 2, "failed", to=mtn, code=503)
    add(factory, "mtn-in", 2, frm=mtn)
    add(factory, "airtel-in-bad", 2, "unavailable", frm=airtel, code=480)
    add(factory, "on_net", 2, "failed", code=500)
    body = get(noc, SUMMARY)
    assert [n["network"] for n in body["by_network"]] == ["mtn", "airtel"]
    assert body["by_network"][0] == {
        "network": "mtn",
        "outgoing": {"calls": 4, "answered": 3, "reached": 3, "not_reached": 1},
        "incoming": {"calls": 1, "answered": 1, "reached": 1, "not_reached": 0},
    }
    types = {t["type"]: t for t in body["by_type"]}
    for way in ("outgoing", "incoming"):
        for field in ("calls", "answered", "reached", "not_reached"):
            assert sum(n[way][field] for n in body["by_network"]) == types[way][field]
        for n in body["by_network"]:
            shown = ids(noc, network=n["network"], type=way)
            assert len(shown) == n[way]["calls"]
    assert ids(noc, network="airtel") == ["airtel-in-bad"]
    assert ids(noc, network="glo") == []
    assert noc.get(LIST, params={"network": "vodafone"}).status_code == 422


def test_filters_by_result_and_by_number(noc: TestClient, factory: sessionmaker[Session]) -> None:
    add(factory, "a", 3, "failed")
    add(factory, "b", 2, "unavailable", to=OTHER)
    add(factory, "c", 1)
    assert ids(noc, end_reason=["failed", "unavailable"]) == ["b", "a"]
    assert ids(noc, number=OTHER) == ["b"]
    assert ids(noc, number="0" + OTHER[3:]) == ["b"]  # as a customer would say it
    assert ids(noc, number="0009") == ["b"]
    assert ids(noc, number="0002") == ["c", "a"]
    assert ids(noc, number="2347000000") == []  # the start of a number is not a match
    for bad in ({"number": "123"}, {"number": "%%%%"}, {"period": "year"}, {"cursor": "x"},
                {"end_reason": "busy"}, {"type": "roaming"}):  # fmt: skip
        assert noc.get(LIST, params=bad).status_code == 422, bad


def test_pages_have_no_gap_or_repeat_when_calls_share_a_second(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    for n in range(120):
        add(factory, f"call:{n:03d}", 1 + n // 40)
    seen: list[str] = []
    cursor: str | None = None
    for _ in range(3):
        page = get(noc, LIST, **({"cursor": cursor} if cursor else {}))
        seen += [c["call_id"] for c in page["records"]]
        cursor = page["next_cursor"]
    assert cursor is None and len(seen) == len(set(seen)) == 120


def test_the_banner_looks_at_the_last_half_hour_whatever_the_period(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    for n in range(9):
        add(factory, f"bad{n}", 5, "failed", code=503)
    assert get(noc, SUMMARY)["health"]["state"] == "too_few"
    add(factory, "tenth", 29)
    for period in ("hour", "week"):
        assert get(noc, SUMMARY, period=period)["health"] == {
            "state": "failing", "minutes": 30, "calls": 10, "not_reached": 9,
        }  # fmt: skip
    for n in range(20):
        add(factory, f"earlier{n}", 45)
    assert get(noc, SUMMARY)["health"]["calls"] == 10


def test_the_last_record_is_when_it_reached_us(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    add(factory, "a", 10 * 1440)
    arrived = NOW - timedelta(days=10) + timedelta(seconds=80)
    assert get(noc, SUMMARY)["last_record_at"] == int(arrived.timestamp())


def test_no_number_and_no_call_id_reaches_the_log(
    noc: TestClient, factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    add(factory, "secret-call", 1)
    with caplog.at_level(logging.DEBUG, logger="ratel"):
        get(noc, LIST, number=OURS)
        get(noc, SUMMARY)
    text = "\n".join(f"{r.getMessage()} {vars(r)}" for r in caplog.records)
    assert OURS not in text and LINE not in text and "secret-call" not in text
