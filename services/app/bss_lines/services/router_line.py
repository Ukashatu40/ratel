"""Mark a line as a desk phone or not (POST /v1/lines/{line_id}/router-mode, ADR 0019).

A desk phone with WiFi attaches without naming an APN and its router then asks for the data APN
again; RatelLink's router mode gives such a line an attach-only session first so the router's own
request opens the data session. Staff who can sell lines can switch it, to fix a wrong choice at
the counter. RatelLink is told first: if it refuses, nothing changes here. Every real change is in
the line's history (from and to are the line's own state, the reason says what changed).
"""

from __future__ import annotations

import logging
from typing import Protocol

from app.bss_lines.domain.state_machine import LineState
from app.bss_lines.repositories.ports import LinesRepository
from common.logging import log_event

log = logging.getLogger("ratel.bss.lines")


class RouterModeClient(Protocol):
    def set_router_mode(self, imsi: str, *, enabled: bool, idempotency_key: str) -> None: ...


class LineNotFound(Exception):
    """No such line."""


class LineTerminated(Exception):
    """A terminated line keeps its last setting; there is nothing to switch."""


def set_router_device(
    lines: LinesRepository,
    client: RouterModeClient,
    line_id: int,
    *,
    enabled: bool,
    actor: str,
    idempotency_key: str,
) -> bool:
    """True if the setting changed. Raises LineNotFound, LineTerminated and the client's error."""
    line = lines.get(line_id)
    if line is None:
        raise LineNotFound
    if line.state == LineState.TERMINATED.value:
        raise LineTerminated
    # Sent even when the line already says so: it also repairs RatelLink if the two drifted.
    client.set_router_mode(line.imsi, enabled=enabled, idempotency_key=idempotency_key)
    if bool(line.router_device) == enabled:
        return False
    line.router_device = enabled
    lines.save(line)
    lines.add_audit(
        line_id=line.line_id,
        from_state=line.state,
        to_state=line.state,
        actor=actor,
        reason="desk phone (WiFi router) mode on" if enabled else "desk phone mode off",
    )
    lines.commit()
    log_event(log, logging.INFO, "line.router_device.changed", enabled=enabled)
    return True
