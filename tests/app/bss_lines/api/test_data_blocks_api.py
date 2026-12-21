"""`GET /v1/data-blocks` (ADR 0016), on SQLite: who core-up must cut off, and who may ask."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.bss_lines.api.data_gate import GateChanges
from app.bss_lines.models.lines import Customer, Line, Number, Plan, Sim
from app.bss_money.domain.entries import EntryKind, new_posting
from app.bss_money.repositories.sql import SqlLedgerRepository
from app.config import Settings
from app.db import Base
from app.main import create_app

KEY = "not-a-real-meter-key"  # synthetic
AUTH = {"Authorization": f"Bearer {KEY}"}

# (last digit of the IMSI, line state, the plan's on_exhaustion)
LINES = [
    (1, "active", "stop"),
    (2, "expired", "stop"),
    (3, "out_of_data", "stop"),
    (4, "out_of_data", "slow"),
    (5, "suspended", "stop"),
    (6, "expired", "slow"),
    (7, "terminated", "stop"),
]


def _imsi(n: int) -> str:
    return f"62100000000000{n}"


@pytest.fixture
def factory() -> Iterator[sessionmaker[Session]]:
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s, s.begin():
        plans = {
            mode: Plan(
                name=f"Weekly {mode}",
                price_kobo=100_000,
                validity_days=7,
                data_bytes=1_000_000,
                speed_ul_mbps=10,
                speed_dl_mbps=20,
                slow_ul_mbps=0.5 if mode == "slow" else None,
                slow_dl_mbps=1 if mode == "slow" else None,
                channels="desk",
                on_exhaustion=mode,
                state="on_sale",
            )
            for mode in ("stop", "slow")
        }
        customer = Customer(
            name="Ada Test",
            phone="2348000000011",
            email="ada@example.test",
            id_type="NIN",
            id_number="00000000001",
            address="1 Test Street",
            kyc_status="verified",
        )
        s.add_all([*plans.values(), customer])
        s.flush()
        for n, state, mode in LINES:
            iccid, msisdn = f"892340000000000000{n}", f"234800001001{n}"
            s.add(Sim(iccid=iccid, imsi=_imsi(n), batch="b", state="in_use"))
            s.add(Number(msisdn=msisdn, state="in_use"))
            s.flush()
            s.add(
                Line(
                    customer_id=customer.customer_id,
                    iccid=iccid,
                    imsi=_imsi(n),
                    msisdn=msisdn,
                    plan_id=plans[mode].plan_id,
                    state=state,
                )
            )
    yield factory
    engine.dispose()


def _client(factory: sessionmaker[Session], key: str | None = KEY) -> TestClient:
    app = create_app(Settings(meter_api_key=None if key is None else SecretStr(key)))
    app.state.session_factory = factory
    return TestClient(app)


def test_lists_the_expired_lines_and_those_out_of_data_on_a_plan_that_stops(
    factory: sessionmaker[Session],
) -> None:
    response = _client(factory).get("/v1/data-blocks", headers=AUTH)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["imsis"] == [_imsi(2), _imsi(3), _imsi(6)]
    assert body["count"] == 3
    assert len(body["version"]) == 16
    assert response.headers["cache-control"] == "no-store"


def test_the_version_changes_when_a_line_is_unblocked(factory: sessionmaker[Session]) -> None:
    client = _client(factory)
    before = client.get("/v1/data-blocks", headers=AUTH).json()
    assert client.get("/v1/data-blocks", headers=AUTH).json()["version"] == before["version"]
    with factory() as s, s.begin():
        line = s.query(Line).filter_by(imsi=_imsi(2)).one()
        line.state = "active"  # a plan was bought
    after = client.get("/v1/data-blocks", headers=AUTH).json()
    assert after["imsis"] == [_imsi(3), _imsi(6)]
    assert after["version"] != before["version"]


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer wrong-key"},
        {"Authorization": KEY},
        {"Authorization": "Bearer "},
    ],
    ids=["none", "wrong", "no-bearer", "empty"],
)
def test_needs_the_meter_key(factory: sessionmaker[Session], headers: dict[str, str]) -> None:
    response = _client(factory).get("/v1/data-blocks", headers=headers)
    assert response.status_code == 401
    assert "imsis" not in response.text


def test_without_a_configured_key_nobody_gets_in(factory: sessionmaker[Session]) -> None:
    response = _client(factory, key=None).get("/v1/data-blocks", headers=AUTH)
    assert response.status_code == 401


PATH = "/v1/data-blocks"
CURSOR = "X-Ratel-Gate-Cursor"


def test_idle_poll_returns_unchanged_cursor() -> None:
    changes = GateChanges()
    before = changes.cursor()
    assert asyncio.run(changes.wait(before, seconds=0.001)) == before


@pytest.mark.parametrize("channel", ["sms", "ussd"])
def test_wake_after_commit_without_duplicate_or_declined_sale(
    factory: sessionmaker[Session], channel: str, monkeypatch
) -> None:
    app = create_app(
        Settings(
            meter_api_key=SecretStr(KEY),
            pay_api_key=SecretStr("example"),
            ratel_link_api_key=SecretStr("test-link"),
        )
    )
    app.state.session_factory = factory
    with factory() as s, s.begin():
        line = s.get_one(Line, 2)
        plan = s.get_one(Plan, line.plan_id)
        plan.channels = "desk,sms,ussd"
        SqlLedgerRepository(s).append(new_posting(2, 100_000, EntryKind.TOP_UP, "qa:fund"))
        offer = {"plan_id": plan.plan_id, "channel": channel, "expected_price_kobo": 100_000}
        path = f"/v1/pay/lines/{line.msisdn}/purchases"
    changes = app.state.gate_changes
    waiting = Event()
    previous = changes.cursor()
    orig = changes.wait

    async def wait(cursor: str) -> str:
        waiting.set()
        return await orig(cursor, seconds=2)

    def activate(*args, **kwargs):
        assert changes.cursor() == previous

    monkeypatch.setattr(changes, "wait", wait)
    monkeypatch.setattr("app.main.RatelLinkClient.activate", activate)
    headers = {"Authorization": "Bearer example", "Idempotency-Key": "phone-1"}
    with TestClient(app) as client, ThreadPoolExecutor(1) as pool:
        assert client.get(PATH + "?watch=start").status_code == 401
        assert not waiting.is_set()
        assert _imsi(2) in client.get(PATH, headers=AUTH).json()["imsis"]
        future = pool.submit(client.get, PATH, params={"watch": previous}, headers=AUTH)
        assert waiting.wait(1)
        bought = client.post(path, headers=headers, json=offer)
        assert bought.status_code == 200 and not bought.json()["replayed"]
        notice = future.result(timeout=3)
        assert notice.status_code == 204 and not notice.content
        assert notice.headers["Cache-Control"] == "no-store"
        current = notice.headers[CURSOR]
        assert current != previous
        remaining = client.get(PATH, headers=AUTH).json()["imsis"]
        assert _imsi(2) not in remaining and _imsi(3) in remaining
        assert client.post(path, headers=headers, json=offer).json()["replayed"]
        headers["Idempotency-Key"] = "declined"
        assert client.post(path, headers=headers, json=offer).status_code == 409
        assert changes.cursor() == current
        assert client.get(PATH, params={"watch": previous}, headers=AUTH).headers[CURSOR] == current
