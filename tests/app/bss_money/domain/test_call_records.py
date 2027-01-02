"""The Call records page's own rules: its days, a route's attempts, a call's rating and the
cells of its export."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from app.bss_money.domain.call_health import CallType
from app.bss_money.domain.call_records import (
    EXPORT_COLUMNS,
    MAX_DAYS,
    Attempt,
    BadRange,
    CallLine,
    Rated,
    attempts,
    carrier_code,
    date_range,
    export_row,
    rate_call,
    safe_cell,
)
from app.bss_money.domain.networks import Network

NOW = datetime(2026, 12, 31, 23, 30, tzinfo=UTC)  # already 1 January in Lagos


def test_with_no_days_given_it_is_today_in_lagos_and_the_six_days_before() -> None:
    days = date_range(None, None, NOW)
    assert (days.first, days.last) == (date(2026, 12, 26), date(2027, 1, 1))
    # Lagos midnight is 23:00 UTC the day before; the last day is included whole.
    assert days.start == datetime(2026, 12, 25, 23, tzinfo=UTC)
    assert days.end == datetime(2027, 1, 1, 23, tzinfo=UTC)


def test_one_day_given_is_the_start_or_the_end_of_seven() -> None:
    assert date_range(date(2026, 12, 5), None, NOW).last == date(2026, 12, 11)
    assert date_range(None, date(2026, 12, 11), NOW).first == date(2026, 12, 5)


def test_a_range_is_at_most_the_limit_and_the_right_way_round() -> None:
    first = date(2026, 10, 1)
    assert date_range(first, first + timedelta(days=MAX_DAYS - 1), NOW).first == first
    assert date_range(first, first, NOW).end - date_range(first, first, NOW).start == timedelta(1)
    for bad in (
        (first, first + timedelta(days=MAX_DAYS)),
        (first, first - timedelta(days=1)),
        (date(1, 1, 1), None),  # no UTC form: it would overflow, not answer
        (None, date(9999, 12, 31)),
        (date(2019, 12, 31), date(2020, 1, 1)),
    ):
        with pytest.raises(BadRange):
            date_range(*bad, NOW)
    with pytest.raises(ValueError, match="naive"):
        date_range(None, None, NOW.replace(tzinfo=None))


def test_attempts_are_read_in_the_order_tried_and_the_last_code_is_the_carriers() -> None:
    assert attempts("ICN=503,MKEL=200") == [Attempt("ICN", 503), Attempt("MKEL", 200)]
    assert attempts("ICN") == [Attempt("ICN", None)]  # ringing, or named after the fact
    assert attempts(None) == [] and attempts("") == []
    assert attempts("ICN=503,;drop table,MKEL") == [Attempt("ICN", 503), Attempt("MKEL", None)]
    assert carrier_code("ICN=503,MKEL=486") == 486
    assert carrier_code("ICN") is None and carrier_code(None) is None


ANSWERED = datetime(2026, 12, 31, 11, 45, 10, tzinfo=UTC)


def rated(**changes: object) -> Rated:
    call: dict[str, object] = {
        "answered_at": ANSWERED,
        "ended_at": ANSWERED + timedelta(seconds=61),
        "caller_ours": True,
        "callee_ours": False,
        "free": False,
        "onnet_kobo_per_min": 300,
        "offnet_kobo_per_min": 800,
        "tariff_revision": 5,
    }
    return rate_call(**{**call, **changes})  # type: ignore[arg-type]


def test_the_caller_pays_per_second_at_the_rate_for_where_the_call_went() -> None:
    assert rated() == Rated(61, 800, 814, 5)  # 61 s at N8 a minute, rounded up to a whole kobo
    assert rated(callee_ours=True) == Rated(61, 300, 305, 5)
    assert rated(tariff_revision=None) == Rated(61, 800, 814, None)  # the settings' own rates


def test_nobody_pays_for_a_call_from_another_network_a_free_number_or_no_answer() -> None:
    assert rated(caller_ours=False, callee_ours=True) == Rated(61, 0, 0, None)
    assert rated(free=True) == Rated(61, 0, 0, None)
    assert rated(answered_at=None) == Rated(0, 800, 0, 5)  # priced, and it costs nothing


def test_a_cell_a_spreadsheet_would_run_gets_an_apostrophe() -> None:
    for risky in ("=1+1", "+2348000000001", "-1", "@SUM(A1)", "\tx", "\rx"):
        assert safe_cell(risky) == "'" + risky
    assert safe_cell("2348000000001") == "2348000000001"
    assert safe_cell(None) == "" and safe_cell(0) == "0"


def test_an_export_row_has_lagos_times_and_empty_cells_for_what_is_not_known() -> None:
    call = CallLine(
        call_id="=cmd|x",
        from_msisdn="2340000000001",
        to_msisdn="2348000000009",
        type=CallType.OUTGOING,
        started_at=ANSWERED - timedelta(seconds=10),
        answered_at=None,
        ended_at=ANSWERED,
        end_reason="unavailable",
        sip_code=500,
        route="ICN",
        route_attempts="ICN=503",
        seconds=0,
        rate_kobo_per_min=None,
        rated_kobo=None,
        tariff_revision=None,
        charged_kobo=None,
        network=Network.T2,
    )
    row = dict(zip(EXPORT_COLUMNS, export_row(call), strict=True))
    assert row["started_at"] == "2026-12-31T12:45:00+01:00"
    assert (row["answered_at"], row["ended_at"]) == ("", "2026-12-31T12:45:10+01:00")
    assert (row["direction"], row["route"], row["attempts"]) == ("outgoing", "ICN", "ICN=503")
    assert (row["result"], row["sip_code"], row["seconds"]) == ("unavailable", "500", "0")
    assert (row["rated_kobo"], row["charged_kobo"], row["tariff_revision"]) == ("", "", "")
    assert (row["call_id"], row["network"]) == ("'=cmd|x", "t2")
