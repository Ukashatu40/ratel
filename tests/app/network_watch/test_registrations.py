"""When phones losing their registration for calls counts as a drop (domain/registrations.py)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.network_watch.domain.registrations import (
    Drop,
    RegistrationWatch,
    from_json,
    next_watch,
    to_json,
)

T = datetime(2026, 12, 11, 15, 0, tzinfo=UTC)
MIN = timedelta(minutes=1)


def run(counts: list[int | None], step: timedelta = MIN) -> RegistrationWatch | None:
    watch = None
    for i, count in enumerate(counts):
        watch = next_watch(watch, count, T + i * step).watch
    return watch


def test_the_first_report_sets_the_peak() -> None:
    assert run([5]) == RegistrationWatch(5, T)


def test_all_phones_gone_after_a_restart_is_a_drop() -> None:
    change = next_watch(RegistrationWatch(8, T), 0, T + MIN)
    assert change.started == Drop(8, 0, T + MIN)
    assert change.watch is not None and change.watch.drop == change.started


def test_one_or_two_phones_switched_off_are_not_a_drop() -> None:
    assert run([4, 2]).drop is None  # half, but only 2 lost
    assert run([10, 6]).drop is None  # 4 lost, but not half


def test_a_slow_decline_over_hours_is_not_a_drop() -> None:
    counts = [10, 9, 8, 7, 6, 5, 4]
    assert run(counts, step=timedelta(minutes=70)).drop is None  # each hour starts a new peak


def test_a_drop_ends_when_four_fifths_are_back() -> None:
    watch = run([10, 2, 5, 7])
    assert watch is not None and watch.drop is not None and watch.drop.lowest == 2
    change = next_watch(watch, 8, T + 10 * MIN)
    assert change.ended is not None
    assert change.watch is not None and change.watch.drop is None


def test_a_drop_nobody_fixes_stops_showing_after_six_hours() -> None:
    watch = run([10, 0])
    change = next_watch(watch, 0, T + timedelta(hours=7))
    assert change.ended is not None and change.watch.drop is None  # type: ignore[union-attr]


def test_an_unknown_count_changes_nothing() -> None:
    watch = run([10, 0])
    assert next_watch(watch, None, T + 5 * MIN).watch == watch


def test_it_survives_storage_and_ignores_anything_else() -> None:
    watch = run([10, 1])
    assert from_json(to_json(watch)) == watch
    assert from_json(None) is None
    assert from_json({"peak": "x"}) is None
    assert from_json("nonsense") is None
