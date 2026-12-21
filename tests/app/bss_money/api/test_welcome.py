"""Activation and airtime, synthetic sale through staff routes with a fake network."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.api.lines import get_client
from app.bss_lines.models.lines import Customer, CustomerSms, Line, LineAudit, Plan, WelcomeWindow
from app.bss_lines.services.ratel_link_client import RatelLinkError
from app.bss_money.models.allowance import AllowanceBucket
from app.bss_money.models.ledger import LedgerEntry, Wallet
from app.bss_money.repositories.sql import SqlLedgerRepository, SqlMoneyReadRepository
from app.bss_money.services.prepaid import charge_sms
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in
from tests.app.bss_lines.fakes import FakeRatelLinkClient
from tests.app.bss_money.rating_data import add_bucket, seed_line
from tests.app.bss_money.sqlite_database import sqlite_engine

NOW = datetime(2026, 12, 18, 10, 20, tzinfo=UTC)
PATH = "/v1/lines/1/activate"
KEY = {"Idempotency-Key": "first-activation-1"}


@pytest.fixture
def factory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[sessionmaker[Session]]:
    monkeypatch.setattr("common.passwords._N", 2**10)
    engine = sqlite_engine(str(tmp_path / "welcome.db"))
    factory = sessionmaker(engine, expire_on_commit=False)
    with factory() as s, s.begin():
        seed_line(s, state="awaiting_activation")
        plan = s.get_one(Plan, 1)
        plan.validity_days = 7
        plan.data_bytes = 3_000_000_000
        plan.name = "Ratel Week"
    yield factory
    engine.dispose()


@pytest.fixture
def network() -> FakeRatelLinkClient:
    return FakeRatelLinkClient()


@pytest.fixture
def desk(factory, network):
    app = make_app(factory, clock=lambda: NOW)
    app.state.settings.welcome_plan_id = 1
    app.dependency_overrides[get_client] = lambda: network
    return signed_in(app, add_staff(factory, "agent"))


def start(desk: TestClient, key: str = "first-activation-1"):
    return desk.post(PATH, headers={"Idempotency-Key": key}, json={"welcome": True})


def test_grant_once_with_no_wallet_or_sale(factory, network, desk):
    assert desk.get("/v1/plans").json()["welcome"] == {"plan_id": 1, "airtime_kobo": 50_000}
    assert start(desk).json()["state"] == "active"
    assert start(desk).status_code == 200
    assert start(desk, "another-agent").status_code == 409
    assert len(network.calls) == 1
    (grant,) = desk.get("/v1/lines/1/receipts?kind=welcome").json()["records"]
    assert grant["amount_kobo"] == 50_000 and grant["balance_before_kobo"] == 0
    assert grant["data_bytes"] == 3_000_000_000 and grant["valid_from"] is grant["valid_to"] is None
    assert grant["status"] == "Waiting for connection"
    assert desk.get("/v1/lines/1").json()["pending_welcome_bytes"] == 3_000_000_000
    assert desk.get("/v1/lines").json()["lines"][0]["pending_welcome_bytes"] == 3_000_000_000
    with factory() as s:
        assert not s.scalars(select(AllowanceBucket)).all()
        assert s.get_one(Wallet, 1).balance_kobo == 50_000
    later = NOW + timedelta(days=21, seconds=15)
    desk.app.state.clock = lambda: later + timedelta(seconds=10)
    key = "synthetic-only-test" * 3
    desk.app.state.settings.welcome_attach_key = SecretStr(key)

    def event(at: datetime, imsi: str = "621000000000001"):
        return {"imsi": imsi, "at_us": int(at.timestamp() * 1_000_000)}

    def send(items, token=key):
        return desk.put(
            "/v1/network/reports",
            json={"connections": items},
            headers={"Authorization": "Bearer " + token},
        )

    assert desk.options("/v1/network/reports").headers["allow"] == "POST, PUT, OPTIONS"
    assert send([event(later)], "wrong").status_code == 401
    assert send([event(later + timedelta(hours=1))]).status_code == 422
    assert (
        send([event(NOW - timedelta(seconds=1)), event(later, "621000000000002")]).status_code
        == 200
    )
    with factory() as s:
        assert s.get_one(WelcomeWindow, 1).started_at is None
    assert send([event(later + timedelta(seconds=3)), event(later)]).status_code == 200
    assert send([event(later + timedelta(seconds=4))]).status_code == 200
    desk = signed_in(desk.app, "agent@example.test")
    assert desk.get("/v1/lines/1").json()["pending_welcome_bytes"] == 0
    (grant,) = desk.get("/v1/lines/1/receipts?kind=welcome").json()["records"]
    assert (
        grant["data_bytes"] == 3_000_000_000 and grant["valid_to"] - grant["valid_from"] == 604800
    )
    assert desk.get("/v1/lines/1/receipts?kind=top_up").json()["records"] == []
    with factory() as s:
        b = s.scalars(select(AllowanceBucket)).one()
        assert b.data_bytes_total == 3_000_000_000 and b.data_bytes_used == 0
        assert b.valid_from.replace(tzinfo=UTC) == later
        assert b.valid_to.replace(tzinfo=UTC) == later + timedelta(days=7)
        assert s.get_one(Wallet, 1).balance_kobo == 50_000
        entry = s.scalars(select(LedgerEntry)).one()
        assert (entry.kind, entry.amount_kobo, entry.reference) == ("welcome", 50_000, "welcome:1")
        assert not SqlLedgerRepository(s).mismatches()
        reads = SqlMoneyReadRepository(s)
        begin = entry.created_at - timedelta(seconds=1)
        end = entry.created_at + timedelta(seconds=1)
        assert reads.topped_up_between(begin, end) == 0
        assert reads.moved_between(begin, end).in_kobo == 0
        assert s.scalars(select(LineAudit)).one().actor == "staff:1"
        msg = s.scalars(select(CustomerSms)).one().text
        assert "3 GB for 7 days" in msg and "N500 airtime" in msg


def test_credit_spendable_after_data_expires(factory, desk):
    assert start(desk).status_code == 200
    with factory() as s, s.begin():
        s.get_one(Line, 1).state = "expired"
    _, cost = charge_sms(
        desk.app.state.prepaid_scope,
        message_id="message-1",
        sender="2348000000001",
        recipient="2348000000002",
        own_prefixes=("234800",),
        charge_from=NOW,
        now=NOW + timedelta(days=8),
        vat_rate_bps=750,
    )
    assert cost > 0
    with factory() as s:
        assert s.get_one(Wallet, 1).balance_kobo == 50_000 - cost
        assert not SqlLedgerRepository(s).mismatches()


def test_network_failure_rolls_back_and_retry_works(factory, desk, network):
    network.fail_on_activate = RatelLinkError("test unavailable", status=503)
    assert start(desk).status_code == 502
    with factory() as s:
        assert s.get_one(Line, 1).state == "awaiting_activation"
        for model in (Wallet, LedgerEntry, AllowanceBucket, CustomerSms, LineAudit):
            assert s.scalar(select(model)) is None
    network.fail_on_activate = None
    assert start(desk).status_code == 200
    with factory() as s:
        assert s.get_one(Wallet, 1).balance_kobo == 50_000


@pytest.mark.parametrize(
    "reason",
    [
        "blocked",
        "pending",
        "active",
        "wrong_plan",
        "other_days",
        "more_data",
        "old_2gb",
        "retired",
        "disabled",
        "previous_allowance",
    ],
)
def test_cannot_issue_to_ineligible_line(factory, network, desk, reason):
    with factory() as s, s.begin():
        if reason == "blocked":
            s.get_one(Customer, 1).blocked = True
        elif reason == "pending":
            s.get_one(Customer, 1).kyc_status = "pending"
        elif reason == "active":
            s.get_one(Line, 1).state = "active"
        elif reason == "wrong_plan":
            desk.app.state.settings.welcome_plan_id = 2
        elif reason == "other_days":
            s.get_one(Plan, 1).validity_days = 30
        elif reason == "old_2gb":
            s.get_one(Plan, 1).data_bytes = 2_000_000_000
        elif reason == "more_data":
            s.get_one(Plan, 1).data_bytes *= 10
        elif reason == "retired":
            s.get_one(Plan, 1).state = "retired"
        elif reason == "disabled":
            desk.app.state.settings.welcome_plan_id = 0
        else:
            from tests.app.bss_money.rating_data import SeededLine

            add_bucket(s, SeededLine(1, s.get_one(Line, 1).imsi, 1), 10)
    if reason in ("retired", "old_2gb", "more_data", "other_days"):
        assert desk.get("/v1/plans").json().get("welcome") is None
    assert start(desk).status_code == 409
    assert not network.calls
    with factory() as s:
        assert s.scalar(select(LedgerEntry)) is None
        assert s.scalar(select(CustomerSms)) is None


def test_amount_cannot_come_from_desk_or_anonymous_call(factory, desk):
    assert (
        desk.post(PATH, json={"welcome": True, "airtime_kobo": 90000}, headers=KEY).status_code
        == 422
    )
    assert start(TestClient(desk.app)).status_code in (401, 403)
    assert start(signed_in(desk.app, add_staff(factory, "auditor"))).status_code == 403
    with factory() as s:
        assert s.scalar(select(LedgerEntry)) is None


def test_only_first_real_connection_releases_data_and_replaces_no_airtime(factory, desk):
    from app.bss_lines.repositories.data_gate_sql import stopped_imsis
    from app.bss_money.repositories.sql import SqlPurchaseRepository

    with factory() as s, s.begin():
        line = s.get_one(Line, 1)
        line.state = "expired"
        s.add(
            WelcomeWindow(
                line_id=1,
                plan_id=1,
                offer_name="Original weekly",
                data_bytes=2_000_000_000,
                validity_days=7,
                armed_at=NOW,
            )
        )
        s.flush()
        assert stopped_imsis(s) == [line.imsi]
        repo = SqlPurchaseRepository(s)
        repo.confirm_attach(line.imsi, NOW - timedelta(days=1))
        assert line.state == "expired"
        repo.confirm_attach(line.imsi, NOW + timedelta(days=5))
        repo.confirm_attach(line.imsi, NOW + timedelta(days=11))
        assert line.state == "active"
        assert stopped_imsis(s) == []
        assert not s.scalars(select(LedgerEntry)).all()
        b = s.scalars(select(AllowanceBucket)).one()
        assert b.data_bytes_total == 2_000_000_000 and b.data_bytes_used == 0
        assert b.valid_to.replace(tzinfo=UTC) == NOW + timedelta(days=12)
