"""The collector's parsing (ADR 0014), on output shaped like the VMs' own (documentation addresses).

Shapes taken on 2026-11-28: `ss -Hn --sctp` on core-cp prints each S1 association, then an indented
"`- ESTAB" line per path; Open5GS 2.8 metrics; the P-CSCF's `kamcmd stats.get_statistics all`.
"""

from __future__ import annotations

from collections.abc import Sequence

import pytest

from netwatch.collect import (
    container_states,
    gather,
    kamailio_stats,
    prometheus,
    s1_peers,
    unit_states,
)

SS_SCTP = """\
ESTAB 0 0 192.0.2.42:36412 10.0.7.38:36412
`- ESTAB 0 0 192.0.2.42%ens18:36412 10.0.7.38:36412
ESTAB 0 0 192.0.2.42:36412 192.0.2.37:36412
`- ESTAB 0 0 192.0.2.42%ens18:36412 192.0.2.37:36412
ESTAB 0 0 127.0.0.1:38398 127.0.0.1:2905
ESTAB 0 0 127.0.0.1:60402 127.0.0.1:29118
ESTAB 0 0 [::ffff:192.0.2.42]:36412 [::ffff:198.51.100.218]:36412
LISTEN 0 128 192.0.2.42:36412 *:*
"""
MME = """\
# HELP enb_ue Number of UEs
enb_ue 0
mme_session 7
enb 6
process_open_fds 23
"""
SMF = """\
ues_active 4
gtp2_sessions_active 7
pfcp_sessions_active -104
bearers_active 7
gtp_node_s5c_rx_createsession{addr="127.0.0.3"} 111
"""
KAMCMD = """\
dialog_ng:active = 2
dialog_ng:processed = 40
ims_usrloc_pcscf:registered_contacts = 3
usrloc:registered_users = 0
"""
DOCKER = "pcscf\trunning\nsmsc\trunning\nicscf\texited\n"


def test_s1_counts_each_enb_once_and_no_core_internal_sctp() -> None:
    assert s1_peers(SS_SCTP) == ["10.0.7.38", "192.0.2.37", "198.51.100.218"]


def test_prometheus_reads_unlabelled_numbers_below_zero_included() -> None:
    assert prometheus(SMF) == {
        "ues_active": 4,
        "gtp2_sessions_active": 7,
        "pfcp_sessions_active": -104,
        "bearers_active": 7,
    }


def test_kamailio_statistics_are_read_by_name() -> None:
    assert kamailio_stats(KAMCMD)["dialog_ng:active"] == 2


def test_unit_and_container_states() -> None:
    assert unit_states(["a", "b", "c"], "active\nfailed\n") == [
        {"name": "a", "state": "active"},
        {"name": "b", "state": "failed"},
        {"name": "c", "state": "unknown"},
    ]
    assert container_states(DOCKER)[0] == {"name": "container:icscf", "state": "exited"}


def _runner(outputs: dict[str, str]):  # type: ignore[no-untyped-def]
    def run(cmd: Sequence[str]) -> str:
        key = cmd[0] if cmd[0] != "docker" else f"docker {cmd[1]}"
        if key == "ss" and "--sctp" not in cmd:
            key = "ss-rx"
        if key not in outputs:
            raise RuntimeError("not available")
        return outputs[key]

    return run


def test_the_rx_link_counts_whichever_end_opened_it() -> None:
    seen: list[Sequence[str]] = []

    def run(cmd: Sequence[str]) -> str:
        seen.append(cmd)
        if "established" in cmd:
            # 2026-11-28: core-cp's PCRF had connected out to the P-CSCF's port 3871.
            return "ESTAB 0 0 192.0.2.42:56336 172.22.0.21:3871\n"
        return ""

    report = gather("core-cp", {"NETWATCH_SERVICES": " "}, run, lambda u: "", 1)
    assert report["counters"]["pcrf_rx_peers"] == 1  # type: ignore[index]
    rx = next(c for c in seen if "established" in c)
    assert rx[-1] == "( sport = :3871 or dport = :3871 )"


def test_core_cp_reports_enbs_core_counters_and_services() -> None:
    fetch = {"http://127.0.0.2:9090/metrics": MME, "http://127.0.0.4:9090/metrics": SMF}.__getitem__
    run = _runner({"ss": SS_SCTP, "ss-rx": "ESTAB 0 0 127.0.0.1:3871 127.0.0.1:50000\n",
                   "systemctl": "active\n" * 10})  # fmt: skip
    report = gather("core-cp", {}, run, fetch, 1_795_000_000)
    assert report["enbs"] == ["10.0.7.38", "192.0.2.37", "198.51.100.218"]
    assert report["counters"] == {
        "phones_connected": 0,
        "mme_sessions": 7,
        "phones_attached": 4,
        "data_sessions": 7,
        "bearers": 7,
        "pcrf_rx_peers": 1,
    }
    assert {"name": "open5gs-mmed", "state": "active"} in report["services"]  # type: ignore[operator]


def test_a_source_that_cannot_be_read_gives_null_not_a_stop() -> None:
    def fetch(url: str) -> str:
        raise OSError("refused")

    report = gather("core-cp", {"NETWATCH_SERVICES": "open5gs-mmed"}, _runner({}), fetch, 1)
    assert report["enbs"] is None
    assert set(report["counters"].values()) == {None}  # type: ignore[union-attr]
    assert report["services"] == [{"name": "open5gs-mmed", "state": "unknown"}]


def test_the_voice_vm_reports_ims_counters_and_containers() -> None:
    run = _runner({"docker ps": DOCKER, "docker exec": KAMCMD, "systemctl": "active\n"})
    report = gather("voice", {"NETWATCH_SERVICES": "docker"}, run, lambda u: "", 1)
    assert report["counters"] == {"volte_registered": 3, "calls_active": 2}
    assert "enbs" not in report
    names = [s["name"] for s in report["services"]]  # type: ignore[union-attr]
    assert names == ["docker", "container:icscf", "container:pcscf", "container:smsc"]


def test_core_up_reports_its_services_only() -> None:
    report = gather("core-up", {}, _runner({"systemctl": "active\n" * 4}), lambda u: "", 1)
    assert report["counters"] == {} and "enbs" not in report
    assert len(report["services"]) == 4  # type: ignore[arg-type]


def test_an_unknown_role_is_refused() -> None:
    with pytest.raises(ValueError, match="NETWATCH_ROLE"):
        gather("bss-app", {}, _runner({}), lambda u: "", 1)
