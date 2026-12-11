"""Notice when phones lose their registration for calls (customer satisfaction, item 7).

Pure: no database, no clock, no I/O. On 2026-12-11 an S-CSCF restart dropped every phone's
registration with the IMS: the phones kept data and showed signal, but could not receive calls until
each re-registered (up to an hour, or an airplane-mode toggle). Nothing showed it. The voice VM
already reports `volte_registered` every 30 seconds (ADR 0014); this keeps, with that report, the
highest count of the last hour and whether a drop is going on, so RatelDesk's Network page can show
it in red.

A drop starts when the count falls to half or less of the hour's highest, and by at least
`MIN_LOST` phones (so one or two phones switched off at night are not a drop). It ends when the
count is back to four fifths of where it fell from, or after `SHOWN_FOR`, so a drop at night that
nobody fixes does not stay red for days.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta

PEAK_WINDOW = timedelta(hours=1)
DROP_SHARE = 0.5
MIN_LOST = 3
RECOVER_SHARE = 0.8
SHOWN_FOR = timedelta(hours=6)


@dataclass(frozen=True)
class Drop:
    from_count: int
    lowest: int
    since: datetime


@dataclass(frozen=True)
class RegistrationWatch:
    peak: int
    peak_at: datetime
    drop: Drop | None = None


@dataclass(frozen=True)
class WatchChange:
    watch: RegistrationWatch | None
    started: Drop | None = None  # a drop began with this report
    ended: Drop | None = None  # a drop ended (recovered, or shown long enough)


def next_watch(
    before: RegistrationWatch | None, registered: int | None, now: datetime
) -> WatchChange:
    """The watch after a report with `registered` phones (None: the count was not known)."""
    if registered is None:
        return WatchChange(before)
    if before is None:
        return WatchChange(RegistrationWatch(registered, now))

    watch = before
    if registered >= watch.peak or now - watch.peak_at > PEAK_WINDOW:
        watch = replace(watch, peak=registered, peak_at=now)

    drop = before.drop
    if drop is not None:
        recovered = registered >= drop.from_count * RECOVER_SHARE
        if recovered or now - drop.since > SHOWN_FOR:
            return WatchChange(replace(watch, drop=None), ended=drop)
        if registered < drop.lowest:
            drop = replace(drop, lowest=registered)
        return WatchChange(replace(watch, drop=drop))

    lost = before.peak - registered
    if lost >= MIN_LOST and registered <= before.peak * DROP_SHARE:
        started = Drop(from_count=before.peak, lowest=registered, since=now)
        return WatchChange(replace(watch, drop=started), started=started)
    return WatchChange(watch)


def to_json(watch: RegistrationWatch | None) -> dict[str, object] | None:
    if watch is None:
        return None
    drop = watch.drop
    return {
        "peak": watch.peak,
        "peak_at": watch.peak_at.isoformat(),
        "drop": None
        if drop is None
        else {"from": drop.from_count, "lowest": drop.lowest, "since": drop.since.isoformat()},
    }


def from_json(value: object) -> RegistrationWatch | None:
    """The stored watch, or None for anything that is not one (an old report, a damaged value)."""
    if not isinstance(value, dict):
        return None
    try:
        raw_drop = value.get("drop")
        drop = (
            None
            if raw_drop is None
            else Drop(
                int(raw_drop["from"]),
                int(raw_drop["lowest"]),
                datetime.fromisoformat(raw_drop["since"]),
            )
        )
        return RegistrationWatch(int(value["peak"]), datetime.fromisoformat(value["peak_at"]), drop)
    except (KeyError, TypeError, ValueError):
        return None
