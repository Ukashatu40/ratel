"""Super Admin-only, one-time allowance grants with no financial side effects."""

# ruff: noqa: F811
from datetime import timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.models.lines import Bundle, CustomerSms, Line, LineAudit, WelcomeWindow
from app.bss_lines.repositories.data_gate_sql import stopped_imsis
from app.bss_money.models.allowance import AllowanceBucket, AllowanceReceipt, ComplimentaryGrant
from app.bss_money.models.ledger import Wallet
from app.bss_money.repositories.sql import SqlMoneyReadRepository
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in
from tests.app.bss_money.api.test_purchases_api import NOW, entries, factory  # noqa: F401

URL = "/v1/lines/1/complimentary-bundles"
KEY = {"Idempotency-Key": "once-1"}
BODY = {
    "bundle_id": 1,
    "reason": "goodwill",
    "expected_name": "1GB",
    "expected_data_bytes": 1000000000,
    "expected_validity_days": 3,
}


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


def test_admin_session_and_csrf_required(factory: sessionmaker[Session]) -> None:
    app = make_app(factory, clock=lambda: NOW)
    assert TestClient(app).post(URL, json=BODY, headers=KEY).status_code == 401
    for role in ("agent", "auditor", "noc"):
        staff = signed_in(app, add_staff(factory, role))
        assert staff.post(URL, json=BODY, headers=KEY).status_code == 403
    admin = signed_in(app, add_staff(factory, "admin"))
    bare = TestClient(app)
    bare.cookies.update(admin.cookies)
    assert bare.post(URL, json=BODY, headers=KEY).status_code == 403
    assert admin.post(URL, json=BODY).status_code == 422
    for delta in (
        {"reason": "arbitrary"},
        {"bundle_id": True},
        {"plan_id": 1},
        {"price_kobo": 0},
        {"data_bytes": 1},
    ):
        assert admin.post(URL, json={**BODY, **delta}, headers=KEY).status_code == 422
    with factory() as s:
        assert s.scalar(select(AllowanceBucket)) is None


@pytest.mark.parametrize("state", ["active", "out_of_data", "expired"])
def test_grant_and_replay_preserve_line_and_money(
    factory: sessionmaker[Session], state: str
) -> None:
    app = make_app(factory, clock=lambda: NOW)
    app.state.restore_line_now = Mock()
    admin = signed_in(app, add_staff(factory, "admin"))
    with factory.begin() as s:
        line = s.get_one(Line, 1)
        line.state = state
        line.renewal_price_kobo = 107500
        line.renewal_version = 3
        s.add(
            AllowanceBucket(
                line_id=1,
                source_kind="plan",
                source_id=1,
                data_bytes_total=100,
                data_bytes_used=25,
                valid_from=NOW,
                valid_to=NOW + timedelta(days=1),
            )
        )
    before = entries(factory)
    first = admin.post(URL, json=BODY, headers=KEY)
    assert first.status_code == 200, first.text
    assert first.json() == {
        "name": "1GB",
        "bucket_id": 2,
        "data_bytes": 10**9,
        "valid_to": int((NOW + timedelta(days=3)).timestamp()),
        "replayed": False,
    }
    with factory.begin() as s:
        s.get_one(Bundle, 1).name = "Renamed"
        s.get_one(Bundle, 1).state = "retired"
    replay = admin.post(URL, json=BODY, headers=KEY)
    assert replay.json() == {**first.json(), "replayed": True}
    assert admin.post(URL, json={**BODY, "reason": "promotion"}, headers=KEY).status_code == 409
    other = signed_in(app, add_staff(factory, "admin", "other@example.test"))
    assert other.post(URL, json=BODY, headers=KEY).status_code == 409
    assert admin.post(URL, json=BODY, headers={"Idempotency-Key": "new"}).status_code == 409
    app.state.restore_line_now.assert_called_once_with(1, NOW)
    assert entries(factory) == before
    with factory() as s:
        line = s.get_one(Line, 1)
        assert (line.plan_id, line.renewal_price_kobo, line.renewal_version) == (1, 107500, 3)
        assert s.get_one(Wallet, 1).balance_kobo == 200000
        assert s.get_one(AllowanceBucket, 1).data_bytes_used == 25
        rows = SqlMoneyReadRepository(s).line_allowance(1, active_at=NOW)
        assert [(r.name, r.bucket.remaining_bytes) for r in rows] == [
            ("Weekly", 75),
            ("1GB", 10**9),
        ]
        assert s.scalar(select(func.count()).select_from(ComplimentaryGrant)) == 1
        assert s.scalar(select(AllowanceReceipt)) is None
        notice = s.scalars(select(CustomerSms)).one()
        assert (notice.line_id, notice.dedupe_key, notice.sent_at) == (1, "complimentary:2", None)
        assert notice.kind == "purchase"
        assert "1 GB of free data" in notice.text and "expires on" in notice.text
        assert "No airtime was deducted." in notice.text and "goodwill" not in notice.text
        audit = s.scalars(select(LineAudit)).one()
        assert audit.actor == "staff:1" and "goodwill" in audit.reason and "1GB" in audit.reason


def test_zero_airtime_and_pending_welcome(factory: sessionmaker[Session]) -> None:
    with factory.begin() as s:
        s.get_one(Line, 1).state = "active"
        s.add(
            WelcomeWindow(
                line_id=1,
                plan_id=1,
                offer_name="Weekly",
                armed_at=NOW,
                validity_days=7,
                data_bytes=3 * 10**9,
            )
        )
        s.get_one(Wallet, 1).balance_kobo = 0
    app = make_app(factory, clock=lambda: NOW)
    admin = signed_in(app, add_staff(factory, "admin"))
    with factory() as s:
        assert stopped_imsis(s)
    assert admin.post(URL, json=BODY, headers=KEY).status_code == 200
    with factory() as s:
        assert not stopped_imsis(s)
        window = s.get_one(WelcomeWindow, 1)
        assert window.started_at is None and window.pending == 3000000000
        assert s.get_one(Wallet, 1).balance_kobo == 0


def test_stale_terms_and_ineligible_lines_refused(factory: sessionmaker[Session]) -> None:
    app = make_app(factory, clock=lambda: NOW)
    app.state.restore_line_now = Mock()
    admin = signed_in(app, add_staff(factory, "admin"))
    for delta in (
        {"expected_validity_days": 7},
        {"expected_data_bytes": 200},
        {"expected_name": "XX"},
        {"bundle_id": 404},
    ):
        assert admin.post(URL, json={**BODY, **delta}, headers=KEY).status_code == 409
    assert admin.post(URL.replace("/1/", "/99/"), json=BODY, headers=KEY).status_code == 404
    for state in ("awaiting_activation", "suspended", "terminated"):
        with factory.begin() as s:
            s.get_one(Line, 1).state = state
        assert admin.post(URL, json=BODY, headers=KEY).status_code == 409
    app.state.restore_line_now.assert_not_called()
    with factory() as s:
        assert s.scalar(select(AllowanceBucket)) is None and s.scalar(select(LineAudit)) is None
        assert s.scalar(select(CustomerSms)) is None
