"""The rules for what a network VM may report, and how eNBs go up and down (ADR 0014)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.network_watch.domain.reports import (
    EnbState,
    Host,
    Report,
    clean_report,
    is_stale,
    next_enb_states,
    parse_sites,
)

NOW = datetime(2026, 11, 28, 19, 0, tzinfo=UTC)


def _report(host: Host = Host.CORE_CP, **kw: object) -> Report:
    base: dict[str, object] = {
        "host": host,
        "taken_at": NOW,
        "counters": {},
        "services": (),
        "enbs": None,
    }
    base.update(kw)
    return Report(**base)  # type: ignore[arg-type]


def test_a_counter_below_zero_is_kept_as_unknown() -> None:
    kept, left_out = clean_report(
        _report(counters={"phones_attached": 4, "data_sessions": -104}), NOW
    )
    assert kept.counters == {"phones_attached": 4, "data_sessions": None}
    assert left_out == []


def test_a_counter_the_vm_does_not_report_is_left_out_and_said() -> None:
    kept, left_out = clean_report(
        _report(Host.VOICE, counters={"phones_attached": 1, "calls_active": 2}), NOW
    )
    assert kept.counters == {"calls_active": 2}
    assert left_out == ["counter 'phones_attached' is not one voice reports"]


def test_enbs_come_from_core_cp_only_and_must_be_addresses() -> None:
    kept, left_out = clean_report(_report(Host.VOICE, enbs=frozenset({"10.0.0.1"})), NOW)
    assert (kept.enbs, left_out) == (None, ["only core-cp reports eNBs"])
    kept, left_out = clean_report(_report(enbs=frozenset({"bayero", "10.0.0.1"})), NOW)
    assert kept.enbs == {"10.0.0.1"}
    assert left_out == ["1 eNB address(es) are not IP addresses"]


def test_a_report_from_the_future_is_kept_as_taken_now() -> None:
    kept, left_out = clean_report(_report(taken_at=NOW + timedelta(minutes=6)), NOW)
    assert kept.taken_at == NOW
    assert left_out == ["taken_at is in the future: check the VM's clock"]


def test_an_enb_comes_up_stays_up_and_goes_down_with_the_time_it_changed() -> None:
    earlier = NOW - timedelta(hours=1)
    known = {
        "10.0.0.1": EnbState("10.0.0.1", True, earlier, earlier),
        "10.0.0.2": EnbState("10.0.0.2", True, earlier, earlier),
        "10.0.0.3": EnbState("10.0.0.3", False, earlier, earlier),
    }
    changed = {
        s.address: s
        for s in next_enb_states(known, frozenset({"10.0.0.1", "10.0.0.3", "10.0.0.4"}), NOW)
    }
    assert changed["10.0.0.1"] == EnbState("10.0.0.1", True, earlier, NOW)  # still up, same since
    assert changed["10.0.0.2"] == EnbState("10.0.0.2", False, NOW, earlier)  # dropped now
    assert changed["10.0.0.3"] == EnbState("10.0.0.3", True, NOW, NOW)  # back up now
    assert changed["10.0.0.4"] == EnbState("10.0.0.4", True, NOW, NOW)  # new


def test_sites_are_read_from_the_setting_and_a_typo_is_refused() -> None:
    assert parse_sites(" Main=10.0.0.1, 10.0.0.2 ; Bayero=10.0.0.3;") == {
        "10.0.0.1": "Main",
        "10.0.0.2": "Main",
        "10.0.0.3": "Bayero",
    }
    assert parse_sites("") == {}
    for bad in ("Main", "=10.0.0.1", "Main=10.0.0"):
        with pytest.raises(ValueError):
            parse_sites(bad)


def test_a_vm_is_silent_after_ninety_seconds_or_when_it_never_reported() -> None:
    assert not is_stale(NOW - timedelta(seconds=90), NOW)
    assert is_stale(NOW - timedelta(seconds=91), NOW)
    assert is_stale(None, NOW)
