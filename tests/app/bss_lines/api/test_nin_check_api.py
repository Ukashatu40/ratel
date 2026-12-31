"""The NIN check over HTTP on SQLite, with a fake BIA that counts paid lookups. Synthetic data."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.bss_lines.domain.nin_match import NimcIdentity
from app.bss_lines.models.lines import CustomerAudit, CustomerNimcRecord
from app.bss_lines.services.bia_client import BiaError
from app.db import Base
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in, utc

T0 = utc(2026, 12, 14, 12, 0)
NIN = "00000000000"
TEST_PERSON = NimcIdentity(
    "Test",
    "",
    "Person",
    "01-02-1990",
    gender="x",
    phone="00000000000",
    address="synthetic",
    photo="c3ludGhldGlj",
)


class FakeBia:
    def __init__(self, *answers: NimcIdentity | Exception | None) -> None:
        self.answers = list(answers)
        self.calls = 0

    def lookup(self, nin: str) -> NimcIdentity | None:
        self.calls += 1
        answer = self.answers.pop(0) if self.answers else None
        if isinstance(answer, Exception):
            raise answer
        return answer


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
def app(factory: sessionmaker[Session]):  # type: ignore[no-untyped-def]
    app = make_app(factory, clock=lambda: T0)
    app.state.nin_lookup = FakeBia(TEST_PERSON)
    return app


@pytest.fixture
def care(app, factory: sessionmaker[Session]) -> TestClient:  # type: ignore[no-untyped-def]
    return signed_in(app, add_staff(factory, "agent"))


def register(client: TestClient, **changes: Any) -> int:
    body = {
        "name": "Test Person",
        "phone": "2348000000001",
        "email": "person@example.test",
        "id_type": "NIN",
        "id_number": NIN,
        "address": "1 Test Street",
        "kyc_status": "pending",
        "date_of_birth": "1990-02-01",
    } | changes
    response = client.post("/v1/customers", json=body)
    assert response.status_code == 201, response.text
    return int(response.json()["customer_id"])


def check(client: TestClient, customer_id: int) -> dict[str, Any]:
    response = client.post(f"/v1/customers/{customer_id}/nin-check")
    assert response.status_code == 200, response.text
    return dict(response.json())


def history(factory: sessionmaker[Session], customer_id: int) -> list[tuple[str, str]]:
    with factory() as s:
        rows = s.scalars(
            select(CustomerAudit)
            .where(CustomerAudit.customer_id == customer_id)
            .order_by(CustomerAudit.id)
        )
        return [(r.action, r.actor) for r in rows]


def test_a_match_verifies_a_pending_customer_as_bia(care: TestClient, factory, app) -> None:  # type: ignore[no-untyped-def]
    cid = register(care)
    assert check(care, cid) == {"outcome": "matched", "kyc_status": "verified", "checked": True}
    assert care.get(f"/v1/customers/{cid}").json()["kyc_status"] == "verified"
    assert ("nin_checked", "staff:1") in history(factory, cid)
    assert ("kyc_verified", "bia") in history(factory, cid)
    assert app.state.nin_lookup.calls == 1


def nimc_record(factory: sessionmaker[Session], customer_id: int) -> CustomerNimcRecord | None:
    with factory() as s:
        return s.get(CustomerNimcRecord, customer_id)


def test_a_match_keeps_the_nimc_record_for_the_ncc_report(care: TestClient, factory) -> None:  # type: ignore[no-untyped-def]
    cid = register(care)
    check(care, cid)
    kept = nimc_record(factory, cid)
    assert kept is not None
    assert (kept.first_name, kept.last_name, kept.gender, kept.phone, kept.address, kept.photo) == (
        "Test", "Person", "x", "00000000000", "synthetic", "c3ludGhldGlj",
    )  # fmt: skip
    assert kept.date_of_birth.isoformat() == "1990-02-01" and kept.source == "bia"


def test_a_mismatch_keeps_no_nimc_record(care: TestClient, factory) -> None:  # type: ignore[no-untyped-def]
    cid = register(care, date_of_birth="1991-02-01")
    check(care, cid)
    assert nimc_record(factory, cid) is None


def test_a_later_match_replaces_the_record(care: TestClient, app, factory) -> None:  # type: ignore[no-untyped-def]
    cid = register(care, kyc_status="rejected")
    check(care, cid)
    with factory.begin() as s:
        s.execute(update(CustomerAudit).values(created_at=T0 - timedelta(minutes=11)))
    app.state.nin_lookup = FakeBia(
        NimcIdentity("Test", "Middle", "Person", "1990-02-01", address="moved")
    )
    check(care, cid)
    kept = nimc_record(factory, cid)
    assert kept is not None and kept.address == "moved" and kept.middle_name == "Middle"


def test_the_date_of_birth_is_stored_and_returned(care: TestClient) -> None:
    cid = register(care)
    assert care.get(f"/v1/customers/{cid}").json()["date_of_birth"] == "1990-02-01"


def test_a_mismatch_leaves_kyc_for_an_admin(care: TestClient, factory) -> None:  # type: ignore[no-untyped-def]
    cid = register(care, date_of_birth="1991-02-01")
    assert check(care, cid)["outcome"] == "dob_mismatch"
    assert care.get(f"/v1/customers/{cid}").json()["kyc_status"] == "pending"
    assert ("kyc_verified", "bia") not in history(factory, cid)


def test_a_rejected_customer_is_not_taken_back_by_a_match(care: TestClient) -> None:
    cid = register(care, kyc_status="rejected")
    result = check(care, cid)
    assert result["outcome"] == "matched" and result["kyc_status"] == "rejected"


@pytest.mark.parametrize(
    ("changes", "outcome"),
    [({"date_of_birth": None}, "no_dob"), ({"id_number": "123"}, "not_a_nin")],
)
def test_bia_is_not_paid_when_it_cannot_help(
    care: TestClient,
    app,
    changes: dict,
    outcome: str,  # type: ignore[no-untyped-def]
) -> None:
    cid = register(care, **changes)
    assert check(care, cid) == {"outcome": outcome, "kyc_status": "pending", "checked": False}
    assert app.state.nin_lookup.calls == 0


def test_a_second_check_within_ten_minutes_is_not_paid(care: TestClient, app, factory) -> None:  # type: ignore[no-untyped-def]
    cid = register(care, date_of_birth="1991-02-01")
    check(care, cid)
    with factory.begin() as s:
        s.execute(update(CustomerAudit).values(created_at=T0 - timedelta(minutes=5)))
    assert check(care, cid)["outcome"] == "too_soon"
    assert app.state.nin_lookup.calls == 1  # a found record is not asked again


def test_after_ten_minutes_it_may_check_again(care: TestClient, app, factory) -> None:  # type: ignore[no-untyped-def]
    cid = register(care, date_of_birth="1991-02-01")
    check(care, cid)
    with factory.begin() as s:
        s.execute(update(CustomerAudit).values(created_at=T0 - timedelta(minutes=11)))
    app.state.nin_lookup = FakeBia(TEST_PERSON)
    assert check(care, cid)["outcome"] == "dob_mismatch"


def test_a_no_match_is_asked_once_more(care: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    app.state.nin_lookup = FakeBia(None, TEST_PERSON)
    assert check(care, register(care))["outcome"] == "matched"
    assert app.state.nin_lookup.calls == 2


def test_two_no_matches_are_not_found(care: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    app.state.nin_lookup = FakeBia(None, None)
    assert check(care, register(care))["outcome"] == "not_found"


def test_a_provider_error_is_reported_and_logged_without_personal_data(
    care: TestClient,
    app,
    caplog: pytest.LogCaptureFixture,  # type: ignore[no-untyped-def]
) -> None:
    app.state.nin_lookup = FakeBia(BiaError("BIA refused the check (401, Unauthorized)"))
    caplog.set_level(logging.DEBUG)
    result = check(care, register(care))
    assert result == {"outcome": "provider_error", "kyc_status": "pending", "checked": True}
    assert NIN not in caplog.text and "Test Person" not in caplog.text
    assert "1990-02-01" not in caplog.text


def test_a_match_logs_no_personal_data(
    care: TestClient,
    caplog: pytest.LogCaptureFixture,  # type: ignore[no-untyped-def]
) -> None:
    caplog.set_level(logging.DEBUG)
    assert check(care, register(care))["outcome"] == "matched"
    for secret in (NIN, "Person", "1990", "synthetic", "c3ludGhldGlj", "00000000000"):
        assert secret not in caplog.text


def test_no_key_means_503(care: TestClient, app) -> None:  # type: ignore[no-untyped-def]
    app.state.nin_lookup = None
    assert care.post(f"/v1/customers/{register(care)}/nin-check").status_code == 503


def test_an_unknown_customer_is_404(care: TestClient) -> None:
    assert care.post("/v1/customers/999/nin-check").status_code == 404


def test_signed_out_is_401(app) -> None:  # type: ignore[no-untyped-def]
    assert TestClient(app).post("/v1/customers/1/nin-check").status_code == 401
