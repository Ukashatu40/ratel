"""Serialize access changes with line lifecycle writes. Never transfer a grant on number reuse."""

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bss_lines.domain.state_machine import LineState
from app.bss_lines.models.lines import InterconnectAccess, Line, LineAudit
from common.errors import ApiError

IN_SERVICE = (LineState.ACTIVE, LineState.OUT_OF_DATA, LineState.EXPIRED)


@dataclass(frozen=True)
class Access:
    enabled: bool
    can_enable: bool
    version: int


def access(db: Session, line_id: int, *, change: tuple[bool, int, int] | None = None) -> Access:
    query = select(Line).where(Line.line_id == line_id)
    line = db.scalar(query.with_for_update() if change else query)
    if line is None:
        raise ApiError(404, "not_found", "Line not found.")
    eligible = line.state in IN_SERVICE and bool(re.fullmatch(r"234206473[0-9]{4}", line.msisdn))
    entry = db.get(InterconnectAccess, line.msisdn)
    owns = entry is not None and entry.line_id == line_id
    enabled = bool(entry and owns and entry.enabled)
    version = entry.version if entry and owns else 0
    if change is None:
        return Access(enabled, eligible, version)

    desired, expected, staff_id = change
    if line.state == LineState.TERMINATED or (desired and not eligible):
        raise ApiError(409, "conflict", "Line unavailable for this change. Refresh the line.")
    if expected != version:
        # Repeating the last committed choice leaves one audit record.
        if desired == enabled and expected + 1 == version:
            return Access(enabled, eligible, version)
        raise ApiError(409, "conflict", "Interconnect changed. Review its current status.")
    if enabled == desired:
        return Access(enabled, eligible, version)
    if entry is None:
        entry = InterconnectAccess(msisdn=line.msisdn)
        db.add(entry)
    entry.line_id = line_id
    entry.enabled = desired
    entry.version = version + 1
    db.add(
        LineAudit(
            line_id=line_id,
            from_state=line.state,
            to_state=line.state,
            actor=f"staff:{staff_id}",
            reason="Outgoing interconnect turned " + ("on" if desired else "off"),
        )
    )
    db.flush()
    return Access(desired, eligible, entry.version)


def permitted(db: Session, msisdn: str) -> bool:
    # The original gateway permits a few network-only test numbers. A new assignment
    # ends that exception, even before activation. No policy row means off.
    entry = db.get(InterconnectAccess, msisdn)
    if not entry or not entry.enabled:
        return False
    if entry.line_id is None:
        return db.scalar(select(Line.line_id).where(Line.msisdn == msisdn).limit(1)) is None
    return (
        db.scalar(
            select(Line.line_id).where(
                Line.line_id == entry.line_id, Line.msisdn == msisdn, Line.state.in_(IN_SERVICE)
            )
        )
        is not None
    )
