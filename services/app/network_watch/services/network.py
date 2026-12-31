"""Keep what the network VMs report, and put it together for RatelDesk's Network page (ADR 0014)."""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from datetime import datetime

from app.network_watch.domain.registrations import Drop, next_watch
from app.network_watch.domain.reports import (
    COUNTERS,
    Host,
    Report,
    ServiceState,
    clean_report,
    is_stale,
    next_enb_states,
)
from app.network_watch.repositories.ports import NetworkScope
from common.logging import log_event

log = logging.getLogger("ratel.network")


def record_report(scope: NetworkScope, report: Report, now: datetime) -> bool:
    """Keep the report. False when an equal or newer one from the same VM is kept already.

    What does not belong in it is left out and logged (domain clean_report), never refused.
    """
    report, left_out = clean_report(report, now)
    for reason in left_out:
        log_event(
            log,
            logging.WARNING,
            "network.report_part_left_out",
            host=report.host.value,
            reason=reason,
        )
    with scope() as repo:
        kept = repo.report_of(report.host, lock=True)
        if kept is not None and kept.report.taken_at >= report.taken_at:
            return False
        watch = None
        if report.host is Host.VOICE:
            change = next_watch(
                None if kept is None else kept.watch,
                report.counters.get("volte_registered"),
                now,
            )
            watch = change.watch
            if change.started is not None:
                log_event(
                    log,
                    logging.WARNING,
                    "network.volte_drop",
                    from_count=change.started.from_count,
                    to_count=change.started.lowest,
                )
            if change.ended is not None:
                log_event(log, logging.INFO, "network.volte_drop_ended")
        repo.save_report(report, now, watch)
        if report.enbs is not None:
            changed = next_enb_states(repo.enbs(lock=True), report.enbs, now)
            repo.save_enbs(changed)
            for state in changed:
                if state.since == now:  # it came up or went down with this report
                    log_event(
                        log,
                        logging.INFO if state.up else logging.WARNING,
                        "network.enb_up" if state.up else "network.enb_down",
                        enb=state.address,
                    )
    return True


@dataclass(frozen=True)
class HostView:
    host: Host
    reported_at: datetime | None
    stale: bool
    services: tuple[ServiceState, ...]


@dataclass(frozen=True)
class EnbView:
    address: str
    site: str | None
    up: bool | None  # None: named in the sites setting but never connected
    since: datetime | None
    last_seen: datetime | None


@dataclass(frozen=True)
class NetworkView:
    hosts: tuple[HostView, ...]
    enbs: tuple[EnbView, ...]
    counters: dict[str, int | None]  # None: unknown (the VM is silent, or the number was wrong)
    # Phones lost their registration for calls (domain/registrations.py); None when there is no
    # drop, or the voice VM is silent (the page shows it silent instead).
    volte_drop: Drop | None = None


def network_view(scope: NetworkScope, sites: dict[str, str], now: datetime) -> NetworkView:
    """The page: each VM and whether it reports, every eNB by site, and the counters.

    A silent VM's numbers are unknown, not its last numbers: an old count shown as current is
    worse than none. eNB states are kept as they were, with the time of the last report.
    """
    with scope() as repo:
        stored = {s.report.host: s for s in repo.reports()}
        enbs = repo.enbs()
    hosts: list[HostView] = []
    counters: dict[str, int | None] = {}
    volte_drop: Drop | None = None
    for host in Host:
        kept = stored.get(host)
        stale = is_stale(None if kept is None else kept.received_at, now)
        hosts.append(
            HostView(
                host,
                None if kept is None else kept.received_at,
                stale,
                () if kept is None else kept.report.services,
            )
        )
        for name in sorted(COUNTERS[host]):
            counters[name] = None if kept is None or stale else kept.report.counters.get(name)
        if host is Host.VOICE and kept is not None and not stale and kept.watch is not None:
            volte_drop = kept.watch.drop
    views = [
        EnbView(e.address, sites.get(e.address), e.up, e.since, e.last_seen) for e in enbs.values()
    ]
    views += [
        EnbView(address, site, None, None, None)
        for address, site in sites.items()
        if address not in enbs
    ]
    views.sort(key=lambda v: (v.site is None, v.site or "", _sort_key(v.address)))
    return NetworkView(tuple(hosts), tuple(views), counters, volte_drop)


def _sort_key(address: str) -> tuple[int, int]:
    ip = ipaddress.ip_address(address)
    return (ip.version, int(ip))
