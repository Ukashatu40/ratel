"""The operator tool: plans, bundles, wallets and purchases for the lab and the demo."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.bss_lines.models.lines import CustomerSms
from app.bss_lines.models.lines import Plan as PlanRow
from app.bss_money.models.allowance import AllowanceBucket
from app.bss_money.models.ledger import LedgerEntry
from app.bss_money.ops_cli import main
from app.db import Base
from app.meter_api.models import CallRecordModel
from tests.app.bss_money.rating_data import seed_line

PLAN = [
    "plan",
    "add",
    "--name",
    "Demo 100 KB",
    "--price-kobo",
    "100000",
    "--validity-days",
    "30",
    "--data-bytes",
    "100000",
    "--up-mbps",
    "5",
    "--down-mbps",
    "10",
    "--on-exhaustion",
    "slow",
    "--slow-up-mbps",
    "0.5",
    "--slow-down-mbps",
    "1",
]


@pytest.fixture
def database(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> str:
    url = f"sqlite+pysqlite:///{tmp_path / 'bss.db'}"
    engine = create_engine(url)
    Base.metadata.create_all(engine)
    with Session(engine) as session, session.begin():
        seed_line(session)  # line 1, with its own plan (id 1)
    engine.dispose()
    monkeypatch.setenv("DATABASE_URL", url)
    return url


def _count(url: str, table: type) -> int:
    engine = create_engine(url)
    with Session(engine) as session:
        value = session.scalar(select(func.count()).select_from(table))
    engine.dispose()
    return value or 0


def test_a_plan_is_added_listed_and_retired(
    database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(PLAN) == 0
    assert "plan 2 added" in capsys.readouterr().out

    assert main(["plan", "list"]) == 0
    listing = capsys.readouterr().out
    assert "Demo 100 KB\t100000 kobo\t30 d\t100000 B\tslow\ton_sale" in listing

    assert main(["plan", "retire", "--plan-id", "2"]) == 0
    main(["plan", "list"])
    assert "retired" in capsys.readouterr().out.splitlines()[-1]
    assert main(["plan", "retire", "--plan-id", "99"]) == 1


@pytest.mark.parametrize(
    "change",
    [
        ("--slow-up-mbps", None),  # a plan that slows needs both slow speeds
        ("--price-kobo", "-5"),
        ("--validity-days", "0"),
        ("--data-bytes", "0"),
        ("--up-mbps", "0"),
    ],
)
def test_a_plan_that_breaks_the_rules_is_refused_and_not_stored(
    database: str, change: tuple[str, str | None]
) -> None:
    argv = list(PLAN)
    flag, value = change
    index = argv.index(flag)
    if value is None:
        del argv[index : index + 2]
    else:
        argv[index + 1] = value

    assert main(argv) == 1
    assert _count(database, PlanRow) == 1  # only the seeded one


def test_a_plan_that_stops_cannot_carry_slow_speeds(database: str) -> None:
    argv = [a for a in PLAN]
    argv[argv.index("--on-exhaustion") + 1] = "stop"
    assert main(argv) == 1


def test_a_bundle_is_added_and_listed(database: str, capsys: pytest.CaptureFixture[str]) -> None:
    argv = [
        "bundle",
        "add",
        "--name",
        "Weekly",
        "--price-kobo",
        "30000",
        "--validity-days",
        "7",
        "--data-bytes",
        "5000",
    ]
    assert main(argv) == 0
    assert main(["bundle", "list"]) == 0
    assert "Weekly\t30000 kobo\t7 d\t5000 B\ton_sale" in capsys.readouterr().out
    argv[argv.index("--validity-days") + 1] = "0"
    assert main(argv) == 1


def test_a_bundle_is_retired_and_listed_as_retired(
    database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    add = ["bundle", "add", "--name", "Old", "--price-kobo", "1000"]
    main([*add, "--validity-days", "1", "--data-bytes", "100"])
    assert main(["bundle", "retire", "--bundle-id", "1"]) == 0
    capsys.readouterr()
    assert main(["bundle", "list"]) == 0
    assert "Old\t1000 kobo\t1 d\t100 B\tretired" in capsys.readouterr().out
    assert main(["bundle", "retire", "--bundle-id", "99"]) == 1  # no such bundle


def test_crediting_a_wallet_buying_a_plan_and_reading_the_balance(
    database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["wallet", "show", "--line-id", "1"]) == 0
    assert "no wallet yet" in capsys.readouterr().out

    credit = [
        "wallet",
        "credit",
        "--line-id",
        "1",
        "--amount-kobo",
        "250000",
        "--reference",
        "lab-1",
        "--operator",
        "ukashatu",
    ]
    assert main(credit) == 0
    assert main(credit) == 0  # the same reference again changes nothing
    out = capsys.readouterr().out
    assert "balance 250000 kobo" in out.splitlines()[0]
    assert "already used" in out.splitlines()[1]

    assert main(["buy", "--line-id", "1", "--plan-id", "1", "--reference", "first-plan"]) == 0
    assert "bought for 100000 kobo (VAT 6977); balance 150000" in capsys.readouterr().out
    assert _count(database, AllowanceBucket) == 1
    assert _count(database, LedgerEntry) == 3  # the credit, the purchase and its VAT
    assert _count(database, CustomerSms) == 2  # one top-up SMS (not two) and one purchase SMS


def test_what_cannot_be_credited_or_bought_is_refused(
    database: str, capsys: pytest.CaptureFixture[str]
) -> None:
    base = ["wallet", "credit", "--line-id", "1", "--reference", "x", "--operator", "o"]
    assert main([*base, "--amount-kobo", "0"]) == 1
    assert main([*base, "--amount-kobo", "-5"]) == 1
    assert main(["buy", "--line-id", "1", "--plan-id", "1", "--reference", "r"]) == 1  # no money
    assert "does not cover" in capsys.readouterr().err
    assert main(["buy", "--line-id", "99", "--plan-id", "1", "--reference", "r"]) == 1
    assert _count(database, LedgerEntry) == 0
    assert _count(database, AllowanceBucket) == 0


NAME_ROUTE = ["calls", "name-route", "--route", "ICN", "--from", "2026-12-05", "--operator", "o"]
OUR_LINE, IN_OUR_RANGE, MTN = "2348000000001", "2340000000077", "2348030000009"  # seed_line(n=1)


def _old_calls(url: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Calls from before the route was kept, and two that must never be touched."""
    monkeypatch.setenv("RATEL_NUMBER_PREFIXES", "234000")
    day = datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
    calls = [
        ("out-answered", OUR_LINE, MTN, day, "completed", None),
        ("out-failed", IN_OUR_RANGE, MTN, day, "unavailable", None),
        ("out-late", OUR_LINE, MTN, day + timedelta(days=15), "completed", None),
        ("too-early", OUR_LINE, MTN, datetime(2026, 12, 4, 22, 59, tzinfo=UTC), "completed", None),
        (
            "first-minute",
            OUR_LINE,
            MTN,
            datetime(2026, 12, 4, 23, 0, tzinfo=UTC),
            "completed",
            None,
        ),
        ("misdialled", OUR_LINE, "234803000000", day, "failed", None),  # never left the IMS
        ("short-code", OUR_LINE, "555", day, "completed", None),
        ("on-net", OUR_LINE, IN_OUR_RANGE, day, "completed", None),
        ("incoming", MTN, OUR_LINE, day, "completed", None),
        ("already-named", OUR_LINE, MTN, day, "unavailable", "MKEL=503"),
    ]
    engine = create_engine(url)
    with Session(engine) as session, session.begin():
        for name, frm, to, at, reason, attempts in calls:
            answered = at + timedelta(seconds=5) if reason == "completed" else None
            session.add(
                CallRecordModel(
                    call_id=name, from_msisdn=frm, to_msisdn=to, started_at=at,
                    answered_at=answered, ended_at=at + timedelta(seconds=30), end_reason=reason,
                    route_attempts=attempts, route=attempts.split("=")[0] if attempts else None,
                )
            )  # fmt: skip
    engine.dispose()


def _routes(url: str) -> dict[str, str | None]:
    engine = create_engine(url)
    with Session(engine) as session:
        rows = session.execute(select(CallRecordModel.call_id, CallRecordModel.route_attempts))
        found = {name: route for name, route in rows}
    engine.dispose()
    return found


def test_naming_old_routes_only_counts_until_told_to_apply(
    database: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _old_calls(database, monkeypatch)
    before = _routes(database)
    assert main(NAME_ROUTE) == 0
    said = capsys.readouterr().out
    assert "completed\t3\n" in said and "unavailable\t1\n" in said
    assert "4 calls would be named ICN. Nothing changed: add --apply." in said
    assert _routes(database) == before


def test_old_outgoing_calls_are_named_and_nothing_else_is(
    database: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _old_calls(database, monkeypatch)
    until = ["--until", "2026-12-20T00:00:00+01:00"]  # the day the route began to be kept, say
    assert main([*NAME_ROUTE, *until, "--apply"]) == 0
    assert "3 calls named ICN." in capsys.readouterr().out
    named = {name for name, route in _routes(database).items() if route == "ICN"}
    # From the first minute of the day in Lagos; a call after `--until` is left alone.
    assert named == {"out-answered", "out-failed", "first-minute"}
    assert _routes(database)["already-named"] == "MKEL=503"
    assert _routes(database)["out-late"] is None
    assert main([*NAME_ROUTE, *until, "--apply"]) == 0  # again: nothing left to name
    assert "0 calls named ICN." in capsys.readouterr().out
    engine = create_engine(database)
    with Session(engine) as session:  # the carrier with no code, and the route beside it
        row = session.scalars(
            select(CallRecordModel).where(CallRecordModel.call_id == "out-failed")
        ).one()
        assert (row.route, row.route_attempts) == ("ICN", "ICN")
    engine.dispose()


@pytest.mark.parametrize(
    "bad",
    [
        ["--route", "IC N"],
        ["--route", "ICN=200"],
        ["--operator", " "],
        ["--until", "2026-12-20T00:00:00"],  # no offset: whose midnight?
        ["--until", "2026-12-01T00:00:00+01:00"],  # before it starts
        ["--until", "2999-01-01T00:00:00+01:00"],  # calls that have not been made
    ],
)
def test_naming_routes_refuses_what_it_cannot_do_safely(
    database: str, monkeypatch: pytest.MonkeyPatch, bad: list[str]
) -> None:
    _old_calls(database, monkeypatch)
    before = _routes(database)
    assert main([*NAME_ROUTE, *bad, "--apply"]) == 1
    assert _routes(database) == before


def test_exit_2_when_the_database_cannot_be_reached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite+pysqlite:///{tmp_path / 'missing' / 'x.db'}")
    assert main(["plan", "list"]) == 2
    assert "missing" not in capsys.readouterr().err
