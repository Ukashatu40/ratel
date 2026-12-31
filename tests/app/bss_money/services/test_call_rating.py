"""The call job rates every call once, at the tariff of its start, and takes no money (ADR 0023)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.bss_money.models.catalogue import CallCharge, CallRating, VoiceTariffEvent
from app.bss_money.models.ledger import LedgerEntry
from app.bss_money.repositories.ports import CallRatingRepositories
from app.bss_money.repositories.sql import SqlCallRatingRepository, SqlCatalogueRepository
from app.bss_money.services.call_rating import CallRatingRun, rate_calls
from app.db import Base
from app.meter_api.models import CallRecordModel
from tests.app.bss_money.rating_data import seed_line
from tests.app.bss_money.sqlite_database import sqlite_engine

T0 = datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
LINE, IN_RANGE, MTN = "2348000000001", "2340000000077", "2348030000009"  # seed_line(n=1)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "rating.db"))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions() as session, session.begin():
        seed_line(session)
    yield sessions
    engine.dispose()


def scope_of(factory: sessionmaker[Session]):  # type: ignore[no-untyped-def]
    @contextmanager
    def scope() -> Iterator[CallRatingRepositories]:
        with factory() as session, session.begin():
            yield CallRatingRepositories(
                calls=SqlCallRatingRepository(session), catalogue=SqlCatalogueRepository(session)
            )

    return scope


def call(
    factory: sessionmaker[Session], name: str, frm: str, to: str, *, at: datetime = T0,
    talk: int | None = 61,
) -> None:  # fmt: skip
    answered = None if talk is None else at + timedelta(seconds=5)
    with factory() as session, session.begin():
        session.add(
            CallRecordModel(
                call_id=name, from_msisdn=frm, to_msisdn=to, started_at=at, answered_at=answered,
                ended_at=at + timedelta(seconds=5 + (talk or 0)),
                end_reason="completed" if talk is not None else "unavailable",
            )
        )  # fmt: skip


def tariff(
    factory: sessionmaker[Session], revision: int, onnet: int, offnet: int, at: datetime
) -> None:
    """An approved tariff in force from `at` (its draft is the revision before it)."""
    when = int(at.timestamp())
    with factory() as session, session.begin():
        session.add(
            VoiceTariffEvent(
                revision=revision, action="approve", onnet=onnet, offnet=offnet, effective_at=when,
                approval_ref="TEST-REF", actor="staff:1", reason="test", recorded_at=when,
            )
        )  # fmt: skip


def ratings(factory: sessionmaker[Session]) -> dict[str, tuple[int, int, int, int | None]]:
    with factory() as session:
        rows = session.execute(
            select(CallRecordModel.call_id, CallRating).join(
                CallRating, CallRating.call_record_id == CallRecordModel.id
            )
        )
        return {
            name: (r.seconds, r.rate_kobo_per_min, r.rated_kobo, r.tariff_revision)
            for name, r in rows
        }


def run(factory: sessionmaker[Session], batch_size: int = 500) -> CallRatingRun:
    return rate_calls(scope_of(factory), own_prefixes=("234000",), batch_size=batch_size)


def test_each_kind_of_call_is_rated_as_the_charging_job_would_charge_it(
    factory: sessionmaker[Session],
) -> None:
    tariff(factory, 2, 300, 800, T0 - timedelta(days=1))
    call(factory, "off-net", LINE, MTN)
    call(factory, "on-net", LINE, IN_RANGE)
    call(factory, "from-our-range", IN_RANGE, "08030000009")  # a number of ours without a line
    call(factory, "incoming", MTN, LINE)
    call(factory, "emergency", LINE, "112")
    call(factory, "no-answer", LINE, MTN, talk=None)
    assert run(factory) == CallRatingRun(handled=6, failed=0)
    assert ratings(factory) == {
        "off-net": (61, 800, 814, 2),  # 61 s at N8 a minute, rounded up to a whole kobo
        "on-net": (61, 300, 305, 2),
        "from-our-range": (61, 800, 814, 2),
        "incoming": (61, 0, 0, None),  # the caller pays, and the caller is not ours
        "emergency": (61, 0, 0, None),
        "no-answer": (0, 800, 0, 2),
    }
    # No money moved, and nothing was marked as charged.
    with factory() as session:
        assert session.scalar(select(LedgerEntry.entry_id)) is None
        assert session.scalar(select(CallCharge.call_record_id)) is None


def test_a_call_keeps_the_tariff_of_its_start_and_is_never_rated_again(
    factory: sessionmaker[Session],
) -> None:
    call(factory, "before-any", LINE, MTN, at=T0)
    tariff(factory, 2, 300, 800, T0 + timedelta(days=1))
    call(factory, "under-2", LINE, MTN, at=T0 + timedelta(days=2))
    tariff(factory, 4, 500, 1000, T0 + timedelta(days=3))
    call(factory, "under-4", LINE, MTN, at=T0 + timedelta(days=4))
    assert run(factory).handled == 3
    first = ratings(factory)
    # Before the first approved tariff there was no approved price: that first tariff's, by name.
    assert first["before-any"] == (61, 800, 814, 2)
    assert first["under-2"] == (61, 800, 814, 2)
    assert first["under-4"] == (61, 1000, 1017, 4)
    tariff(factory, 6, 9000, 9000, T0 - timedelta(days=30))  # a tariff backdated afterwards
    assert run(factory) == CallRatingRun(handled=0, failed=0)
    assert ratings(factory) == first


def test_with_no_tariff_ever_approved_it_is_the_settings_rates_and_no_revision(
    factory: sessionmaker[Session],
) -> None:
    call(factory, "no-tariff", LINE, MTN)
    assert run(factory).handled == 1
    seconds, rate, cost, revision = ratings(factory)["no-tariff"]
    assert (seconds, revision) == (61, None) and rate > 0 and cost == -(-61 * rate // 60)


def test_a_withdrawn_tariff_is_never_the_first(factory: sessionmaker[Session]) -> None:
    tariff(factory, 2, 111, 222, T0 + timedelta(days=1))
    when = int(T0.timestamp())
    with factory() as session, session.begin():
        session.add(
            VoiceTariffEvent(
                revision=3, action="withdraw", onnet=111, offnet=222, effective_at=None,
                approval_ref=None, actor="staff:1", reason="test", recorded_at=when,
            )
        )  # fmt: skip
    tariff(factory, 5, 300, 800, T0 + timedelta(days=2))
    call(factory, "early", LINE, MTN, at=T0)
    assert run(factory).handled == 1
    assert ratings(factory)["early"] == (61, 800, 814, 5)


def test_it_works_through_a_backlog_a_batch_at_a_time_oldest_first(
    factory: sessionmaker[Session],
) -> None:
    for n in range(5):
        call(factory, f"c{n}", LINE, MTN)
    assert run(factory, batch_size=2).handled == 2
    assert sorted(ratings(factory)) == ["c0", "c1"]
    assert run(factory, batch_size=2).handled == 2
    assert run(factory, batch_size=2).handled == 1
    assert run(factory, batch_size=2).handled == 0


def test_one_bad_record_is_counted_and_does_not_stop_the_rest(
    factory: sessionmaker[Session], monkeypatch: pytest.MonkeyPatch
) -> None:
    call(factory, "bad", LINE, MTN)
    call(factory, "good", LINE, MTN)
    real = SqlCallRatingRepository.save_rating

    def save(self: SqlCallRatingRepository, record_id: int, rated: object) -> None:
        if record_id == 1:
            raise RuntimeError("no")
        real(self, record_id, rated)  # type: ignore[arg-type]

    monkeypatch.setattr(SqlCallRatingRepository, "save_rating", save)
    done = run(factory)
    assert (done.handled, done.failed) == (1, 1)
    assert sorted(ratings(factory)) == ["good"]
    monkeypatch.setattr(SqlCallRatingRepository, "save_rating", real)
    assert run(factory).handled == 1  # the next run takes it up again
