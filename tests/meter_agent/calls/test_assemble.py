"""Joining rows into call records: every case the lab produced on 2026-10-30 and 2026-11-02."""

from __future__ import annotations

import pytest

from meter_agent.calls import (
    CallRow,
    OpenCall,
    assemble,
    normalise_caller,
    normalise_msisdn,
    reason_for,
)

T = 1_794_700_000
NOW = T + 10_000
A, B = "2348000000001", "08000000002"  # as dialled


def row(table: str, row_id: int, method: str, code: int, call: str, *, time: int, start: int = 0,
        frm: str = A, to: str = B, route: str = "") -> CallRow:  # fmt: skip
    return CallRow(table, row_id, method, code, call, "tag", frm, to, time, start, route)


def run(rows: list[CallRow], open_calls: dict[str, OpenCall] | None = None, **kw: int):
    return assemble(rows, open_calls or {}, now=kw.pop("now", NOW), open_max_seconds=21_600, **kw)


def test_an_answered_call_with_a_hang_up_is_one_completed_record_from_both_legs() -> None:
    rows = [
        row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T),
        row("acc", 2, "INVITE", 200, "c1", time=T + 6, start=T),  # the second leg
        row("acc", 3, "BYE", 200, "c1", time=T + 66, start=T + 66),
        row("acc", 4, "BYE", 200, "c1", time=T + 66, start=T + 66),
    ]
    done = run(rows)
    assert done.finished == [
        {
            "call_id": "c1",
            "from_msisdn": A,
            "to_msisdn": "2348000000002",  # 0 and ten digits, put in the stored form
            "started_at": T,
            "answered_at": T + 6,
            "ended_at": T + 66,
            "end_reason": "completed",
            "sip_code": 200,
        }
    ]
    assert done.open_calls == {} and done.acc_id == 4


def test_the_first_hang_up_decides_when_the_call_ended() -> None:
    rows = [
        row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T),
        row("acc", 2, "BYE", 200, "c1", time=T + 60),
        row("acc", 3, "BYE", 200, "c1", time=T + 61),  # the other phone's, a second later
    ]
    assert run(rows).finished[0]["ended_at"] == T + 60


@pytest.mark.parametrize("code", [408, 481, 500])
def test_a_hang_up_that_failed_still_ends_the_call_when_it_arrived(code: int) -> None:
    """The S-CSCF writes an unanswered BYE only after its timeout: the wait is not talk time."""
    rows = [
        row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T),
        row("acc", 2, "BYE", code, "c1", time=T + 76, start=T + 66),
    ]
    done = run(rows)
    assert [(r["ended_at"], r["end_reason"], r["sip_code"]) for r in done.finished] == [
        (T + 66, "completed", 200)
    ]
    assert done.open_calls == {}


def test_a_failed_hang_up_without_its_arrival_time_uses_the_row_and_never_ends_early() -> None:
    answer = row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T)
    no_start = run([answer, row("acc", 2, "BYE", 408, "c1", time=T + 76)])
    assert no_start.finished[0]["ended_at"] == T + 76
    early = run([answer, row("acc", 2, "BYE", 408, "c1", time=T + 16, start=T + 5)])
    assert early.finished[0]["ended_at"] == T + 6


def test_an_answered_call_stays_open_until_its_bye_arrives_in_a_later_pass() -> None:
    first = run([row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T)])
    assert first.finished == [] and set(first.open_calls) == {"c1"}
    second = run(
        [row("acc", 2, "BYE", 200, "c1", time=T + 66)], first.open_calls, acc_id=first.acc_id
    )
    assert [r["end_reason"] for r in second.finished] == ["completed"]
    assert second.finished[0]["started_at"] == T and second.finished[0]["answered_at"] == T + 6
    assert second.open_calls == {}


def test_an_answered_call_with_no_bye_is_dropped_after_the_limit_and_never_posted() -> None:
    start = run([row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T)], now=T + 100)
    later = run([], start.open_calls, now=T + 6 + 21_601)
    assert later.finished == [] and later.open_calls == {} and later.stale_dropped == 1
    kept = run([], start.open_calls, now=T + 6 + 21_599)
    assert set(kept.open_calls) == {"c1"} and kept.stale_dropped == 0


def test_a_bye_for_a_call_never_seen_answered_is_counted_and_ignored() -> None:
    done = run([row("acc", 5, "BYE", 200, "ghost", time=T)])
    assert done.finished == [] and done.orphan_byes == 1


@pytest.mark.parametrize(
    ("codes", "reason", "kept"),
    [
        ([487], "cancelled", 487),  # the caller gave up, also after a 3 minute ring
        ([603], "declined", 603),
        ([486], "not_answered", 486),  # busy, or a phone that refuses with the busy code
        ([408, 500], "unavailable", 408),  # airplane mode: both rows, same second
        ([500], "unavailable", 500),  # alone: not a phone that is off
        ([500, 480], "unavailable", 480),
        ([404], "unavailable", 404),
        ([480], "unavailable", 480),
        ([503], "failed", 503),
        ([0], "failed", None),  # a row with no real code never blocks the batch
        ([487, 408], "cancelled", 487),
    ],
)
def test_a_call_never_answered_takes_its_reason_from_the_codes_of_its_failed_rows(
    codes: list[int], reason: str, kept: int | None
) -> None:
    rows = [
        row("missed", i + 1, "INVITE", code, "c9", time=T + 3, start=T)
        for i, code in enumerate(codes)
    ]
    [record] = run(rows).finished
    assert record["end_reason"] == reason and record["answered_at"] is None
    assert record["sip_code"] == kept
    assert record["started_at"] == T and record["ended_at"] == T + 3
    assert reason_for(set(codes)) == reason


def test_a_failed_branch_of_a_call_that_was_answered_does_not_undo_the_answer() -> None:
    rows = [
        row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T),
        row("missed", 1, "INVITE", 487, "c1", time=T + 6, start=T),  # the other fork, cancelled
        row("acc", 2, "BYE", 200, "c1", time=T + 66),
    ]
    [record] = run(rows).finished
    assert record["end_reason"] == "completed"


def test_a_row_from_before_start_ts_was_recorded_uses_its_own_time() -> None:
    [record] = run([row("missed", 1, "INVITE", 603, "old", time=T + 11, start=0)]).finished
    assert record["started_at"] == T + 11


def test_the_ring_time_survives_in_started_at() -> None:
    [record] = run([row("missed", 1, "INVITE", 487, "long", time=T + 180, start=T)]).finished
    assert record["ended_at"] - record["started_at"] == 180


def test_the_numbers_come_from_the_first_invite_and_are_put_in_the_stored_form() -> None:
    rows = [
        row(
            "acc",
            1,
            "INVITE",
            200,
            "c1",
            time=T + 6,
            start=T,
            frm="2348000000001",
            to="08000000002",
        ),
        row("acc", 2, "BYE", 200, "c1", time=T + 60, frm="2348000000002", to="08000000001"),
    ]
    [record] = run(rows).finished
    assert (record["from_msisdn"], record["to_msisdn"]) == ("2348000000001", "2348000000002")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("08000000002", "2348000000002"),
        ("2348000000002", "2348000000002"),
        ("+2348000000002", "2348000000002"),
        ("+234 800 000 0002", "2348000000002"),
        ("2348000000002;phone-context=ims.example", "2348000000002"),
        ("", "unknown"),
        ("   ", "unknown"),
        ("112", "112"),  # matches no rule: kept as it came, the call is not dropped
        ("*123#", "*123#"),
        ("x" * 50, "x" * 32),
    ],
)
def test_numbers_are_normalised_or_kept_as_they_came(raw: str, expected: str) -> None:
    assert normalise_msisdn(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("8030000009", "2348030000009"),
        ("7080000009", "2347080000009"),
        ("9120000009", "2349120000009"),
        ("08030000009", "2348030000009"),
        ("2348030000009", "2348030000009"),
        ("2012490000", "2012490000"),  # ten digits, but not a mobile number
        ("803000009", "803000009"),  # one short
        ("80300000091", "80300000091"),
        ("+14155550100", "+14155550100"),
        ("anonymous", "anonymous"),
    ],
)
def test_a_caller_sent_as_ten_digits_gets_its_country_code(raw: str, expected: str) -> None:
    assert normalise_caller(raw) == expected


def test_every_kind_of_call_keeps_the_full_caller_and_the_number_as_dialled() -> None:
    short, full = "8030000009", "2348030000009"
    rows = [
        row("acc", 1, "INVITE", 200, "done", time=T + 6, start=T, frm=short),
        row("acc", 2, "BYE", 200, "done", time=T + 66),
        row("acc", 3, "INVITE", 200, "open", time=T + 6, start=T, frm=short),
        row("missed", 1, "INVITE", 486, "busy", time=T + 9, start=T, frm=short, to=short),
    ]
    done = run(rows)
    assert {r["call_id"]: r["from_msisdn"] for r in done.finished} == {"done": full, "busy": full}
    assert done.open_calls["open"].from_msisdn == full
    assert next(r["to_msisdn"] for r in done.finished if r["call_id"] == "busy") == short


def test_the_watermarks_only_move_forward() -> None:
    rows = [
        row("acc", 9, "INVITE", 200, "c1", time=T),
        row("missed", 4, "INVITE", 486, "c2", time=T),
    ]
    done = run(rows, acc_id=20, missed_id=2)
    assert (done.acc_id, done.missed_id) == (20, 4)
    assert (run([]).acc_id, run([]).missed_id) == (0, 0)


def test_rows_arriving_out_of_order_give_the_same_records() -> None:
    rows = [
        row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T),
        row("acc", 2, "BYE", 200, "c1", time=T + 66),
        row("missed", 1, "INVITE", 603, "c2", time=T + 11, start=T),
    ]
    assert run(rows).finished == run(list(reversed(rows))).finished


def test_a_row_never_shows_a_number_or_a_call_id_in_its_repr() -> None:
    text = repr(row("acc", 1, "INVITE", 200, "secret-call-id", time=T, frm="2348000000999"))
    assert "secret-call-id" not in text and "2348000000999" not in text


def test_an_answered_call_keeps_its_route_until_the_hang_up_in_a_later_pass() -> None:
    first = run([row("acc", 1, "INVITE", 200, "c1", time=T + 6, start=T, route="ICN=200")])
    assert first.finished == [] and first.open_calls["c1"].route == "ICN=200"
    # The BYE rows say nothing about the carrier.
    done = run([row("acc", 2, "BYE", 200, "c1", time=T + 66)], first.open_calls)
    assert [r["route_attempts"] for r in done.finished] == ["ICN=200"]


def test_a_failed_call_takes_the_route_from_its_newest_row_that_has_one() -> None:
    rows = [
        row("missed", 1, "INVITE", 500, "c1", time=T + 1, start=T, route="ICN=503"),
        row("missed", 2, "INVITE", 500, "c1", time=T + 1, start=T),  # the other leg: silent
    ]
    assert [r["route_attempts"] for r in run(rows).finished] == ["ICN=503"]


def test_a_call_that_came_in_has_the_carrier_and_no_code() -> None:
    rows = [row("missed", 1, "INVITE", 480, "c1", time=T + 1, start=T, route="MKEL")]
    assert [r["route_attempts"] for r in run(rows).finished] == ["MKEL"]


@pytest.mark.parametrize("junk", ["", "ICN=", "x y", "ICN;DROP TABLE", "A" * 13, "A=200," * 7])
def test_no_route_or_a_route_that_is_not_one_is_left_out_and_the_call_is_kept(junk: str) -> None:
    rows = [row("missed", 1, "INVITE", 486, "c1", time=T + 1, start=T, route=junk)]
    done = run(rows)
    # The key is absent, not null: a business app from before the route still takes the call.
    assert len(done.finished) == 1 and "route_attempts" not in done.finished[0]
