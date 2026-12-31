"""The rating job, end to end on SQLite: real storage, real state machine, a fake RatelLink.

The guarantees that need a real PostgreSQL (the transaction, two runs at once, the migration) are
in test_rating_job_postgres_integration.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Any

import pytest
from sqlalchemy import Engine, Select, func, select
from sqlalchemy.orm import Session

from app.bss_lines.models.lines import CustomerSms, Line, LineAudit, Plan
from app.bss_lines.repositories.sql import SqlLinesRepository
from app.bss_money.models.allowance import AllowanceBucket
from app.bss_money.models.ledger import Wallet
from app.bss_money.models.rating import UsageRating
from app.bss_money.repositories.ports import RatingRepository, WarningRepositories
from app.bss_money.repositories.sql import SqlCustomerSmsRepository, SqlRatingRepository
from app.bss_money.services.line_control import LifecycleLineControl
from app.bss_money.services.rating_job import (
    RatingRun,
    queue_data_warnings,
    restore_after_purchase,
    run_rating,
)
from tests.app.bss_lines.fakes import FakeRatelLinkClient, RecordedData
from tests.app.bss_money.rating_data import (
    DAY,
    T0,
    SeededLine,
    add_bucket,
    add_usage,
    seed_line,
)
from tests.app.bss_money.sqlite_database import sqlite_engine


@pytest.fixture
def engine() -> Iterator[Engine]:
    engine = sqlite_engine()
    yield engine
    engine.dispose()


class Job:
    """The rating job wired to one SQLite database and one fake RatelLink."""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self.client = FakeRatelLinkClient()
        self.wrap: Callable[[RatingRepository], RatingRepository] = lambda repository: repository

    @contextmanager
    def scope(self) -> Iterator[RatingRepository]:
        with Session(self.engine) as session, session.begin():
            yield self.wrap(SqlRatingRepository(session))

    @contextmanager
    def _lines_scope(self) -> Iterator[SqlLinesRepository]:
        with Session(self.engine) as session:
            yield SqlLinesRepository(session)

    def run(self, *, batch_size: int = 5000) -> RatingRun:
        control = LifecycleLineControl(self._lines_scope, self.client)
        return run_rating(self.scope, control, now=T0, batch_size=batch_size)

    def seed(self, build: Callable[[Session], SeededLine]) -> SeededLine:
        with Session(self.engine) as session, session.begin():
            return build(session)

    def query(self, statement: Select[Any]) -> Sequence[Any]:
        with Session(self.engine) as session:
            return session.execute(statement).scalars().all()


@pytest.fixture
def job(engine: Engine) -> Job:
    return Job(engine)


def _used(job: Job) -> list[int]:
    return list(
        job.query(select(AllowanceBucket.data_bytes_used).order_by(AllowanceBucket.bucket_id))
    )


def _ratings(job: Job) -> int:
    return len(job.query(select(UsageRating.usage_record_id)))


def _state(job: Job, line: SeededLine) -> str:
    return job.query(select(Line.state).where(Line.line_id == line.line_id))[0]


def test_usage_is_deducted_and_marked_rated(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000)
        add_usage(s, line, 100, 200, minutes_ago=20)
        add_usage(s, line, 50, 50, minutes_ago=10)
        return line

    job.seed(build)
    run = job.run()

    assert (run.lines_rated, run.records_rated, run.bytes_deducted) == (1, 2, 400)
    assert _used(job) == [400]
    assert _ratings(job) == 2


def test_running_again_changes_nothing(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000)
        add_usage(s, line, 100, 200)
        return line

    job.seed(build)
    job.run()
    second = job.run()

    assert (second.lines_rated, second.records_rated) == (0, 0)
    assert _used(job) == [300]
    assert _ratings(job) == 1


def test_usage_comes_off_the_bucket_that_expires_first(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000, expires=T0 + 20 * DAY)  # the plan
        add_bucket(s, line, 1_000, expires=T0 + 5 * DAY)  # a bundle that expires sooner
        add_usage(s, line, 600, 0)
        return line

    job.seed(build)
    job.run()

    assert _used(job) == [0, 600]


def test_a_record_that_no_allowance_covers_is_kept_as_uncovered(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 100)
        add_usage(s, line, 150, 0)
        return line

    job.seed(build)
    run = job.run()

    assert (run.bytes_deducted, run.bytes_uncovered) == (100, 50)
    assert job.query(select(UsageRating.uncovered_bytes)) == [50]


def test_usage_of_a_sim_with_no_line_stays_unrated_and_is_not_a_failure(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_usage(s, line, 10, 10)
        s.query(Line).delete()  # the SIM has no line any more
        return line

    job.seed(build)
    run = job.run()

    assert run == RatingRun()
    assert _ratings(job) == 0


def test_a_line_with_no_allowance_is_rated_but_never_cut(job: Job) -> None:
    line = job.seed(lambda s: _with_usage_only(s))
    run = job.run()

    assert run.bytes_uncovered == 30
    assert run.lines_out_of_data == 0
    assert job.client.calls == []
    assert _state(job, line) == "active"


def _with_usage_only(s: Session) -> SeededLine:
    line = seed_line(s)
    add_usage(s, line, 10, 20)
    return line


def test_a_line_whose_allowance_runs_out_is_slowed_once_and_voice_is_untouched(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, on_exhaustion="slow")
        add_bucket(s, line, 500)
        add_usage(s, line, 300, 300)
        return line

    line = job.seed(build)
    first = job.run()
    second = job.run()
    third = job.run()

    assert (first.lines_out_of_data, second.lines_out_of_data, third.lines_out_of_data) == (1, 0, 0)
    assert (first.failures, second.failures, third.failures) == (0, 0, 0)  # not retried and refused
    assert _state(job, line) == "out_of_data"
    [call] = job.client.calls  # one call in all: /data, never /activate or /deactivate
    assert isinstance(call, RecordedData)
    assert (call.mode, call.speed_ul_mbps, call.speed_dl_mbps) == ("slow", 0.5, 1.0)
    audit = job.query(select(LineAudit))
    assert [(a.from_state, a.to_state, a.actor, a.reason) for a in audit] == [
        ("active", "out_of_data", "system:rating-job", "allowance_used_up")
    ]


def test_a_line_on_a_plan_that_stops_runs_out_without_touching_the_subscriber(job: Job) -> None:
    """ADR 0016: the data gate blocks it on core-up; the data APN stays, so attach still works."""

    def build(s: Session) -> SeededLine:
        line = seed_line(s, on_exhaustion="stop")
        add_bucket(s, line, 100)
        add_usage(s, line, 100, 0)
        return line

    line = job.seed(build)
    run = job.run()

    assert run.lines_out_of_data == 1
    assert _state(job, line) == "out_of_data"
    assert job.client.calls == []


def test_exactly_zero_left_is_out_of_data_and_one_byte_left_is_not(job: Job) -> None:
    def build(s: Session) -> tuple[SeededLine, SeededLine]:
        empty = seed_line(s, 1)
        add_bucket(s, empty, 1_000)
        add_usage(s, empty, 500, 500)
        one_left = seed_line(s, 2)
        add_bucket(s, one_left, 1_000)
        add_usage(s, one_left, 500, 499)
        return empty, one_left

    with Session(job.engine) as session, session.begin():
        empty, one_left = build(session)
    run = job.run()

    assert run.lines_out_of_data == 1
    assert _state(job, empty) == "out_of_data"
    assert _state(job, one_left) == "active"


def test_a_change_that_failed_is_tried_again_on_the_next_run_even_without_new_usage(
    job: Job,
) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 100)
        add_usage(s, line, 100, 0)
        return line

    line = job.seed(build)
    job.client.fail_on_data = RuntimeError("RatelLink is down")
    first = job.run()
    assert first.failures == 1
    assert _state(job, line) == "active"  # nothing half-done
    assert _used(job) == [100]  # the usage was still rated

    job.client.fail_on_data = None
    second = job.run()

    assert (second.failures, second.lines_out_of_data) == (0, 1)
    assert _state(job, line) == "out_of_data"
    assert len(job.client.calls) == 1


def test_a_line_whose_validity_ended_expires_without_touching_the_subscriber(job: Job) -> None:
    """Decided 2026-11-30: the internet goes off and the line stays on the network to receive.
    The internet is stopped by the data gate on core-up, not in the HSS (ADR 0016)."""

    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000, starts=T0 - 31 * DAY, expires=T0 - DAY)
        return line

    line = job.seed(build)
    run = job.run()

    assert run.lines_expired == 1
    assert _state(job, line) == "expired"
    assert job.client.calls == []
    assert job.run().lines_expired == 0


def test_an_out_of_data_line_whose_validity_ended_expires(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="out_of_data")
        add_bucket(s, line, 1_000, starts=T0 - 31 * DAY, expires=T0 - DAY, used=1_000)
        return line

    line = job.seed(build)
    job.run()

    assert _state(job, line) == "expired"


def test_a_renewed_line_is_left_alone(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000, starts=T0 - 31 * DAY, expires=T0 - DAY)  # the old plan
        add_bucket(s, line, 1_000, starts=T0 - DAY, expires=T0 + 29 * DAY)  # the renewal
        return line

    line = job.seed(build)
    run = job.run()

    assert (run.lines_expired, run.lines_out_of_data) == (0, 0)
    assert _state(job, line) == "active"


def test_one_line_failing_does_not_stop_the_others(job: Job) -> None:
    def build(s: Session) -> tuple[SeededLine, SeededLine]:
        first, second = seed_line(s, 1), seed_line(s, 2)
        for line in (first, second):
            add_bucket(s, line, 1_000)
            add_usage(s, line, 100, 0)
        return first, second

    with Session(job.engine) as session, session.begin():
        first, _ = build(session)

    class Breaks(SqlRatingRepository):
        def save_rating(self, line_id, result):  # type: ignore[no-untyped-def]
            if line_id == first.line_id:
                raise RuntimeError("disk full")
            super().save_rating(line_id, result)

    job.wrap = lambda repository: Breaks(repository._session)  # type: ignore[attr-defined]
    run = job.run()

    assert (run.failures, run.lines_rated) == (1, 1)
    assert _used(job) == [0, 100]  # the first line kept all its usage unrated
    assert _ratings(job) == 1


def test_a_backlog_bigger_than_a_batch_is_taken_over_several_runs(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 10_000)
        for minutes_ago in (50, 40, 30):
            add_usage(s, line, 10, 0, minutes_ago=minutes_ago)
        return line

    job.seed(build)
    first = job.run(batch_size=2)
    second = job.run(batch_size=2)
    third = job.run(batch_size=2)

    assert (first.records_rated, second.records_rated, third.records_rated) == (2, 1, 0)
    assert _used(job) == [30]


def test_a_second_count_matches_the_first_whatever_the_order_of_runs(job: Job) -> None:
    """Rating in two runs gives the same bucket totals as rating in one."""

    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000)
        for minutes_ago in (50, 40, 30, 20):
            add_usage(s, line, 7, 3, minutes_ago=minutes_ago)
        return line

    job.seed(build)
    job.run(batch_size=3)
    job.run(batch_size=3)

    assert _used(job) == [40]
    assert job.query(select(func.sum(UsageRating.deducted_bytes))) == [40]


def test_an_out_of_data_line_that_has_allowance_again_gets_full_speed_back_once(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="out_of_data", on_exhaustion="slow")
        add_bucket(s, line, 500, used=500)  # the old one, spent
        add_bucket(s, line, 2_000)  # a bundle bought after
        return line

    line = job.seed(build)
    first = job.run()
    second = job.run()

    assert (first.lines_restored, second.lines_restored) == (1, 0)
    assert (first.failures, second.failures) == (0, 0)
    assert _state(job, line) == "active"
    [call] = job.client.calls  # one call in all: /data at full speed, voice untouched
    assert isinstance(call, RecordedData)
    assert (call.mode, call.speed_ul_mbps, call.speed_dl_mbps) == ("full", 5.0, 10.0)
    audit = job.query(select(LineAudit))
    assert [(a.from_state, a.to_state, a.reason) for a in audit] == [
        ("out_of_data", "active", "allowance_restored")
    ]


def test_an_expired_line_with_a_new_bucket_is_activated_again(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="expired")
        add_bucket(s, line, 1_000, starts=T0 - 31 * DAY, expires=T0 - DAY)
        add_bucket(s, line, 1_000)
        return line

    line = job.seed(build)
    run = job.run()

    assert run.lines_restored == 1
    assert _state(job, line) == "active"
    assert [c.endpoint for c in job.client.calls] == ["/activate"]


def test_a_restore_that_failed_is_tried_again_on_the_next_run(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="out_of_data")
        add_bucket(s, line, 1_000)
        return line

    line = job.seed(build)
    job.client.fail_on_data = RuntimeError("RatelLink is down")
    first = job.run()
    assert (first.failures, first.lines_restored) == (1, 0)
    assert _state(job, line) == "out_of_data"  # nothing half-done

    job.client.fail_on_data = None
    second = job.run()

    assert (second.failures, second.lines_restored) == (0, 1)
    assert _state(job, line) == "active"


def test_an_out_of_data_line_with_nothing_left_is_not_touched(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="out_of_data")
        add_bucket(s, line, 500, used=500)
        return line

    line = job.seed(build)
    run = job.run()

    assert (run.lines_restored, run.failures) == (0, 0)
    assert _state(job, line) == "out_of_data"
    assert job.client.calls == []


# ---------------------------------------------------------------------------
# Data back right after a purchase (restore_after_purchase), not at the next run.
# ---------------------------------------------------------------------------


def _restore_now(job: Job, line: SeededLine) -> bool:
    control = LifecycleLineControl(job._lines_scope, job.client)
    return restore_after_purchase(job.scope, control, line.line_id, T0)


def test_an_expired_line_with_a_new_bucket_is_restored_at_once(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="expired", on_exhaustion="stop")
        add_bucket(s, line, 1_000, starts=T0, expires=T0 + 30 * DAY)  # the plan just bought
        return line

    line = job.seed(build)

    assert _restore_now(job, line) is True
    assert _state(job, line) == "active"
    assert [c.endpoint for c in job.client.calls] == ["/activate"]
    assert job.run().lines_restored == 0  # the next run has nothing left to do


def test_an_out_of_data_line_with_a_bundle_is_restored_at_once(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="out_of_data", on_exhaustion="stop")
        add_bucket(s, line, 1_000)
        return line

    line = job.seed(build)

    assert _restore_now(job, line) is True
    assert _state(job, line) == "active"
    [call] = job.client.calls
    assert isinstance(call, RecordedData)
    assert call.mode == "full"


def test_an_active_line_is_left_alone(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000)
        return line

    line = job.seed(build)

    assert _restore_now(job, line) is False
    assert job.client.calls == []


def test_a_purchase_that_does_not_bring_data_back_changes_nothing(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="expired")
        add_bucket(s, line, 1_000, starts=T0 - 31 * DAY, expires=T0 - DAY)  # nothing valid now
        return line

    line = job.seed(build)

    assert _restore_now(job, line) is False
    assert _state(job, line) == "expired"


def test_a_failure_never_reaches_the_purchase_and_the_next_run_restores(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, state="out_of_data", on_exhaustion="stop")
        add_bucket(s, line, 1_000)
        return line

    line = job.seed(build)
    job.client.fail_on_data = RuntimeError("RatelLink is down")

    assert _restore_now(job, line) is False  # no exception
    assert _state(job, line) == "out_of_data"

    job.client.fail_on_data = None
    assert job.run().lines_restored == 1
    assert _state(job, line) == "active"


def test_a_missing_line_is_not_an_error(job: Job) -> None:
    control = LifecycleLineControl(job._lines_scope, job.client)
    assert restore_after_purchase(job.scope, control, 999, T0) is False


# ---------------------------------------------------------------------------
# Warning SMS (queue_data_warnings), queued by the job after it judged the lines.
# ---------------------------------------------------------------------------


def _run_with_warnings(job: Job, *, auto: bool = False) -> RatingRun:
    @contextmanager
    def warning_scope() -> Iterator[WarningRepositories]:
        with Session(job.engine) as session, session.begin():
            yield WarningRepositories(
                rating=SqlRatingRepository(session), sms=SqlCustomerSmsRepository(session)
            )

    control = LifecycleLineControl(job._lines_scope, job.client)
    return run_rating(
        job.scope,
        control,
        now=T0,
        warn=lambda line_id: queue_data_warnings(warning_scope, line_id, T0, auto_renew=auto),
    )


def _sms(job: Job) -> list[tuple[str, str]]:
    return [
        (s.kind, s.dedupe_key) for s in job.query(select(CustomerSms).order_by(CustomerSms.sms_id))
    ]


def test_running_out_queues_one_data_finished_sms_and_a_rerun_adds_none(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s, on_exhaustion="stop")
        add_bucket(s, line, 100)
        add_usage(s, line, 100, 0)
        return line

    line = job.seed(build)
    _run_with_warnings(job)
    _run_with_warnings(job)

    assert _state(job, line) == "out_of_data"
    [(kind, key)] = _sms(job)
    assert kind == "data_finished"
    assert key.startswith(f"data_finished:{line.line_id}:")


def test_a_plan_that_just_ended_queues_one_plan_ended_sms(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000, starts=T0 - 30 * DAY, expires=T0 - DAY / 2)
        return line

    job.seed(build)
    run = _run_with_warnings(job)

    assert run.lines_expired == 1
    assert [kind for kind, _ in _sms(job)] == ["plan_ended"]


def test_a_line_with_plenty_left_gets_no_sms(job: Job) -> None:
    def build(s: Session) -> SeededLine:
        line = seed_line(s)
        add_bucket(s, line, 1_000)
        add_usage(s, line, 10, 10)
        return line

    job.seed(build)
    _run_with_warnings(job)
    assert _sms(job) == []


def _pending(job: Job, *, auto: bool = True, limit: int = 50) -> list[str]:
    with Session(job.engine) as s:
        return [m.kind for m in SqlCustomerSmsRepository(s).pending(limit, now=T0, auto_renew=auto)]


def test_renewal_notifications_are_idempotent_and_stop_invalidates_queued_texts(job: Job) -> None:
    with Session(job.engine) as s, s.begin():
        line = seed_line(s, auto_renew=True)
        add_bucket(s, line, 1000, used=800, expires=T0 + DAY)
    for _ in range(3):
        assert _run_with_warnings(job, auto=True).failures == 0
    assert _pending(job) == ["renew_low", "renew_ending"]
    assert len(_sms(job)) == 2
    assert not _pending(job, auto=False)
    with Session(job.engine) as s, s.begin():
        row = s.get_one(Line, line.line_id)
        row.renewal_price_kobo = None
        row.renewal_version += 1
        SqlCustomerSmsRepository(s).add(
            line_id=line.line_id, kind="call", dedupe_key="call:2", text="Call receipt"
        )
    assert _pending(job, limit=1) == ["call"]
    _run_with_warnings(job, auto=True)
    assert _pending(job) == ["call", "data_low", "plan_ending"]


@pytest.mark.parametrize("change", ["retire", "price", "global", "off"])
def test_only_an_eligible_opt_in_replaces_ordinary_reminders(job: Job, change: str) -> None:
    with Session(job.engine) as s, s.begin():
        line = seed_line(s, auto_renew=change != "off")
        add_bucket(s, line, 1000, used=900, expires=T0 + DAY)
        plan = s.get_one(Plan, line.plan_id)
        if change == "retire":
            plan.state = "retired"
        elif change == "price":
            plan.price_kobo += 1
    enabled = change != "global"
    assert _run_with_warnings(job, auto=enabled).failures == 0
    assert _pending(job, auto=enabled) == ["data_low", "plan_ending"]


def test_top_up_or_new_data_suppresses_an_offline_insufficient_airtime_warning(job: Job) -> None:
    with Session(job.engine) as s, s.begin():
        line = seed_line(s, auto_renew=True)
        add_bucket(s, line, 1000, used=1000)
    for _ in range(2):
        assert _run_with_warnings(job, auto=True).failures == 0
    assert _pending(job) == ["renew_short"] and len(_sms(job)) == 1
    with Session(job.engine) as s, s.begin():
        s.add(Wallet(line_id=line.line_id, balance_kobo=100_000))
    assert not _pending(job)
    with Session(job.engine) as s, s.begin():
        s.get_one(Wallet, line.line_id).balance_kobo = 0
        add_bucket(s, line, 1000)
    assert not _pending(job)
