"""Which lines have their internet stopped on core-up (ADR 0016). Pure rules, no I/O.

A line's data is stopped when its plan ended (`expired`), or when its allowance is used up on a
plan that stops data (`out_of_data` and `on_exhaustion` `stop`). A plan that slows data keeps the
internet, at the slow speeds RatelLink sets. Calls and texts are never stopped here: the gate only
touches the internet APN's traffic on core-up (`ogstun`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from app.bss_lines.domain.state_machine import DataMode, LineState, OnExhaustion

# The only states that can have their data stopped; the query reads these and nothing else.
GATED_STATES: tuple[str, ...] = (LineState.EXPIRED.value, LineState.OUT_OF_DATA.value)


def data_stopped(state: str, on_exhaustion: str) -> bool:
    if state == LineState.EXPIRED:
        return True
    return state == LineState.OUT_OF_DATA and on_exhaustion == OnExhaustion.STOP


def block_version(imsis: Iterable[str]) -> str:
    """A short fingerprint of the list, so the agent can tell a change from a repeat."""
    joined = "\n".join(sorted(set(imsis)))
    return hashlib.sha256(joined.encode("ascii")).hexdigest()[:16]


# The states whose subscriber may have lost its data APN to the old rule, and must have it back.
REPAIRABLE_STATES: tuple[str, ...] = (
    LineState.ACTIVE.value,
    LineState.OUT_OF_DATA.value,
    LineState.EXPIRED.value,
)


def repair_mode(state: str, on_exhaustion: str) -> DataMode | None:
    """The /data mode that puts a line's data APN back as it should be now (ADR 0016, step 5).

    Until 2026-12-11 the state machine removed the data APN when a line expired or ran out on a
    plan that stops, and Open5GS then refused the phone's whole attach. The data gate stops those
    lines now, so every line in service gets its data session back: `slow` for a line out of data
    on a plan that slows (as it had), `full` for every other line in service (the gate blocks the
    expired and stopped ones). None for a line not in service (awaiting activation, suspended,
    terminated): it is left alone.
    """
    if state not in REPAIRABLE_STATES:
        return None
    if state == LineState.OUT_OF_DATA and on_exhaustion == OnExhaustion.SLOW:
        return DataMode.SLOW
    return DataMode.FULL
