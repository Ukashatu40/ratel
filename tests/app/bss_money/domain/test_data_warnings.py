"""Warning SMS before and when data or a plan runs out: which are due, their keys and texts."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.bss_lines.domain.customer_sms import SmsKind
from app.bss_lines.domain.state_machine import LineState
from app.bss_money.domain.allowance import Bucket
from app.bss_money.domain.data_warnings import Renewal, amount, renewal_warnings, warnings_for, when
from app.bss_money.domain.plans import OnExhaustion

NOW = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)
HOUR = timedelta(hours=1)
DAY = timedelta(days=1)
GB = 1_000_000_000


def bucket(
    bucket_id: int = 1,
    total: int = 5 * GB,
    used: int = 0,
    starts: datetime = NOW - 10 * DAY,
    ends: datetime = NOW + 20 * DAY,
) -> Bucket:
    return Bucket(bucket_id, "plan", 1, total, used, starts, ends)


def kinds(state: LineState, buckets: list[Bucket], stop: bool = True) -> list[SmsKind]:
    exhaustion = OnExhaustion.STOP if stop else OnExhaustion.SLOW
    return [w.kind for w in warnings_for(7, state, exhaustion, buckets, NOW)]


def test_plenty_left_and_far_from_the_end_is_quiet() -> None:
    assert kinds(LineState.ACTIVE, [bucket(used=1 * GB)]) == []


def test_a_fifth_left_warns_once_per_bucket() -> None:
    [w] = warnings_for(7, LineState.ACTIVE, OnExhaustion.STOP, [bucket(used=4 * GB)], NOW)
    assert w.kind is SmsKind.DATA_LOW
    assert w.dedupe_key == "data_low:7:1"
    assert "1.0GB of data left" in w.text


def test_a_new_bucket_can_warn_again() -> None:
    old = bucket(1, used=5 * GB)
    new = bucket(2, total=1 * GB, used=900_000_000)
    [w] = warnings_for(7, LineState.ACTIVE, OnExhaustion.STOP, [old, new], NOW)
    assert w.dedupe_key == "data_low:7:2"
    assert "100MB" in w.text


def test_out_of_data_on_a_stopping_plan_says_calls_still_work() -> None:
    [w] = warnings_for(7, LineState.OUT_OF_DATA, OnExhaustion.STOP, [bucket(used=5 * GB)], NOW)
    assert w.kind is SmsKind.DATA_FINISHED
    assert "Calls and texts still work" in w.text


def test_out_of_data_on_a_slowing_plan_says_browsing_is_slow() -> None:
    [w] = warnings_for(7, LineState.OUT_OF_DATA, OnExhaustion.SLOW, [bucket(used=5 * GB)], NOW)
    assert "slow" in w.text


def test_a_plan_ending_within_a_day_warns_with_the_time_in_nigeria() -> None:
    ends = NOW + 5 * HOUR  # 17:00 UTC is 18:00 WAT
    [w] = warnings_for(
        7, LineState.ACTIVE, OnExhaustion.STOP, [bucket(used=1 * GB, ends=ends)], NOW
    )
    assert w.kind is SmsKind.PLAN_ENDING
    assert "11 Dec at 18:00" in w.text
    assert w.dedupe_key == f"plan_ending:7:{int(ends.timestamp())}"


def test_a_plan_ending_with_a_renewal_already_waiting_is_quiet() -> None:
    now_ends = bucket(1, used=1 * GB, ends=NOW + 5 * HOUR)
    renewal = bucket(2, starts=NOW + 5 * HOUR, ends=NOW + 35 * DAY)
    assert kinds(LineState.ACTIVE, [now_ends, renewal]) == []


def test_low_and_ending_can_both_be_due() -> None:
    b = bucket(used=4_500_000_000, ends=NOW + 2 * HOUR)
    assert kinds(LineState.ACTIVE, [b]) == [SmsKind.DATA_LOW, SmsKind.PLAN_ENDING]


def test_an_expired_line_is_told_once_within_a_day_of_the_end() -> None:
    ended = NOW - 2 * HOUR
    [w] = warnings_for(7, LineState.EXPIRED, OnExhaustion.STOP, [bucket(ends=ended)], NOW)
    assert w.kind is SmsKind.PLAN_ENDED
    assert w.dedupe_key == f"plan_ended:7:{int(ended.timestamp())}"


def test_a_line_that_expired_long_ago_is_not_texted() -> None:
    assert kinds(LineState.EXPIRED, [bucket(ends=NOW - 3 * DAY)]) == []


@pytest.mark.parametrize("state", [LineState.SUSPENDED, LineState.TERMINATED])
def test_a_line_not_in_service_is_never_warned(state: LineState) -> None:
    assert kinds(state, [bucket(used=5 * GB)]) == []


def test_no_bucket_means_nothing() -> None:
    assert kinds(LineState.ACTIVE, []) == []


def test_every_text_fits_one_plain_sms() -> None:
    cases = [
        (LineState.ACTIVE, OnExhaustion.STOP, [bucket(used=4_999_999_999, ends=NOW + HOUR)]),
        (LineState.OUT_OF_DATA, OnExhaustion.SLOW, [bucket(used=5 * GB)]),
        (LineState.OUT_OF_DATA, OnExhaustion.STOP, [bucket(used=5 * GB)]),
        (LineState.EXPIRED, OnExhaustion.STOP, [bucket(ends=NOW - HOUR)]),
    ]
    for state, exhaustion, buckets in cases:
        for w in warnings_for(123456789, state, exhaustion, buckets, NOW):
            assert len(w.text) <= 160 and w.text.isascii()
            assert len(w.dedupe_key) <= 64


def test_amounts_and_times_read_naturally() -> None:
    assert amount(1_500_000_000) == "1.5GB"
    assert amount(300_000_000) == "300MB"
    assert amount(10) == "under 1MB"
    assert when(datetime(2026, 12, 31, 23, 30, tzinfo=UTC)) == "1 Jan at 00:30"


def test_now_must_be_utc() -> None:
    with pytest.raises(ValueError):
        warnings_for(7, LineState.ACTIVE, OnExhaustion.STOP, [bucket()], datetime(2026, 12, 11))  # noqa: DTZ001


PLUS = Renewal("Ratel Plus", 350_000, 4, 350_000)


def test_auto_thresholds_and_local_expiry_are_exact() -> None:
    assert not renewal_warnings(
        7,
        LineState.ACTIVE,
        [bucket(used=4 * GB - 1, ends=NOW + DAY + timedelta(seconds=1))],
        NOW,
        PLUS,
    )
    low, ending = renewal_warnings(
        7, LineState.ACTIVE, [bucket(used=4 * GB, ends=NOW + DAY)], NOW, PLUS
    )
    assert low.kind == SmsKind.RENEW_LOW and "20%" in low.text
    assert ending.kind == SmsKind.RENEW_ENDING and "12 Dec at 13:00 WAT" in ending.text
    for w in (low, ending):
        assert "Ratel Plus" in w.text and "N3,500" in w.text and "STOP to 555" in w.text
        assert "Low airtime" not in w.text
    assert low.dedupe_key != ending.dedupe_key


def test_only_usable_data_counts_and_a_future_allowance_prevents_a_false_alert() -> None:
    almost_empty = bucket(used=4 * GB, ends=NOW + HOUR)
    next_month = bucket(2, starts=NOW + HOUR, ends=NOW + DAY)
    for state in (LineState.ACTIVE, LineState.OUT_OF_DATA, LineState.EXPIRED):
        assert not renewal_warnings(7, state, [almost_empty, next_month], NOW, PLUS)
    assert not renewal_warnings(7, LineState.ACTIVE, [almost_empty, bucket(2)], NOW, PLUS)
    assert not renewal_warnings(7, LineState.SUSPENDED, [almost_empty], NOW, PLUS)
    assert not renewal_warnings(
        7, LineState.ACTIVE, [bucket(used=5 * GB, ends=NOW + HOUR), bucket(2)], NOW, PLUS
    )


@pytest.mark.parametrize("state", [LineState.OUT_OF_DATA, LineState.EXPIRED])
def test_insufficient_airtime_warns_once_per_cycle_only_when_needed(state: LineState) -> None:
    depleted = bucket(used=5 * GB)
    poor = Renewal("Ratel Week", 70_000, 3, 69_999)
    [short] = renewal_warnings(7, state, [depleted], NOW, poor)
    assert short.kind == SmsKind.RENEW_SHORT
    assert "N700" in short.text and "No charge" in short.text and "retry after top-up" in short.text
    assert "STOP to 555" in short.text
    assert renewal_warnings(7, state, [depleted], NOW + DAY, poor) == [short]
    assert not renewal_warnings(7, state, [depleted], NOW, PLUS)
    assert not renewal_warnings(7, state, [depleted, bucket(2)], NOW, poor)
    assert not renewal_warnings(7, state, [], NOW, poor)


@pytest.mark.parametrize("name", ["X" * 80, "Naira ₦", "Plan ^[]", "Ratel Week"])
def test_renewal_text_fits_one_sms_even_at_the_highest_price(name: str) -> None:
    renewal = Renewal(name, 2**63 - 1, 2147483647, 0)
    line = 2147483647
    data = bucket(2**63 - 1, used=4 * GB, ends=NOW + DAY)
    low, ending = renewal_warnings(line, LineState.ACTIVE, [data], NOW, renewal)
    [short] = renewal_warnings(line, LineState.EXPIRED, [data], NOW + DAY, renewal)
    for w in (low, ending, short):
        assert len(w.text) <= 160 and w.text.isascii() and len(w.dedupe_key) <= 64
        assert "STOP to 555" in w.text and "N92,233,720,368,547,758.07" in w.text
