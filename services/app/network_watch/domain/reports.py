"""What the network VMs report and how it is read (ADR 0014). Pure: no database, no clock, no I/O.

Each VM runs the collector (services/netwatch) every 30 seconds and pushes what its terminal shows:
counters (phones attached, VoLTE registrations, calls in progress), the state of its services and,
on core-cp, the address of every eNB with an S1 connection. bss-app keeps the latest report per VM
and whether each eNB is up, and since when. Nothing here changes the network.
"""

from __future__ import annotations

import ipaddress
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum


class Host(StrEnum):
    CORE_CP = "core-cp"
    CORE_UP = "core-up"
    VOICE = "voice"


# The counters each VM may report, by the names RatelDesk shows. Anything else is refused,
# so a collector cannot fill the page with numbers nobody defined.
COUNTERS: dict[Host, frozenset[str]] = {
    Host.CORE_CP: frozenset(
        {
            "phones_attached",  # SMF ues_active: phones with a data session
            "phones_connected",  # MME enb_ue: phones with a radio connection right now (not idle)
            "data_sessions",  # SMF gtp2_sessions_active
            "bearers",  # SMF bearers_active
            "mme_sessions",  # MME mme_session
            "pcrf_rx_peers",  # established Diameter Rx connections to the PCRF (port 3871)
        }
    ),
    # core-up reports its services only for now: which UPF counter is right is not checked yet.
    Host.CORE_UP: frozenset(),
    Host.VOICE: frozenset(
        {
            "volte_registered",  # P-CSCF ims_usrloc_pcscf:registered_contacts
            "calls_active",  # P-CSCF dialog_ng:active
        }
    ),
}
MAX_SERVICES = 40
MAX_ENBS = 200
MAX_COUNTER = 10_000_000
# A VM that has not reported for this long is shown as silent, and its numbers as unknown.
STALE_AFTER = timedelta(seconds=90)
# A report taken further in the future than this means the VM's clock is wrong (it is logged).
MAX_CLOCK_AHEAD = timedelta(minutes=5)


@dataclass(frozen=True)
class ServiceState:
    name: str
    state: str


@dataclass(frozen=True)
class Report:
    host: Host
    taken_at: datetime
    counters: dict[str, int | None]
    services: tuple[ServiceState, ...]
    enbs: frozenset[str] | None  # core-cp only: the eNBs with an S1 connection


def clean_report(report: Report, now: datetime) -> tuple[Report, list[str]]:
    """The report as it is kept, and what was left out of it and why (for the log).

    A collector is a VM's own program with its own key, so a report is never refused for what it
    holds; what does not belong is left out and logged, so a wrong setting on a VM shows in
    bss-app's log without losing the rest of its report:
    - a counter this VM may not report, or eNBs from a VM other than core-cp: left out;
    - an eNB address that is not an IP address: left out;
    - a counter below zero or absurdly large: unknown. Open5GS 2.8 counts some sessions below zero
      after restarts (pfcp_sessions_active was -104 on 2026-11-28);
    - a report from the future (the VM's clock is ahead): kept as taken now, so it cannot hold
      back the reports after it.
    """
    left_out: list[str] = []
    if report.taken_at - now > MAX_CLOCK_AHEAD:
        left_out.append("taken_at is in the future: check the VM's clock")
    taken_at = min(report.taken_at, now)
    counters: dict[str, int | None] = {}
    for name, value in report.counters.items():
        if name not in COUNTERS[report.host]:
            left_out.append(f"counter {name[:40]!r} is not one {report.host} reports")
            continue
        counters[name] = value if value is not None and 0 <= value <= MAX_COUNTER else None
    enbs = report.enbs
    if enbs is not None and report.host is not Host.CORE_CP:
        left_out.append("only core-cp reports eNBs")
        enbs = None
    if enbs is not None:
        valid = sorted(a for a in enbs if _is_address(a))
        if len(valid) != len(enbs):
            left_out.append(f"{len(enbs) - len(valid)} eNB address(es) are not IP addresses")
        enbs = frozenset(valid[:MAX_ENBS])
    return Report(report.host, taken_at, counters, report.services[:MAX_SERVICES], enbs), left_out


def _is_address(address: str) -> bool:
    try:
        ipaddress.ip_address(address)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class EnbState:
    address: str
    up: bool
    since: datetime  # when it last came up or went down
    last_seen: datetime | None


def next_enb_states(
    known: dict[str, EnbState], connected: frozenset[str], now: datetime
) -> list[EnbState]:
    """The eNBs whose state changes with this report from core-cp: new ones, up ones, down ones.

    An eNB stays known once seen, so one that drops shows as down with the time it dropped.
    """
    changed: list[EnbState] = []
    for address in sorted(connected):
        before = known.get(address)
        since = now if before is None or not before.up else before.since
        changed.append(EnbState(address, True, since, now))
    for address, before in sorted(known.items()):
        if before.up and address not in connected:
            changed.append(EnbState(address, False, now, before.last_seen))
    return changed


def parse_sites(text: str) -> dict[str, str]:
    """`Main=192.0.2.37,192.0.2.38;Bayero=...` -> {address: site}.

    The site names and addresses live in bss-app's settings file, never in this repository. A
    malformed entry raises ValueError, so a typo is found when the app starts.
    """
    sites: dict[str, str] = {}
    for part in filter(None, (p.strip() for p in text.split(";"))):
        name, sep, addresses = part.partition("=")
        if not sep or not name.strip():
            raise ValueError("NETWORK_SITES: each site is Name=address,address")
        for address in filter(None, (a.strip() for a in addresses.split(","))):
            try:
                ipaddress.ip_address(address)
            except ValueError:
                raise ValueError("NETWORK_SITES: an address is not an IP address") from None
            sites[address] = name.strip()
    return sites


def is_stale(reported_at: datetime | None, now: datetime) -> bool:
    return reported_at is None or now - reported_at > STALE_AFTER
