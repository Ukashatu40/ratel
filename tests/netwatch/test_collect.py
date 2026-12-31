"""The collector's parsing (ADR 0014), on output shaped like the VMs' own (documentation addresses).

Shapes taken on 2026-11-28: `ss -Hn --sctp` on core-cp prints each S1 association, then an indented
"`- ESTAB" line per path; Open5GS 2.8 metrics; the P-CSCF's `kamcmd stats.get_statistics all`.
"""

from __future__ import annotations

import sys
from collections.abc import Sequence

import pytest

from netwatch.collect import (
    container_states,
    gather,
    kamailio_stats,
    parse_routes,
    prometheus,
    route_state,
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


HEADER = "Iface Destination Gateway Flags RefCnt Use Metric Mask MTU Window IRTT\n"
IMS = "10.46.0.0/16"
GATEWAY = "192.0.2.43"
# Linux prints addresses as 32-bit words in host byte order.
DEST, VIA, MASK, OTHER = (
    ("00002E0A", "2B0200C0", "0000FFFF", "010200C0")
    if sys.byteorder == "little"
    else ("0A2E0000", "C000022B", "FFFF0000", "C0000201")
)


def _row(via: str = VIA, metric: int = 0, flags: str = "0003") -> str:
    return f"eth0\t{DEST}\t{via}\t{flags}\t0\t0\t{metric}\t{MASK}\t0\t0\t0  \n"


def test_only_the_exact_usable_route_through_the_configured_gateway_is_active() -> None:
    assert route_state(HEADER + _row(), IMS, GATEWAY) == "active"
    assert route_state(HEADER + _row().rstrip(), IMS, GATEWAY) == "active"
    assert route_state(HEADER, IMS, GATEWAY) == "inactive"
    assert route_state(HEADER + _row(OTHER), IMS, GATEWAY) == "inactive"
    assert route_state(HEADER + _row(), IMS, "192.0.2.4") == "inactive"
    assert route_state(HEADER + _row(), "10.46.0.0/24", GATEWAY) == "inactive"
    assert route_state(HEADER + _row(), "10.47.0.0/16", GATEWAY) == "inactive"
    default = _row().replace(DEST, "00000000").replace(MASK, "00000000")
    assert route_state(HEADER + default, IMS, GATEWAY) == "inactive"
    for flags in ("0001", "0002", "0203"):
        assert route_state(HEADER + _row(flags=flags), IMS, GATEWAY) == "inactive"


def test_prefer_lowest_metric_and_report_a_tie_with_different_gateways_as_unknown() -> None:
    assert route_state(HEADER + _row(OTHER, 10) + _row(), IMS, GATEWAY) == "active"
    assert route_state(HEADER + _row(OTHER) + _row(metric=5), IMS, GATEWAY) == "inactive"
    assert route_state(HEADER + _row(OTHER) + _row(), IMS, GATEWAY) == "unknown"


@pytest.mark.parametrize(
    "table",
    [
        None,
        "",
        "bad header",
        HEADER + "eth0",
        HEADER + _row("ZZZZZZZZ"),
        HEADER + _row(metric=-1),
        HEADER + _row(flags="no"),
    ],
)
def test_an_unreadable_or_malformed_table_is_unknown(table: str | None) -> None:
    assert route_state(table, IMS, GATEWAY) == "unknown"


def test_the_routes_setting_is_read_strictly() -> None:
    assert parse_routes("") == []
    assert parse_routes(" ims-pool=10.46.0.0/16,192.0.2.43 ; ims=172.22.0.0/24, 192.0.2.44;") == [
        ("ims-pool", "10.46.0.0/16", "192.0.2.43"),
        ("ims", "172.22.0.0/24", "192.0.2.44"),
    ]
    for wrong in (
        "ims-pool",
        "ims-pool=10.46.0.0/16",
        "ims-pool=10.46.0.1/16,192.0.2.43",  # not a network address
        "ims-pool=10.46.0.0/16,core-up",
        "bad name=10.46.0.0/16,192.0.2.43",
        "=10.46.0.0/16,192.0.2.43",
    ):
        with pytest.raises(ValueError, match="NETWATCH_ROUTES"):
            parse_routes(wrong)


def test_a_vm_reports_the_routes_it_must_have_next_to_its_services() -> None:
    asked: list[Sequence[str]] = []

    def run(cmd: Sequence[str]) -> str:
        asked.append(cmd)
        if cmd[0] == "systemctl":
            return "active\n"
        return ""

    conf = {
        "NETWATCH_SERVICES": "docker",
        "NETWATCH_ROUTES": "ims-pool=10.46.0.0/16,192.0.2.43;ims=172.22.0.0/24,192.0.2.44",
    }
    reads = []

    def read() -> str:
        reads.append(1)
        return HEADER + _row()

    report = gather("core-up", conf, run, lambda url: "", 1, read_routes=read)
    assert report["services"] == [
        {"name": "docker", "state": "active"},
        {"name": "route:ims-pool", "state": "active"},
        {"name": "route:ims", "state": "inactive"},
    ]
    assert asked == [["systemctl", "is-active", "docker"]]
    assert reads == [1]


def test_failed_route_read_keeps_voice_metrics_and_never_invokes_ip() -> None:
    def denied() -> str:
        raise PermissionError

    conf = {"NETWATCH_ROUTES": f"ims-pool={IMS},{GATEWAY}"}
    report = gather(
        "voice", conf, _runner({"docker exec": KAMCMD}), lambda url: "", 1, read_routes=denied
    )
    assert {"name": "route:ims-pool", "state": "unknown"} in report["services"]  # type: ignore[operator]
    assert report["counters"] == {"volte_registered": 3, "calls_active": 2}


def test_no_route_configuration_does_not_read_the_table() -> None:
    gather("core-up", {}, _runner({}), lambda url: "", 1, read_routes=lambda: pytest.fail("read"))


def test_a_wrong_routes_setting_stops_the_report_like_a_wrong_role() -> None:
    with pytest.raises(ValueError, match="NETWATCH_ROUTES"):
        gather("voice", {"NETWATCH_ROUTES": "ims-pool"}, lambda cmd: "", lambda url: "", 1)
