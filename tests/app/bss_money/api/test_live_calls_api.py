"""The calls going on now and the most at once (ADR 0022), over HTTP."""

from __future__ import annotations

import logging
import random
from collections.abc import Iterator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.bss_money.domain.call_health import CallPeriod, window_for
from app.db import Base
from app.meter_api.models import CallRecordModel, LiveCallModel, LiveCallReportModel
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in, utc
from tests.app.bss_money.sqlite_database import sqlite_engine

NOW = utc(2026, 12, 31, 12, 0, 30)
OURS, OURS2, OTHER = "2340000000001", "2340000000002", "2348000000009"
LIVE, SUMMARY = "/v1/network/calls/live", "/v1/network/calls/summary"


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "live.db"))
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


def get(client: TestClient, url: str, **params: Any) -> dict[str, Any]:
    response = client.get(url, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def report(
    factory: sessionmaker[Session], *calls: tuple[str, str, str, int], seconds_ago: int = 20
) -> None:
    """The voice VM's list: (call, from, to, answered this many seconds ago)."""
    at = NOW - timedelta(seconds=seconds_ago)
    with factory() as session, session.begin():
        session.merge(LiveCallReportModel(id=1, taken_at=at, received_at=at))
        for name, frm, to, answered in calls:
            when = NOW - timedelta(seconds=answered)
            session.add(
                LiveCallModel(
                    call_id=name, from_msisdn=frm, to_msisdn=to, answered_at=when,
                    started_at=when - timedelta(seconds=5),
                )
            )  # fmt: skip


def finished(
    factory: sessionmaker[Session], name: str, answered: datetime, ended: datetime,
    *, frm: str = OURS, to: str = OURS2,
) -> None:  # fmt: skip
    with factory() as session, session.begin():
        session.add(
            CallRecordModel(
                call_id=name, from_msisdn=frm, to_msisdn=to, answered_at=answered, ended_at=ended,
                started_at=answered - timedelta(seconds=5), end_reason="completed", sip_code=200,
            )
        )  # fmt: skip


def test_the_calls_going_on_are_counted_by_type_and_listed_latest_first(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    report(
        factory,
        ("on", OURS, OURS2, 300), ("out", OURS, OTHER, 10), ("in", OTHER, OURS, 60),
    )  # fmt: skip
    body = get(noc, LIVE)
    now = int(NOW.timestamp())
    assert (body["calls"], body["reported_at"], body["generated_at"]) == (3, now - 20, now)
    assert [c["call_id"] for c in body["records"]] == ["out", "in", "on"]
    assert body["records"][0] == {
        "call_id": "out", "from_msisdn": OURS, "to_msisdn": OTHER, "type": "outgoing",
        "started_at": now - 15, "answered_at": now - 10, "network": "shared",
    }  # fmt: skip
    assert {t["type"]: t["calls"] for t in body["by_type"]} == {
        "on_net": 1, "outgoing": 1, "incoming": 1, "other": 0, "wrong_number": 0,
    }  # fmt: skip
    assert body["by_network"] == [{"network": "shared", "outgoing": 1, "incoming": 1}]


def test_the_calls_going_on_are_split_by_network_busiest_first(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    mtn, glo = "2348030000001", "2348050000001"
    report(
        factory, ("a", OURS, glo, 10), ("b", OURS, mtn, 20), ("c", mtn, OURS2, 30),
        ("d", OURS, OURS2, 40), ("e", OURS, "112", 50),
    )  # fmt: skip
    body = get(noc, LIVE)
    assert [c["network"] for c in body["records"]] == ["glo", "mtn", "mtn", None, None]
    assert body["by_network"] == [
        {"network": "mtn", "outgoing": 1, "incoming": 1},
        {"network": "glo", "outgoing": 1, "incoming": 0},
    ]


def test_a_caller_the_carrier_sent_as_ten_digits_is_named_while_talking(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    report(factory, ("in", "8060000009", OURS, 10))
    (call,) = get(noc, LIVE)["records"]
    assert (call["from_msisdn"], call["network"]) == ("2348060000009", "mtn")


def test_nobody_talking_is_zero_and_a_silent_voice_vm_is_not(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    unknown = {"calls": None, "by_type": [], "by_network": [], "records": []}
    never = get(noc, LIVE)
    assert never["reported_at"] is None and {k: never[k] for k in unknown} == unknown
    report(factory)
    assert get(noc, LIVE)["calls"] == 0
    report(factory, ("old", OURS, OURS2, 400), seconds_ago=181)
    silent = get(noc, LIVE)
    assert {k: silent[k] for k in unknown} == unknown  # never the old list, nor its numbers
    assert silent["reported_at"] == int(NOW.timestamp()) - 181
    assert get(noc, SUMMARY)["most_at_once"] == 0


def test_a_call_that_has_ended_since_the_list_is_not_going_on(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    report(factory, ("a", OURS, OURS2, 100), ("b", OURS, OURS2, 90))
    finished(factory, "a", NOW - timedelta(seconds=100), NOW - timedelta(seconds=10))
    assert [c["call_id"] for c in get(noc, LIVE)["records"]] == ["b"]
    assert get(noc, SUMMARY)["most_at_once"] == 2  # counted once, from its record


def test_the_list_stops_at_200_and_the_count_does_not(
    noc: TestClient, factory: sessionmaker[Session]
) -> None:
    report(factory, *[(f"c{n}", OURS, OURS2, 60 + n) for n in range(205)])
    body = get(noc, LIVE)
    assert body["calls"] == 205 and len(body["records"]) == 200


def test_most_at_once_by_hand(noc: TestClient, factory: sessionmaker[Session]) -> None:
    def at(minute: int, second: int = 0) -> datetime:
        return utc(2026, 12, 31, 11, minute, second)

    finished(factory, "a", at(20), at(33))  # over three bars: 11:20, 11:25, 11:30
    finished(factory, "b", at(21), at(22))
    finished(factory, "c", at(22), at(23), to=OTHER)  # b ends in the same second c is answered
    finished(factory, "d", at(33), at(33), to=OTHER)  # answered and hung up at once: no time at all
    # It began before the period and ends in it.
    finished(factory, "e", utc(2026, 12, 31, 10, 0), at(5), frm=OTHER)
    body = get(noc, SUMMARY)
    start = body["start"]
    bars = {(b["start"] - start) // 300: b["most_at_once"] for b in body["bars"]}
    # 11:05 is the first bar: "e" ended in the second it began, so it is not in it.
    assert start == int(at(5).timestamp())
    assert [bars[n] for n in range(12)] == [0, 0, 0, 2, 1, 1, 0, 0, 0, 0, 0, 0]
    assert body["most_at_once"] == 2
    assert {t["type"]: t["most_at_once"] for t in body["by_type"]} == {
        "on_net": 2, "outgoing": 1, "incoming": 0, "other": 0, "wrong_number": 0,
    }  # fmt: skip


@pytest.mark.parametrize("period", list(CallPeriod))
def test_most_at_once_agrees_with_a_second_by_second_count(
    noc: TestClient, factory: sessionmaker[Session], period: CallPeriod
) -> None:
    window = window_for(period, NOW)
    span = int((NOW - window.start).total_seconds())
    # Points a whole number of units apart, so answers, hang-ups and bar edges often coincide.
    unit = int(window.step.total_seconds()) // 5
    chance = random.Random(22)  # noqa: S311
    calls: list[tuple[int, int, str]] = []
    longest = min(5 * 3600, 12 * unit) // unit
    for n in range(60):
        began = chance.randrange(-longest, span // unit) * unit
        ended = min(began + chance.randint(1, longest) * unit, span)
        to = chance.choice((OURS2, OTHER))
        calls.append((began, ended, to))
        finished(factory, f"c{n}", window.start + timedelta(seconds=began),
                 window.start + timedelta(seconds=ended), to=to)  # fmt: skip
    report(factory, ("live", OURS, OTHER, 2 * unit))
    calls.append((span - 2 * unit, span + 1, OTHER))

    def going(second: int, to: str | None = None) -> int:
        return sum(1 for b, e, t in calls if b <= second < e and to in (None, t))

    moments = sorted({0, *(b for b, _, _ in calls if 0 <= b <= span),
                      *range(0, span + 1, unit)})  # fmt: skip
    step = int(window.step.total_seconds())
    body = get(noc, SUMMARY, period=period.value)
    for n, bar in enumerate(body["bars"]):
        expected = max((going(m) for m in moments if m // step == n), default=0)
        assert bar["most_at_once"] == expected, n
    by_type = {t["type"]: t["most_at_once"] for t in body["by_type"]}
    assert by_type["on_net"] == max(going(m, OURS2) for m in moments)
    assert by_type["outgoing"] == max(going(m, OTHER) for m in moments)
    assert body["most_at_once"] == max(b["most_at_once"] for b in body["bars"]) > 1


def test_customer_care_is_refused_and_an_auditor_reads_calls_too(
    factory: sessionmaker[Session],
) -> None:
    assert client_for(factory, "agent").get(LIVE).status_code == 403
    assert client_for(factory, "auditor").get(LIVE).status_code == 200  # since ADR 0023


def test_it_needs_a_session(factory: sessionmaker[Session]) -> None:
    assert TestClient(make_app(factory)).get(LIVE).status_code == 401


def test_no_number_and_no_call_id_reaches_the_log(
    noc: TestClient, factory: sessionmaker[Session], caplog: pytest.LogCaptureFixture
) -> None:
    report(factory, ("secret-call", OURS, OTHER, 30))
    with caplog.at_level(logging.DEBUG, logger="ratel"):
        get(noc, LIVE)
    text = "\n".join(f"{r.getMessage()} {vars(r)}" for r in caplog.records)
    assert OURS not in text and OTHER not in text and "secret-call" not in text
