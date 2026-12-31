"""The NCC monthly KYC report over HTTP, on SQLite. Synthetic data only."""

from __future__ import annotations

import io
import logging
import zipfile
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.bss_lines.models.lines import (
    Customer,
    CustomerNimcRecord,
    Line,
    LineAudit,
    Number,
    Plan,
    Sim,
)
from app.bss_lines.models.staff import DeskAudit
from app.db import Base
from tests.app.bss_lines.desk_helpers import add_staff, make_app, signed_in, utc

T0 = utc(2026, 12, 14, 12, 0)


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


def seed(factory: sessionmaker[Session]) -> None:
    """Five customers; only Ada (two numbers, one terminated) and Bola belong in December."""
    with factory.begin() as s:
        plan = Plan(
            name="Weekly",
            price_kobo=70_000,
            validity_days=7,
            data_bytes=3_000_000_000,
            speed_ul_mbps=10,
            speed_dl_mbps=20,
            channels="data",
            on_exhaustion="stop",
            state="on_sale",
        )
        s.add(plan)
        people = [  # name, kyc, matched at, lines (state)
            ("Ada", "verified", datetime(2026, 12, 3, tzinfo=UTC), ["active", "terminated"]),
            ("Bola", "verified", datetime(2026, 12, 20, tzinfo=UTC), ["awaiting_activation"]),
            ("Chi", "verified", datetime(2026, 11, 30, 22, tzinfo=UTC), ["active"]),  # Nov WAT
            ("Dan", "rejected", datetime(2026, 12, 5, tzinfo=UTC), ["active"]),
            ("Eko", "verified", datetime(2026, 12, 6, tzinfo=UTC), []),  # no number
        ]
        n = 0
        for i, (name, kyc, matched, lines) in enumerate(people):
            c = Customer(
                name=f"{name} Test",
                phone=f"0800000000{i}",
                email=f"{name.lower()}@example.test",
                id_type="NIN",
                id_number=f"0000000000{i}",
                address="typed",
                kyc_status=kyc,
                date_of_birth=date(1990, 2, 1),
                state_of_origin="Kano",
                lga="Nassarawa",
            )
            s.add(c)
            s.flush()
            s.add(
                CustomerNimcRecord(
                    customer_id=c.customer_id,
                    first_name=name,
                    middle_name="",
                    last_name="Test",
                    date_of_birth=date(1990, 2, 1),
                    gender="x",
                    phone="00000000000",
                    address=f"nimc {name}",
                    photo="",
                    source="bia",
                    matched_at=matched,
                )
            )
            for state in lines:
                n += 1
                iccid, msisdn, imsi = (
                    f"8923400000000000{n:03d}",
                    f"2342060000{n:03d}",
                    f"62100000000{n:04d}",
                )
                s.add(Sim(iccid=iccid, imsi=imsi, batch="b1", state="in_use"))
                s.add(Number(msisdn=msisdn, state="in_use"))
                s.flush()
                line = Line(
                    customer_id=c.customer_id,
                    iccid=iccid,
                    imsi=imsi,
                    msisdn=msisdn,
                    plan_id=plan.plan_id,
                    state=state,
                )
                s.add(line)
                s.flush()
                if state != "awaiting_activation":
                    s.add(
                        LineAudit(
                            line_id=line.line_id,
                            from_state="awaiting_activation",
                            to_state="active",
                            actor="staff:1",
                            reason="activated",
                            created_at=matched + timedelta(hours=1, minutes=n),
                        )
                    )


@pytest.fixture
def clients(factory: sessionmaker[Session]) -> tuple[TestClient, TestClient]:
    seed(factory)
    app = make_app(factory, clock=lambda: T0)
    return signed_in(app, add_staff(factory, "agent")), signed_in(app, add_staff(factory, "admin"))


def sheet(body: bytes) -> list[list[str]]:
    import re
    from xml.sax.saxutils import unescape

    with zipfile.ZipFile(io.BytesIO(body)) as z:
        xml = z.read("xl/worksheets/sheet1.xml").decode()
    return [
        [unescape(v) for v in re.findall(r"<t xml:space=\"preserve\">(.*?)</t>", row)]
        for row in re.findall(r"<row [^>]*>(.*?)</row>", xml)
    ]


def test_the_month_holds_verified_matched_customers_with_a_number(
    clients: tuple[TestClient, TestClient],
) -> None:
    response = clients[1].get("/v1/reports/ncc-kyc?month=2026-12")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/vnd.openxmlformats")
    assert "ratelplus-ncc-kyc-2026-12.xlsx" in response.headers["content-disposition"]
    table = sheet(response.content)
    assert [r[4] for r in table[1:]] == ["Ada", "Bola"]
    ada, bola = table[1], table[2]
    assert ada[1] == "02060000001"  # the terminated number is left out
    assert ada[2] == "00000000000" and ada[3] == "Match" and ada[12] == "nimc Ada"
    assert ada[11] == "08000000000"  # the phone typed at registration
    assert ada[9:11] == ["Kano", "Nassarawa"]
    assert ada[13:17] == ["Completed", "Agent", "2026-12-03 01:00:00", "2026-12-03 02:01:00"]
    assert bola[13] == "Pending" and bola[16] == ""


def test_november_in_wat_includes_a_late_utc_evening(
    clients: tuple[TestClient, TestClient],
) -> None:
    table = sheet(clients[1].get("/v1/reports/ncc-kyc?month=2026-11").content)
    assert [r[4] for r in table[1:]] == ["Chi"]  # 22:00 UTC on 30 Nov is 23:00 WAT: November
    table = sheet(clients[1].get("/v1/reports/ncc-kyc?month=2026-12").content)
    assert "Chi" not in [r[4] for r in table[1:]]


def test_only_admins_may_download(clients: tuple[TestClient, TestClient]) -> None:
    assert clients[0].get("/v1/reports/ncc-kyc?month=2026-12").status_code == 403


@pytest.mark.parametrize("month", ["2026-13", "2026-1", "december", ""])
def test_a_bad_month_is_422(clients: tuple[TestClient, TestClient], month: str) -> None:
    assert clients[1].get(f"/v1/reports/ncc-kyc?month={month}").status_code == 422


def test_the_download_is_logged_without_its_content(
    clients: tuple[TestClient, TestClient], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    clients[1].get("/v1/reports/ncc-kyc?month=2026-12")
    assert "ncc_kyc.exported" in caplog.text
    for secret in ("00000000000", "nimc Ada", "Nassarawa", "02060000001"):
        assert secret not in caplog.text


def test_each_download_is_in_the_audit_log_and_a_refused_one_is_not(
    clients: tuple[TestClient, TestClient], factory: sessionmaker[Session]
) -> None:
    clients[0].get("/v1/reports/ncc-kyc?month=2026-12")
    rows = len(sheet(clients[1].get("/v1/reports/ncc-kyc?month=2026-12").content)) - 1
    with factory() as session:
        found = session.scalars(select(DeskAudit).where(DeskAudit.area == "report")).all()
    assert [(r.action, r.detail) for r in found] == [
        ("ncc_kyc_downloaded", f"2026-12, {rows} rows")
    ]
    assert found[0].actor.startswith("staff:")
