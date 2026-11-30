"""Which lines have their internet stopped on core-up (ADR 0016). Pure rules, no I/O.

A line's data is stopped when its plan ended (`expired`), or when its allowance is used up on a
plan that stops data (`out_of_data` and `on_exhaustion` `stop`). A plan that slows data keeps the
internet, at the slow speeds RatelLink sets. Calls and texts are never stopped here: the gate only
touches the internet APN's traffic on core-up (`ogstun`).
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable

from app.bss_lines.domain.state_machine import LineState, OnExhaustion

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
