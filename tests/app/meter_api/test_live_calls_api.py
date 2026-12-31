"""PUT /v1/calls (ADR 0022): each list replaces the last, late ones change nothing, no history."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.meter_api.models import CallRecordModel, LiveCallModel, LiveCallReportModel

KEY = "unit-test-key-0000000000000000"
AUTH = {"Authorization": f"Bearer {KEY}"}
NOW = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
T = int(NOW.timestamp())


@pytest.fixture
def client() -> Iterator[TestClient]:
    settings = Settings(
        ratel_env="test", database_url=SecretStr("sqlite:///:memory:"), meter_api_key=SecretStr(KEY)
    )
    app = create_app(settings)
    app.state.clock = lambda: NOW
    Base.metadata.create_all(app.state.engine)
    with TestClient(app) as c:
        yield c


def wire(name: str, **changes: object) -> dict[str, object]:
    call: dict[str, object] = {
        "call_id": name, "from_msisdn": "2340000000001", "to_msisdn": "2340000000002",
        "started_at": T - 60, "answered_at": T - 50,
    }  # fmt: skip
    return {**call, **changes}


def put(client: TestClient, taken_at: int, *calls: dict[str, object]) -> bool:
    res = client.put("/v1/calls", json={"taken_at": taken_at, "calls": list(calls)}, headers=AUTH)
    assert res.status_code == 200, res.text
    kept: bool = res.json()["kept"]
    return kept


def stored(client: TestClient) -> list[str]:
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        return list(session.scalars(select(LiveCallModel.call_id).order_by(LiveCallModel.call_id)))


def test_it_needs_the_key(client: TestClient) -> None:
    assert client.put("/v1/calls", json={"taken_at": T, "calls": []}).status_code == 401


def test_options_names_every_method(client: TestClient) -> None:
    assert client.options("/v1/calls").headers["allow"] == "GET, POST, PUT, OPTIONS"


def test_each_list_replaces_the_one_before_and_makes_no_call_record(client: TestClient) -> None:
    assert put(client, T - 120, wire("a"), wire("b"))
    assert put(client, T - 60, wire("b"), wire("c"))
    assert stored(client) == ["b", "c"]
    assert put(client, T)  # nobody is talking
    assert stored(client) == []
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        assert session.scalars(select(CallRecordModel)).all() == []


def test_a_repeat_or_a_late_list_changes_nothing(client: TestClient) -> None:
    assert put(client, T - 10, wire("a"))
    assert not put(client, T - 10, wire("b"))
    assert not put(client, T - 70)
    assert stored(client) == ["a"]


def test_a_clock_that_is_ahead_does_not_hold_back_the_next_list(client: TestClient) -> None:
    assert put(client, T + 86_400, wire("a"))
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        kept = session.scalars(select(LiveCallReportModel)).one()
        assert kept.taken_at.replace(tzinfo=UTC) == NOW
    client.app.state.clock = lambda: NOW + timedelta(seconds=60)  # type: ignore[attr-defined]
    assert put(client, T + 60, wire("b"))
    assert stored(client) == ["b"]


def test_the_same_call_twice_and_an_answer_before_the_start_are_tidied(client: TestClient) -> None:
    assert put(client, T, wire("a"), wire("a", answered_at=T - 99))
    with client.app.state.session_factory() as session:  # type: ignore[attr-defined]
        call = session.scalars(select(LiveCallModel)).one()
        assert call.answered_at == call.started_at


@pytest.mark.parametrize(
    "body",
    [
        {"calls": []},
        {"taken_at": T},
        {"taken_at": -1, "calls": []},
        {"taken_at": T, "calls": [wire("has space")]},
        {"taken_at": T, "calls": [wire("a", to_msisdn="")]},
        {"taken_at": T, "calls": [wire("a", answered_at=None)]},
        {"taken_at": T, "calls": [wire("a", imsi="621000000000001")]},
    ],
)
def test_a_bad_list_is_refused_and_the_kept_one_stays(
    client: TestClient, body: dict[str, object]
) -> None:
    put(client, T - 60, wire("kept"))
    assert client.put("/v1/calls", json=body, headers=AUTH).status_code == 422
    assert stored(client) == ["kept"]


def test_no_number_and_no_call_id_reaches_the_log(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    put(client, T, wire("secret-call"))
    ours = [r for r in caplog.records if r.name.startswith("ratel")]
    assert ours
    text = " ".join(r.getMessage() + str(vars(r)) for r in ours)
    assert "secret-call" not in text and "2340000000001" not in text
