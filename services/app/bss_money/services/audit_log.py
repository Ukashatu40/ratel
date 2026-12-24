"""One list of who changed what, merged from the histories the modules already keep (ADR 0020).

Read-only. Each history is read by time, newest first, for one row more than the page holds; the
merged list is cut to the page. The cursor is the last entry given out
(`<microseconds>.<area>.<id>`), so entries that share a moment (one sale writes several) are neither
skipped nor shown twice.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.bss_money.domain.audit_log import STAFF_PREFIX, ActorKind, AuditArea, actor_kind
from app.bss_money.repositories.ports import (
    AuditFilter,
    AuditLogRow,
    AuditLogScope,
    AuditPlace,
)
from app.bss_money.services.desk_reads import BadCursor

_ORDER = {area: rank for rank, area in enumerate(AuditArea)}
_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


@dataclass(frozen=True)
class Entry:
    row: AuditLogRow
    kind: ActorKind
    staff_id: int | None
    actor_name: str


@dataclass(frozen=True)
class LogPage:
    entries: list[Entry]
    next_cursor: str | None


@dataclass(frozen=True)
class _Cursor:
    at: datetime
    area: AuditArea
    row_id: int


def _encode(row: AuditLogRow) -> str:
    return f"{(row.at - _EPOCH) // timedelta(microseconds=1)}.{row.area.value}.{row.row_id}"


def _decode(cursor: str) -> _Cursor:
    try:
        micros, area, row_id = cursor.split(".")
        at = _EPOCH + timedelta(microseconds=int(micros))
        found = _Cursor(at, AuditArea(area), int(row_id))
    except (ValueError, OverflowError):
        raise BadCursor from None
    if not 0 < found.row_id < 2**63:
        raise BadCursor
    return found


def _place(cursor: _Cursor | None, area: AuditArea) -> AuditPlace | None:
    """Where this history continues after the cursor, which may be an entry of another one."""
    if cursor is None:
        return None
    if area is cursor.area:
        return AuditPlace(cursor.at, cursor.row_id)
    return AuditPlace(cursor.at, 0 if _ORDER[area] > _ORDER[cursor.area] else None)


def page(
    scope: AuditLogScope,
    *,
    area: AuditArea | None,
    kind: ActorKind | None,
    staff_id: int | None,
    start: datetime | None,
    end: datetime | None,
    cursor: str | None,
    limit: int,
) -> LogPage:
    """One page, newest first. Raises BadCursor."""
    after = None if cursor is None else _decode(cursor)
    with scope() as log:
        people = log.staff()
        actors = None if staff_id is None else _names_of(staff_id, people)
        wanted = AuditFilter(kind, actors, start, end)
        rows = [
            row
            for one in ([area] if area else list(AuditArea))
            for row in log.rows(one, wanted, _place(after, one), limit + 1)
        ]
    rows.sort(key=lambda r: (_EPOCH - r.at, _ORDER[r.area], -r.row_id))
    shown = rows[:limit]
    by_actor = {name: (i, full) for i, email, full in people for name in _names(i, email)}
    entries = [_entry(row, by_actor) for row in shown]
    return LogPage(entries, _encode(shown[-1]) if len(rows) > limit else None)


def _names(staff_id: int, email: str) -> tuple[str, str]:
    return f"{STAFF_PREFIX}{staff_id}", email


def _names_of(staff_id: int, people: list[tuple[int, str, str]]) -> tuple[str, ...]:
    email = next((e for i, e, _ in people if i == staff_id), None)
    return (f"{STAFF_PREFIX}{staff_id}",) if email is None else _names(staff_id, email)


def _entry(row: AuditLogRow, by_actor: dict[str, tuple[int, str]]) -> Entry:
    staff_id, name = by_actor.get(row.actor, (None, row.actor))
    return Entry(row, actor_kind(row.actor), staff_id, name)
