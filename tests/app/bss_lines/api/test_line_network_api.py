"""A line's network check over HTTP (`bss_get_line_network`), on SQLite, with RatelLink faked."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.bss_lines.api.lines import get_client
from app.bss_lines.models.lines import Customer, Line, Number, Plan, Sim
from app.bss_lines.services.ratel_link_client import RatelLinkError
from app.db import Base
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
NUMBER = "2348000010010"
IMSI = "621000000000001"


@dataclass
class FakeNetwork:
    """RatelLink's `GET /v1/lines/{imsi}`: a body, or an error to raise."""

    body: dict[str, object] = field(default_factory=dict)
    error: Exception | None = None
    asked: list[str] = field(default_factory=list)

    def get_line(self, imsi: str) -> dict[str, object]:
        self.asked.append(imsi)
        if self.error is not None:
            raise self.error
        return self.body


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s, s.begin():
        plan = Plan(
            name="Weekly",
            price_kobo=100_000,
            validity_days=7,
            data_bytes=1_000_000,
            speed_ul_mbps=10,
            speed_dl_mbps=20,
            channels="desk",
            on_exhaustion="stop",
            state="on_sale",
        )
        customer = Customer(
            name="Ada Test",
            phone="2348000000011",
            email="ada@example.test",
            id_type="NIN",
            id_number="00000000001",
            address="1 Test Street",
            kyc_status="verified",
        )
        s.add_all([plan, customer])
        s.add(Sim(iccid="8923400000000000001", imsi=IMSI, batch="b", state="in_use"))
        s.add(Number(msisdn=NUMBER, state="in_use"))
        s.flush()
        s.add(
            Line(
                customer_id=customer.customer_id,
                iccid="8923400000000000001",
                imsi=IMSI,
                msisdn=NUMBER,
                plan_id=plan.plan_id,
                state="active",
            )
        )
    yield factory
    engine.dispose()


@pytest.fixture
def network() -> FakeNetwork:
    return FakeNetwork()


@pytest.fixture
def app(factory: sessionmaker[Session], network: FakeNetwork) -> FastAPI:
    app = make_app(factory, clock=lambda: NOW)
    app.dependency_overrides[get_client] = lambda: network
    return app


def _set_state(factory: sessionmaker[Session], state: str) -> None:
    with factory() as s, s.begin():
        line = s.get(Line, 1)
        assert line is not None
        line.state = state


IN_SERVICE = {
    "status": "active",
    "msisdn": NUMBER,
    "apns": ["internet", "ims"],
    "ue_ip": "10.45.0.2",
    "speed_ul_mbps": 10,
    "speed_dl_mbps": 20,
}


@pytest.mark.parametrize("role", ["agent", "noc", "auditor", "admin"])
def test_a_line_the_network_serves_as_sold_matches(
    factory: sessionmaker[Session], app: FastAPI, network: FakeNetwork, role: str
) -> None:
    network.body = IN_SERVICE
    body = signed_in(app, add_staff(factory, role)).get("/v1/lines/1/network").json()
    assert body == {
        "line_id": 1,
        **IN_SERVICE,
        "speed_ul_mbps": 10.0,
        "speed_dl_mbps": 20.0,
        "matches": True,
        "differences": [],
        "checked_at": int(NOW.timestamp()),
    }
    assert network.asked == [IMSI]


def test_an_expired_line_with_internet_still_on_does_not_match(
    factory: sessionmaker[Session], app: FastAPI, network: FakeNetwork
) -> None:
    _set_state(factory, "expired")
    network.body = IN_SERVICE
    body = signed_in(app, add_staff(factory)).get("/v1/lines/1/network").json()
    assert (body["matches"], body["differences"]) == (False, ["internet_on"])


def test_a_sim_ratellink_never_heard_of_is_unknown(
    factory: sessionmaker[Session], app: FastAPI, network: FakeNetwork
) -> None:
    network.error = RatelLinkError("RatelLink returned 404", status=404)
    body = signed_in(app, add_staff(factory)).get("/v1/lines/1/network").json()
    assert (body["status"], body["ue_ip"], body["apns"]) == ("unknown", None, [])
    assert body["differences"] == ["not_in_service"]


@pytest.mark.parametrize(
    "error",
    [RatelLinkError("get_line failed: timeout"), RatelLinkError("x", status=500), ValueError()],
)
def test_ratellink_not_answering_is_503_and_says_nothing_about_the_line(
    factory: sessionmaker[Session], app: FastAPI, network: FakeNetwork, error: Exception
) -> None:
    network.error = error
    response = signed_in(app, add_staff(factory)).get("/v1/lines/1/network")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "unavailable"


def test_odd_fields_from_ratellink_are_treated_as_absent(
    factory: sessionmaker[Session], app: FastAPI, network: FakeNetwork
) -> None:
    network.body = {"status": "active", "apns": "internet", "ue_ip": 7, "speed_ul_mbps": True}
    body = signed_in(app, add_staff(factory)).get("/v1/lines/1/network").json()
    assert (body["apns"], body["ue_ip"], body["speed_ul_mbps"]) == ([], None, None)
    assert body["differences"] == ["no_calls", "internet_off"]


def test_an_unknown_line_is_404_and_ratellink_is_not_asked(
    factory: sessionmaker[Session], app: FastAPI, network: FakeNetwork
) -> None:
    response = signed_in(app, add_staff(factory)).get("/v1/lines/99/network")
    assert response.status_code == 404
    assert network.asked == []


def test_a_caller_who_is_not_signed_in_is_refused(app: FastAPI, network: FakeNetwork) -> None:
    assert TestClient(app).get("/v1/lines/1/network").status_code == 401
    assert network.asked == []
