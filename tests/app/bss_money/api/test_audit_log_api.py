"""The audit log (ADR 0020): one list over every history, in order, without gaps or repeats."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.models.lines import CustomerAudit, LineAudit
from app.bss_lines.models.staff import DeskAudit
from app.bss_money.models.catalogue import CatalogueAudit
from app.bss_money.models.vouchers import VoucherBatch, VoucherEvent
from app.db import Base
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in, utc
from tests.app.bss_money.rating_data import seed_line
from tests.app.bss_money.sqlite_database import sqlite_engine

T0 = utc(2026, 12, 24, 9, 0)
EPOCH = int(T0.timestamp())


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "audit.db"))
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


def seed_histories(session: Session) -> None:
    """One or two entries in each history; four of them share the moment T0."""
    seed_line(session)
    session.add(
        VoucherBatch(
            batch_id=1,
            name="T-1",
            face_value_kobo=10_000,
            card_count=1,
            state="requested",
            requested_by="admin@example.test",
            idempotency_key="b1",
        )
    )
    session.flush()

    def at(minutes: int) -> dict[str, Any]:
        return {"created_at": T0 + timedelta(minutes=minutes)}

    session.add_all(
        [
            LineAudit(line_id=1, from_state="reserved", to_state="active", actor="staff:1",
                      reason="Sold", **at(0)),
            LineAudit(line_id=1, from_state="active", to_state="active", actor="selfcare:ussd",
                      reason="Renewal on", **at(0)),
            LineAudit(line_id=1, from_state="active", to_state="expired",
                      actor="system:rating-job", reason="Plan ended", **at(5)),
            CustomerAudit(customer_id=1, action="registered", actor="staff:1", reason="Walk-in",
                          **at(0)),
            CatalogueAudit(actor="admin@example.test", action="update_settings", offer_kind=None,
                           offer_id=None, reason="New rates", detail="onnet 10", **at(0)),
            CatalogueAudit(actor="left@example.test", action="retire_plan", offer_kind="plan",
                           offer_id=1, reason="Ended", detail="", **at(1)),
            VoucherEvent(batch_id=1, voucher_id=None, actor="admin@example.test",
                         action="requested", reason="", detail="1 card", **at(2)),
            DeskAudit(area="stock", action="sims_added", actor="stock_cli", staff_id=None,
                      reason="", detail="3 added, 0 already in stock", **at(3)),
            DeskAudit(area="report", action="ncc_kyc_downloaded", actor="staff:1", staff_id=None,
                      reason="", detail="2026-11, 4 rows", **at(4)),
        ]
    )  # fmt: skip


@pytest.fixture
def admin(factory: sessionmaker[Session]) -> TestClient:
    client = signed_in(make_app(factory), add_staff(factory, "admin"))
    with factory() as session, session.begin():
        seed_histories(session)
    return client


def _items(client: TestClient, query: str = "") -> list[dict[str, Any]]:
    response = client.get(f"/v1/audit?to={EPOCH + 3600}&from={EPOCH}{query}")
    assert response.status_code == 200, response.text
    items: list[dict[str, Any]] = response.json()["items"]
    return items


ALL = ["line-3", "report-3", "stock-2", "voucher-1", "catalogue-2",
       "customer-1", "line-2", "line-1", "catalogue-1"]  # fmt: skip


def test_every_history_is_in_one_list_newest_first(admin: TestClient) -> None:
    assert [i["entry_id"] for i in _items(admin)] == ALL


@pytest.mark.parametrize("limit", [1, 2, 3, 4])
def test_the_pages_join_up_where_entries_share_a_moment(admin: TestClient, limit: int) -> None:
    seen: list[str] = []
    cursor = ""
    while True:
        page = admin.get(
            f"/v1/audit?from={EPOCH}&to={EPOCH + 3600}&limit={limit}"
            + (f"&cursor={cursor}" if cursor else "")
        ).json()
        assert len(page["items"]) <= limit
        seen += [i["entry_id"] for i in page["items"]]
        if page["next_cursor"] is None:
            break
        cursor = page["next_cursor"]
    assert seen == ALL


def test_an_entry_says_who_what_and_which_record(admin: TestClient) -> None:
    by_id = {i["entry_id"]: i for i in _items(admin)}
    assert by_id["line-1"] == {
        "entry_id": "line-1",
        "at": EPOCH,
        "area": "line",
        "action": "state_changed",
        "actor": {"kind": "staff", "staff_id": 1, "name": "Test admin"},
        "target": {"type": "line", "id": 1},
        "reason": "Sold",
        "detail": "reserved to active",
    }
    same_state = by_id["line-2"]
    assert (same_state["action"], same_state["detail"]) == ("line_changed", None)
    assert same_state["actor"] == {"kind": "customer", "staff_id": None, "name": "selfcare:ussd"}
    # named by email in this history, and still matched to the account
    assert by_id["catalogue-1"]["actor"]["staff_id"] == 1
    assert by_id["catalogue-1"]["target"] == {"type": "settings", "id": None}
    # an email with no account left to match keeps what was recorded
    assert by_id["catalogue-2"]["actor"] == {
        "kind": "staff",
        "staff_id": None,
        "name": "left@example.test",
    }
    assert by_id["voucher-1"]["target"] == {"type": "voucher_batch", "id": 1}
    assert by_id["stock-2"]["actor"]["kind"] == "system"


def test_the_filters(admin: TestClient) -> None:
    def ids(query: str) -> list[str]:
        return [i["entry_id"] for i in _items(admin, query)]

    assert ids("&area=line") == ["line-3", "line-2", "line-1"]
    assert ids("&area=stock") == ["stock-2"]
    assert ids("&actor_kind=system") == ["line-3", "stock-2"]
    assert ids("&actor_kind=customer") == ["line-2"]
    kinds = [len(ids(f"&actor_kind={k}")) for k in ("staff", "system", "customer")]
    assert sum(kinds) == len(ALL)  # every entry is exactly one kind
    # both ways a history names this person
    assert ids("&staff_id=1") == ["report-3", "voucher-1", "customer-1", "line-1", "catalogue-1"]
    assert ids("&staff_id=999") == []


def test_a_range_includes_its_start_and_not_its_end(admin: TestClient) -> None:
    body = admin.get(f"/v1/audit?from={EPOCH + 60}&to={EPOCH + 120}").json()
    assert [i["entry_id"] for i in body["items"]] == ["catalogue-2"]


@pytest.mark.parametrize(
    "query",
    ["cursor=x", "cursor=1.line", "cursor=1.nothing.1", "cursor=9e9.line.1", "cursor=1.line.-1",
     f"cursor={10**30}.line.1", f"cursor=1.line.{10**30}", "area=money", "limit=0", "limit=201",
     "from=-1", f"to={10**15}"],
)  # fmt: skip
def test_a_bad_query_is_422(admin: TestClient, query: str) -> None:
    assert admin.get(f"/v1/audit?{query}").status_code == 422


def test_an_account_change_is_in_the_log(admin: TestClient) -> None:
    items = admin.get("/v1/audit?area=staff").json()["items"]
    assert [(i["action"], i["target"], i["actor"]["name"]) for i in items] == [
        ("account_created", {"type": "staff", "id": 1}, "staff_cli")
    ]
