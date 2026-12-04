"""What each line state expects of RatelLink, and the differences reported when it is not so."""

from __future__ import annotations

import pytest

from app.bss_lines.domain.network_check import (
    Difference,
    NetworkView,
    PlanSpeeds,
    differences,
)
from app.bss_lines.domain.state_machine import LineState

NUMBER = "2348000010010"
SLOWS = PlanSpeeds(10, 20, 0.5, 1, "slow")
STOPS = PlanSpeeds(10, 20, None, None, "stop")
UNKNOWN = NetworkView(None, None, (), None, None, None)
PROVISIONED = NetworkView("provisioned", None, (), None, None, None)


def _view(
    apns: tuple[str, ...] = ("ratelplus.net", "ims"),
    ul: float | None = 10,
    dl: float | None = 20,
    msisdn: str | None = NUMBER,
) -> NetworkView:
    return NetworkView("active", msisdn, apns, "10.45.0.2", ul, dl)


def test_an_active_line_at_its_plan_speeds_matches() -> None:
    assert differences(LineState.ACTIVE, NUMBER, STOPS, _view()) == []


def test_an_active_line_at_other_speeds_or_without_internet_does_not() -> None:
    assert differences(LineState.ACTIVE, NUMBER, STOPS, _view(ul=5)) == [Difference.SPEEDS]
    got = differences(LineState.ACTIVE, NUMBER, STOPS, _view(apns=("ims",)))
    assert got == [Difference.INTERNET_OFF]


def test_out_of_data_on_a_plan_that_slows_expects_the_slow_speeds() -> None:
    assert differences(LineState.OUT_OF_DATA, NUMBER, SLOWS, _view(ul=0.5, dl=1)) == []
    assert differences(LineState.OUT_OF_DATA, NUMBER, SLOWS, _view()) == [Difference.SPEEDS]


@pytest.mark.parametrize("state", [LineState.OUT_OF_DATA, LineState.EXPIRED])
def test_no_internet_is_expected_out_of_data_on_a_plan_that_stops_and_when_expired(
    state: LineState,
) -> None:
    # RatelLink keeps the last speeds it wrote when the internet is off: they are not compared.
    assert differences(state, NUMBER, STOPS, _view(apns=("ims",), ul=1, dl=1)) == []
    assert differences(state, NUMBER, STOPS, _view()) == [Difference.INTERNET_ON]


def test_an_expired_line_off_the_network_is_reported() -> None:
    """Lines that expired before 2026-11-30 were deactivated: they stay off until renewed."""
    assert differences(LineState.EXPIRED, NUMBER, STOPS, PROVISIONED) == [Difference.NOT_IN_SERVICE]
    assert differences(LineState.ACTIVE, NUMBER, STOPS, UNKNOWN) == [Difference.NOT_IN_SERVICE]


@pytest.mark.parametrize(
    "state", [LineState.AWAITING_ACTIVATION, LineState.SUSPENDED, LineState.TERMINATED]
)
def test_lines_that_should_have_no_service_match_only_without_it(state: LineState) -> None:
    assert differences(state, NUMBER, STOPS, PROVISIONED) == []
    assert differences(state, NUMBER, STOPS, UNKNOWN) == []
    assert differences(state, NUMBER, STOPS, _view()) == [Difference.IN_SERVICE]


def test_another_number_and_no_ims_apn_are_both_reported() -> None:
    got = differences(LineState.ACTIVE, NUMBER, STOPS, _view(apns=("internet",), msisdn="234"))
    assert got == [Difference.NUMBER, Difference.NO_CALLS]


def test_ratellink_not_giving_a_number_is_not_a_difference() -> None:
    assert differences(LineState.ACTIVE, NUMBER, STOPS, _view(msisdn=None)) == []


def test_the_data_apn_counts_under_its_new_name_and_its_old_one() -> None:
    # ADR 0017: the data APN is `ratelplus.net`; RatelLink may report `internet` during the rename.
    for data_apn in ("ratelplus.net", "internet"):
        view = _view(apns=(data_apn, "ims"))
        assert differences(LineState.ACTIVE, NUMBER, STOPS, view) == []
        assert differences(LineState.EXPIRED, NUMBER, STOPS, view) == [Difference.INTERNET_ON]
    assert differences(LineState.ACTIVE, NUMBER, STOPS, _view(apns=("ims",))) == [
        Difference.INTERNET_OFF
    ]
