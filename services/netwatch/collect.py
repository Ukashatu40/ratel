"""Read one VM's state into a report (ADR 0014). The commands and fetches are passed in, so the
parsing is tested without a network VM.

Each VM's report holds only the counters bss-app accepts from it (app/network_watch/domain):
core-cp the core's counters and the eNBs with an S1 connection, the voice VM the IMS counters, every
VM the state of its services and of the routes it must have (NETWATCH_ROUTES). A number that cannot
be read is sent as null, never guessed.
"""

from __future__ import annotations

import ipaddress
import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

Run = Callable[[Sequence[str]], str]  # runs a command, returns its standard output
Fetch = Callable[[str], str]  # GETs a URL, returns the body

ROLES = ("core-cp", "core-up", "voice")
S1_PORT = 36412
RX_PORT = 3871

DEFAULT_SERVICES = {
    "core-cp": (
        "open5gs-mmed open5gs-sgwcd open5gs-smfd open5gs-hssd open5gs-pcrfd mongod ratel-link "
        "osmo-msc osmo-hlr osmo-stp"
    ),
    "core-up": "open5gs-upfd open5gs-sgwud ratel-meter ratel-meter-nft",
    "voice": "docker ratel-meter-calls ratel-customer-sms.timer",
}
DEFAULT_MME_METRICS = "http://127.0.0.2:9090/metrics"
DEFAULT_SMF_METRICS = "http://127.0.0.4:9090/metrics"

# Prometheus name -> the name bss-app knows, per source.
MME_COUNTERS = {"enb_ue": "phones_connected", "mme_session": "mme_sessions"}
SMF_COUNTERS = {
    "ues_active": "phones_attached",
    "gtp2_sessions_active": "data_sessions",
    "bearers_active": "bearers",
}
# Kamailio statistic -> the name bss-app knows.
PCSCF_COUNTERS = {
    "ims_usrloc_pcscf:registered_contacts": "volte_registered",
    "dialog_ng:active": "calls_active",
}

_METRIC = re.compile(r"^([a-zA-Z_:][a-zA-Z0-9_:]*)\s+(-?[0-9.eE+]+)\s*$")
_STAT = re.compile(r"^\s*([A-Za-z0-9_]+:[A-Za-z0-9_]+)\s*=\s*(-?[0-9]+)\s*$")
_SERVICE_NAME = re.compile(r"^[A-Za-z0-9@._:-]{1,64}$")


def prometheus(text: str) -> dict[str, int]:
    """Unlabelled metrics as whole numbers. Labelled ones are not used, so they are skipped."""
    found: dict[str, int] = {}
    for line in text.splitlines():
        match = _METRIC.match(line)
        if match:
            try:
                found[match.group(1)] = int(float(match.group(2)))
            except (ValueError, OverflowError):
                continue
    return found


def kamailio_stats(text: str) -> dict[str, int]:
    """`kamcmd stats.get_statistics all` lines like `dialog_ng:active = 0`."""
    return {m.group(1): int(m.group(2)) for m in map(_STAT.match, text.splitlines()) if m}


def _host_of(endpoint: str) -> str:
    """`192.0.2.38:36412`, `[::ffff:192.0.2.1]:36412` or `192.0.2.42%ens18:36412` -> address."""
    host = endpoint.rsplit(":", 1)[0].strip("[]")
    host = host.split("%", 1)[0]
    return host.removeprefix("::ffff:")


def s1_peers(text: str, port: int = S1_PORT) -> list[str]:
    """The eNBs with an established S1 association, from `ss -Hn --sctp`.

    Each association is printed once, then once per extra path as an indented "`- ESTAB" line; only
    the first counts. Core-internal SCTP (SGs, M3UA) uses other ports and is not an eNB.
    """
    peers: set[str] = set()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 5 or fields[0] != "ESTAB":
            continue
        local, peer = fields[3], fields[4]
        if local.rsplit(":", 1)[-1] == str(port):
            peers.add(_host_of(peer))
    return sorted(peers)


def count_lines(text: str) -> int:
    return sum(1 for line in text.splitlines() if line.strip())


def unit_states(units: Sequence[str], text: str) -> list[dict[str, str]]:
    """`systemctl is-active a b c` prints one state per unit, in order."""
    states = [line.strip() for line in text.splitlines() if line.strip()]
    states += ["unknown"] * (len(units) - len(states))
    return [{"name": u, "state": s[:32] or "unknown"} for u, s in zip(units, states, strict=False)]


def container_states(text: str) -> list[dict[str, str]]:
    """`docker ps -a --format '{{.Names}}\\t{{.State}}'` -> one service per container."""
    found = []
    for line in text.splitlines():
        name, _, state = line.partition("\t")
        name, state = name.strip(), state.strip()
        if _SERVICE_NAME.match(name) and state:
            found.append({"name": f"container:{name}", "state": state[:32]})
    return sorted(found, key=lambda s: s["name"])


def parse_routes(text: str) -> list[tuple[str, str, str]]:
    """`NETWATCH_ROUTES`: `ims-pool=10.46.0.0/16,192.0.2.43;other=...` -> (name, network, gateway).

    The routes this VM must have for the service to work, each to a network through one gateway.
    A malformed entry raises ValueError, so a typo is found at the first dry run, not as a route
    that is silently never checked.
    """
    routes: list[tuple[str, str, str]] = []
    for part in filter(None, (p.strip() for p in text.split(";"))):
        name, sep, rest = part.partition("=")
        network, comma, gateway = rest.partition(",")
        name, network, gateway = name.strip(), network.strip(), gateway.strip()
        if not sep or not comma or not name or not _SERVICE_NAME.match(f"route:{name}"):
            raise ValueError("NETWATCH_ROUTES: each route is name=network,gateway")
        try:
            network = str(ipaddress.IPv4Network(network))
            gateway = str(ipaddress.IPv4Address(gateway))
        except ValueError:
            raise ValueError(f"NETWATCH_ROUTES: {name} is not network,gateway") from None
        routes.append((name, network, gateway))
    return routes


def _read_routes() -> str:
    # The unit forbids capset, which some versions of ip invoke even for a read.
    # This is the main IPv4 table of our network namespace. No subprocess or privileges.
    return Path("/proc/net/route").read_text(encoding="ascii")


def _ipv4(field: str) -> ipaddress.IPv4Address:
    # Linux prints the four address bytes as a native-endian hexadecimal word.
    if not re.fullmatch(r"[0-9a-fA-F]{8}", field):
        raise ValueError("invalid IPv4 route field")
    return ipaddress.IPv4Address(int(field, 16).to_bytes(4, sys.byteorder))


def route_state(table: str | None, network: str, gateway: str) -> str:
    """Check the lowest-metric exact route. Never infer health from a default route."""
    lines = table.splitlines() if table else []
    header = "Iface Destination Gateway Flags RefCnt Use Metric Mask".split()
    if not lines or lines[0].split()[:8] != header:
        return "unknown"
    target = ipaddress.IPv4Network(network)
    best: int | None = None
    matches: set[bool] = set()
    for line in lines[1:]:
        if not line.strip():
            continue
        fields = line.split()
        if (
            len(fields) < 8
            or not re.fullmatch(r"[0-9a-fA-F]+", fields[3])
            or not fields[6].isdigit()
        ):
            return "unknown"
        try:
            destination, via, mask = map(_ipv4, (fields[1], fields[2], fields[7]))
            flags, metric = int(fields[3], 16), int(fields[6])
        except ValueError:
            return "unknown"
        if destination != target.network_address or mask != target.netmask:
            continue
        if best is None or metric < best:
            best = metric
            matches.clear()
        if metric == best:
            # RTF_UP and RTF_GATEWAY must both be set, RTF_REJECT must be clear.
            usable = flags & 0x3 == 0x3 and not flags & 0x200
            matches.add(usable and str(via) == gateway)
    if len(matches) > 1:  # equally preferred routes disagree
        return "unknown"
    return "active" if matches == {True} else "inactive"


def _safe(read: Callable[[], str]) -> str | None:
    try:
        return read()
    except Exception:  # a source that cannot be read gives null, never a stop
        return None


def _metrics(fetch: Fetch, url: str) -> dict[str, int]:
    body = _safe(lambda: fetch(url))
    return {} if body is None else prometheus(body)


def gather(
    role: str,
    conf: dict[str, str],
    run: Run,
    fetch: Fetch,
    now: int,
    *,
    read_routes: Callable[[], str] = _read_routes,
) -> dict[str, object]:
    """One report for this VM, in the shape POST /v1/network/reports takes."""
    if role not in ROLES:
        raise ValueError(f"NETWATCH_ROLE must be one of {', '.join(ROLES)}")
    units = (conf.get("NETWATCH_SERVICES") or DEFAULT_SERVICES[role]).split()
    report: dict[str, object] = {"taken_at": now, "counters": {}, "services": []}
    counters: dict[str, int | None] = {}
    services: list[dict[str, str]] = []
    if units:
        states = _safe(lambda: run(["systemctl", "is-active", *units]))
        services += unit_states(units, states or "")
    routes = parse_routes(conf.get("NETWATCH_ROUTES") or "")
    table = _safe(read_routes) if routes else None
    for name, network, gateway in routes:
        services.append({"name": f"route:{name}", "state": route_state(table, network, gateway)})
    if role == "core-cp":
        s1 = _safe(lambda: run(["ss", "-Hn", "--sctp"]))
        report["enbs"] = None if s1 is None else s1_peers(s1)
        for url, names in (
            (conf.get("NETWATCH_MME_METRICS") or DEFAULT_MME_METRICS, MME_COUNTERS),
            (conf.get("NETWATCH_SMF_METRICS") or DEFAULT_SMF_METRICS, SMF_COUNTERS),
        ):
            metrics = _metrics(fetch, url)
            for metric, name in names.items():
                counters[name] = metrics.get(metric)
        # Either side may open the Rx link: on 2026-11-28 core-cp's PCRF had connected out to the
        # P-CSCF's port 3871, so the port was the far end's. Count it whichever end it is.
        rx_filter = f"( sport = :{RX_PORT} or dport = :{RX_PORT} )"
        rx = _safe(lambda: run(["ss", "-Hnt", "state", "established", rx_filter]))
        counters["pcrf_rx_peers"] = None if rx is None else count_lines(rx)
    elif role == "voice":
        containers = _safe(
            lambda: run(["docker", "ps", "-a", "--format", "{{.Names}}\t{{.State}}"])
        )
        services += container_states(containers or "")
        pcscf = conf.get("NETWATCH_PCSCF_CONTAINER") or "pcscf"
        stats_text = _safe(
            lambda: run(["docker", "exec", pcscf, "kamcmd", "stats.get_statistics", "all"])
        )
        stats = {} if stats_text is None else kamailio_stats(stats_text)
        for stat, name in PCSCF_COUNTERS.items():
            counters[name] = stats.get(stat)
    report["counters"] = counters
    report["services"] = services[:40]
    return report
