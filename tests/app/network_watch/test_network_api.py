"""The network page over HTTP (ADR 0014): VMs push reports with their own key; staff with
view_network read the page; nobody else does."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db import Base
from app.main import create_app
from tests.app.bss_lines.desk_helpers import add_staff, signed_in
from tests.app.bss_money.sqlite_database import sqlite_engine

KEYS = "core-cp=cp-test-key,core-up=up-test-key,voice=voice-test-key"  # synthetic
SITES = "Main=10.0.0.1,10.0.0.2;Bayero=10.0.0.9"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 11, 28, 19, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "network.db"))
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def app(factory: sessionmaker[Session], clock: Clock) -> FastAPI:
    app = create_app(
        Settings(
            staff_cookie_secure=False,
            network_collector_keys=SecretStr(KEYS),
            network_sites=SITES,
        )
    )
    app.state.session_factory = factory
    app.state.clock = clock
    return app


def _push(app: FastAPI, key: str, body: dict[str, object]) -> httpx.Response:
    return TestClient(app).post(
        "/v1/network/reports", json=body, headers={"Authorization": f"Bearer {key}"}
    )


def _epoch(clock: Clock, ago: int = 0) -> int:
    return int((clock.now - timedelta(seconds=ago)).timestamp())


def test_the_page_puts_the_three_vms_reports_together(
    app: FastAPI, factory: sessionmaker[Session], clock: Clock
) -> None:
    cp = {
        "taken_at": _epoch(clock),
        "counters": {"phones_attached": 4, "data_sessions": -104, "pcrf_rx_peers": 1},
        "services": [{"name": "open5gs-mmed", "state": "active"}],
        "enbs": ["10.0.0.1", "10.0.0.5"],
    }
    voice = {"taken_at": _epoch(clock), "counters": {"volte_registered": 0, "calls_active": 2}}
    assert _push(app, "cp-test-key", cp).json() == {"kept": True}
    assert _push(app, "voice-test-key", voice).status_code == 200
    page = signed_in(app, add_staff(factory, "noc")).get("/v1/network").json()
    hosts = {h["host"]: h for h in page["hosts"]}
    assert (hosts["core-cp"]["stale"], hosts["voice"]["stale"], hosts["core-up"]["stale"]) == (
        False,
        False,
        True,
    )
    assert hosts["core-cp"]["services"] == [{"name": "open5gs-mmed", "state": "active"}]
    assert page["counters"]["phones_attached"] == 4
    assert page["counters"]["data_sessions"] is None  # below zero: unknown
    assert page["counters"]["calls_active"] == 2
    enbs = [(e["site"], e["address"], e["up"]) for e in page["enbs"]]
    assert enbs == [
        ("Bayero", "10.0.0.9", None),  # named, never connected
        ("Main", "10.0.0.1", True),
        ("Main", "10.0.0.2", None),
        (None, "10.0.0.5", True),  # connected, not named in any site
    ]


def test_an_enb_that_drops_shows_down_with_the_time_it_dropped(
    app: FastAPI, factory: sessionmaker[Session], clock: Clock
) -> None:
    _push(app, "cp-test-key", {"taken_at": _epoch(clock), "enbs": ["10.0.0.1", "10.0.0.2"]})
    clock.now += timedelta(seconds=30)
    _push(app, "cp-test-key", {"taken_at": _epoch(clock), "enbs": ["10.0.0.1"]})
    page = signed_in(app, add_staff(factory, "admin")).get("/v1/network").json()
    dropped = next(e for e in page["enbs"] if e["address"] == "10.0.0.2")
    assert (dropped["up"], dropped["since"]) == (False, _epoch(clock))
    assert dropped["last_seen"] == _epoch(clock, 30)


def test_a_silent_vm_shows_unknown_numbers_not_old_ones(
    app: FastAPI, factory: sessionmaker[Session], clock: Clock
) -> None:
    _push(app, "voice-test-key", {"taken_at": _epoch(clock), "counters": {"calls_active": 3}})
    clock.now += timedelta(minutes=5)
    page = signed_in(app, add_staff(factory, "admin")).get("/v1/network").json()
    assert next(h for h in page["hosts"] if h["host"] == "voice")["stale"] is True
    assert page["counters"]["calls_active"] is None


def test_an_older_report_than_the_one_kept_changes_nothing(app: FastAPI, clock: Clock) -> None:
    assert _push(app, "voice-test-key", {"taken_at": _epoch(clock)}).json() == {"kept": True}
    late = _push(app, "voice-test-key", {"taken_at": _epoch(clock, 30)})
    assert late.json() == {"kept": False}


def test_a_key_names_its_vm_and_a_wrong_or_missing_key_is_refused(
    app: FastAPI, factory: sessionmaker[Session], clock: Clock
) -> None:
    body = {"taken_at": _epoch(clock), "enbs": ["10.0.0.1"]}
    # The voice VM's key cannot report eNBs: they are left out, and the page has none.
    assert _push(app, "voice-test-key", body).json() == {"kept": True}
    page = signed_in(app, add_staff(factory, "admin")).get("/v1/network").json()
    assert all(e["up"] is None for e in page["enbs"])
    assert _push(app, "not-a-key", body).status_code == 401
    assert TestClient(app).post("/v1/network/reports", json=body).status_code == 401


def test_without_keys_configured_every_report_is_refused(
    factory: sessionmaker[Session], clock: Clock
) -> None:
    app = create_app(Settings(staff_cookie_secure=False))
    app.state.session_factory = factory
    assert _push(app, "cp-test-key", {"taken_at": _epoch(clock)}).status_code == 401


@pytest.mark.parametrize(
    "role,status", [("agent", 403), ("auditor", 403), ("noc", 200), ("admin", 200)]
)
def test_only_roles_with_view_network_see_the_page(
    app: FastAPI, factory: sessionmaker[Session], role: str, status: int
) -> None:
    assert signed_in(app, add_staff(factory, role)).get("/v1/network").status_code == status


@pytest.mark.parametrize("taken_at", [True, "1795000000", 1795000000.5])
def test_taken_at_must_be_a_json_integer(app: FastAPI, taken_at: object) -> None:
    assert _push(app, "cp-test-key", {"taken_at": taken_at}).status_code == 422


def test_a_typo_in_the_sites_setting_stops_the_app() -> None:
    with pytest.raises(ValueError, match="NETWORK_SITES"):
        create_app(Settings(network_sites="Main=10.0.0"))


def _voice(app: FastAPI, clock: Clock, registered: int) -> None:
    body = {"taken_at": _epoch(clock), "counters": {"volte_registered": registered}}
    assert _push(app, "voice-test-key", body).json() == {"kept": True}
    clock.now += timedelta(seconds=30)


def test_a_drop_in_call_registrations_shows_on_the_page_until_phones_come_back(
    app: FastAPI, factory: sessionmaker[Session], clock: Clock
) -> None:
    viewer = signed_in(app, add_staff(factory, "noc"))
    _voice(app, clock, 8)
    assert viewer.get("/v1/network").json()["volte_drop"] is None
    began = _epoch(clock)
    _voice(app, clock, 1)  # the S-CSCF restarted: most phones lost their registration
    drop = viewer.get("/v1/network").json()["volte_drop"]
    assert drop == {"from_count": 8, "lowest": 1, "since": began}
    _voice(app, clock, 4)
    assert viewer.get("/v1/network").json()["volte_drop"]["lowest"] == 1  # still a drop
    _voice(app, clock, 7)  # back to four fifths of 8
    assert viewer.get("/v1/network").json()["volte_drop"] is None


def test_a_drop_is_not_shown_while_the_voice_vm_is_silent(
    app: FastAPI, factory: sessionmaker[Session], clock: Clock
) -> None:
    _voice(app, clock, 6)
    _voice(app, clock, 0)
    clock.now += timedelta(minutes=5)
    page = signed_in(app, add_staff(factory, "admin")).get("/v1/network").json()
    assert page["volte_drop"] is None  # the page shows the voice VM silent instead
