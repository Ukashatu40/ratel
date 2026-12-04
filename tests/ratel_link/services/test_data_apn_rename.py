"""Renaming the data APN from `internet` to `ratelplus.net` (ADR 0017).

Each subscriber's data session keeps its place, address, speeds and rules; only the name changes.
Calling (`ims`) is never touched, the command is safe to run again, and a dry run changes nothing.
"""

from __future__ import annotations

import copy
from typing import Any

from ratel_link.domain.line_state import LineState
from ratel_link.services.data_apn_rename import RenameReport, rename_data_apn
from tests.ratel_link.fakes import (
    FakeClock,
    InMemoryLineStateRepository,
    InMemorySubscriberRepository,
)
from tests.ratel_link.services.test_data_mode import Env as DataEnv
from tests.synthetic import SYNTHETIC_IMSI, SYNTHETIC_IMSI_2

AMBR = {"downlink": {"value": 10, "unit": 2}, "uplink": {"value": 5, "unit": 2}}
IMS = {"name": "ims", "type": 1, "qos": {"index": 5}, "pcc_rule": [{"qos": {"index": 1}}]}


def _data(name: str, ue_ip: str | None = "10.45.0.2") -> dict[str, Any]:
    session: dict[str, Any] = {"name": name, "type": 1, "qos": {"index": 9}, "ambr": AMBR}
    if ue_ip is not None:
        session["ue"] = {"ipv4": ue_ip}
    return session


def _doc(*sessions: dict[str, Any]) -> dict[str, Any]:
    return {"slice": [{"sst": 1, "session": [copy.deepcopy(s) for s in sessions]}]}


def _names(subs: InMemorySubscriberRepository, imsi: str = SYNTHETIC_IMSI) -> list[str]:
    return [s["name"] for s in subs.documents[imsi]["slice"][0]["session"]]


def _repos() -> tuple[InMemorySubscriberRepository, InMemoryLineStateRepository]:
    subs = InMemorySubscriberRepository()
    subs.documents[SYNTHETIC_IMSI] = {"imsi": SYNTHETIC_IMSI, **_doc(_data("internet"), IMS)}
    lines = InMemoryLineStateRepository()
    lines.put(
        LineState(
            SYNTHETIC_IMSI, "active", FakeClock()(), ue_ip="10.45.0.2", apns=("internet", "ims")
        )
    )
    return subs, lines


def test_a_dry_run_counts_and_changes_nothing() -> None:
    subs, lines = _repos()
    before = copy.deepcopy(subs.documents)
    assert rename_data_apn(subs, lines, apply=False) == RenameReport(1, 0, 1, 0)
    assert subs.documents == before
    assert lines.states[SYNTHETIC_IMSI].apns == ("internet", "ims")


def test_apply_renames_in_place_and_keeps_address_speeds_and_calling() -> None:
    subs, lines = _repos()
    before = copy.deepcopy(subs.documents[SYNTHETIC_IMSI]["slice"][0]["session"])
    assert rename_data_apn(subs, lines, apply=True) == RenameReport(1, 1, 1, 1)
    after = subs.documents[SYNTHETIC_IMSI]["slice"][0]["session"]
    assert [s["name"] for s in after] == ["ratelplus.net", "ims"]  # still first
    assert {**after[0], "name": "internet"} == before[0]  # nothing but the name changed
    assert after[1] == before[1]  # calling untouched
    assert lines.states[SYNTHETIC_IMSI].apns == ("ratelplus.net", "ims")


def test_running_it_again_finds_nothing_and_changes_nothing() -> None:
    subs, lines = _repos()
    rename_data_apn(subs, lines, apply=True)
    once = copy.deepcopy(subs.documents)
    assert rename_data_apn(subs, lines, apply=True) == RenameReport(0, 0, 0, 0)
    assert subs.documents == once


def test_a_hand_added_copy_goes_and_the_first_session_is_renamed_where_it_stands() -> None:
    # The 2026-12-04 test SIM: internet first, ims, then a hand-added ratelplus.net copy at the end.
    subs, lines = _repos()
    subs.documents[SYNTHETIC_IMSI_2] = {
        "imsi": SYNTHETIC_IMSI_2,
        **_doc(_data("internet", None), IMS, _data("ratelplus.net", None)),
    }
    assert rename_data_apn(subs, lines, apply=True).subscribers_renamed == 2
    assert _names(subs, SYNTHETIC_IMSI_2) == ["ratelplus.net", "ims"]


def test_subscribers_already_on_the_new_name_or_without_data_are_left_alone() -> None:
    subs, lines = _repos()
    subs.documents[SYNTHETIC_IMSI_2] = {
        "imsi": SYNTHETIC_IMSI_2,
        **_doc(_data("ratelplus.net"), IMS),
    }
    subs.documents["621000000000099"] = {"imsi": "621000000000099", **_doc(IMS)}
    untouched = copy.deepcopy({k: v for k, v in subs.documents.items() if k != SYNTHETIC_IMSI})
    assert rename_data_apn(subs, lines, apply=True).subscribers_found == 1
    assert {k: v for k, v in subs.documents.items() if k != SYNTHETIC_IMSI} == untouched


# --- data changes on a document still carrying the old name ------------------------------------


def _old_named(env: DataEnv) -> None:
    env.sessions[0]["name"] = "internet"


def test_a_speed_change_on_an_old_document_renames_it_and_adds_no_second_session() -> None:
    env = DataEnv()
    _old_named(env)
    env.set("slow", 0.128, 0.256)
    assert [s["name"] for s in env.sessions] == ["ratelplus.net", "ims"]
    assert env.sessions[0]["ambr"]["downlink"] == {"value": 256, "unit": 1}
    assert env.state.apns[0] == "ratelplus.net"


def test_data_off_on_an_old_document_removes_the_old_session_too() -> None:
    env = DataEnv()
    _old_named(env)
    env.set("off")
    assert [s["name"] for s in env.sessions] == ["ims"]
    assert env.state.apns == ("ims",)


def test_a_speed_change_with_a_hand_added_copy_keeps_one_data_session_first() -> None:
    env = DataEnv()
    _old_named(env)
    env.sessions.append(_data("ratelplus.net", None))
    env.set("full", 5, 10)
    assert [s["name"] for s in env.sessions] == ["ratelplus.net", "ims"]
    assert env.sessions[0]["ue"] == {"ipv4": env.state.ue_ip}
