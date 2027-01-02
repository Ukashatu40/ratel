"""The Call records page (ADR 0023): the calls, the figures for each carrier, and the export.

Call records are personal data (who called whom, and when): nothing here logs a number or a call.
An export is the one thing that is recorded: who took it, for which days and filters, how many
calls and the file's checksum, never what the file holds.
"""

from __future__ import annotations

import csv
import hashlib
import tempfile
from dataclasses import dataclass, field
from typing import IO

from app.bss_money.domain.call_health import CallType
from app.bss_money.domain.call_records import (
    EXPORT_COLUMNS,
    MAX_EXPORT_ROWS,
    NO_ROUTE,
    ROW_COUNT_MARK,
    CallLine,
    DateRange,
    TooManyRows,
    carrier_code,
    export_row,
)
from app.bss_money.domain.networks import Network
from app.bss_money.domain.voice import national_msisdn
from app.bss_money.repositories.ports import CallRecordSearch, CallRecordsScope
from app.bss_money.services.desk_reads import decode_call_cursor, encode_call_cursor

PAGE = 50
TOP_OUTCOMES = 3
EXPORT_BATCH = 1000
_IN_MEMORY = 8 * 1024 * 1024  # a larger export is written to a temporary file on disk


@dataclass(frozen=True)
class Filters:
    """What staff asked for. `route` is a carrier's name, or NO_ROUTE for calls with none."""

    end_reasons: tuple[str, ...] = ()
    call_type: CallType | None = None
    route: str | None = None
    number: str | None = None  # a whole number, or the last digits of one
    prefix: str | None = None  # the first digits of a number, in the 0 or 234 form
    network: Network | None = None


def search(days: DateRange, wanted: Filters) -> CallRecordSearch:
    """A whole Nigerian number matches exactly and fewer digits match a number's end; `prefix`
    matches its beginning, whichever way it was typed (0803 and 234803 are the same)."""
    whole = None if wanted.number is None else national_msisdn(wanted.number)
    start = wanted.prefix
    if start is not None and start.startswith("0"):
        start = "234" + start[1:]
    return CallRecordSearch(
        start=days.start,
        end=days.end,
        end_reasons=wanted.end_reasons,
        call_type=wanted.call_type,
        network=wanted.network,
        route=None if wanted.route == NO_ROUTE else wanted.route,
        no_route=wanted.route == NO_ROUTE,
        number=whole,
        number_end=wanted.number if whole is None else None,
        number_start=start if wanted.number is None else None,
    )


@dataclass(frozen=True)
class CallRecordPage:
    calls: list[CallLine]
    next_cursor: str | None


def page(
    scope: CallRecordsScope,
    days: DateRange,
    prefixes: tuple[str, ...],
    wanted: Filters,
    *,
    cursor: str | None,
) -> CallRecordPage:
    """One page, newest first. Raises BadCursor."""
    before = None if cursor is None else decode_call_cursor(cursor)
    with scope() as repo:
        rows = repo.page(search(days, wanted), prefixes, before, PAGE + 1)
    shown = rows[:PAGE]
    more = len(rows) > PAGE
    return CallRecordPage(
        shown, encode_call_cursor(shown[-1].started_at, shown[-1].call_id) if more else None
    )


@dataclass(frozen=True)
class Outcome:
    """How calls that were not answered ended. `carrier_code` is the carrier's own code where the
    trunk gateway kept it (a carrier's 503 reaches the call server as 500)."""

    carrier_code: int | None
    sip_code: int | None
    end_reason: str
    calls: int


@dataclass(frozen=True)
class RouteSummary:
    route: str | None  # None: no carrier (on-net, or from before the route was kept)
    calls: int = 0
    answered: int = 0
    seconds: int = 0
    rated_kobo: int = 0
    unrated: int = 0
    outcomes: list[Outcome] = field(default_factory=list)  # the most frequent first


@dataclass(frozen=True)
class RecordsSummary:
    totals: RouteSummary
    routes: list[RouteSummary]  # carriers by name, then the calls with none


def summary(
    scope: CallRecordsScope, days: DateRange, prefixes: tuple[str, ...], wanted: Filters
) -> RecordsSummary:
    looked_for = search(days, wanted)
    with scope() as repo:
        counts = repo.by_route(looked_for, prefixes)
        endings = repo.not_answered(looked_for, prefixes)
    outcomes: dict[str | None, dict[tuple[int | None, int | None, str], int]] = {}
    for e in endings:
        key = (carrier_code(e.route_attempts), e.sip_code, e.end_reason)
        of_route = outcomes.setdefault(e.route, {})
        of_route[key] = of_route.get(key, 0) + e.calls
    routes = []
    for c in sorted(counts, key=lambda c: (c.route is None, c.route or "")):
        ranked = sorted(
            outcomes.get(c.route, {}).items(),
            key=lambda kv: (-kv[1], kv[0][0] or 0, kv[0][1] or 0, kv[0][2]),
        )
        routes.append(
            RouteSummary(
                c.route,
                c.calls,
                c.answered,
                c.seconds,
                c.rated_kobo,
                c.unrated,
                [Outcome(*key, calls) for key, calls in ranked[:TOP_OUTCOMES]],
            )
        )
    totals = RouteSummary(
        None,
        sum(r.calls for r in routes),
        sum(r.answered for r in routes),
        sum(r.seconds for r in routes),
        sum(r.rated_kobo for r in routes),
        sum(r.unrated for r in routes),
    )
    return RecordsSummary(totals, routes)


@dataclass(frozen=True)
class Export:
    """A finished file, read from its start. The caller closes it."""

    file: IO[bytes]
    name: str
    rows: int
    size: int
    sha256: str


class _Counted:
    """What csv writes to: the file, its length and its checksum, kept together."""

    def __init__(self, raw: IO[bytes]) -> None:
        self._raw = raw
        self.digest = hashlib.sha256()
        self.size = 0

    def write(self, text: str) -> int:
        data = text.encode("utf-8")
        self._raw.write(data)
        self.digest.update(data)
        self.size += len(data)
        return len(text)


def _filter_words(wanted: Filters) -> str:
    """The filters as the audit log keeps them. Never a number: only that one was used."""
    words = []
    if wanted.call_type is not None:
        words.append(f"type {wanted.call_type.value}")
    if wanted.network is not None:
        words.append(f"network {wanted.network.value}")
    if wanted.route is not None:
        words.append(f"route {wanted.route}")
    if wanted.end_reasons:
        words.append("results " + "+".join(sorted(wanted.end_reasons)))
    if wanted.number is not None or wanted.prefix is not None:
        words.append("a number filter")
    return ", ".join(words) or "no filters"


def export(
    scope: CallRecordsScope,
    days: DateRange,
    prefixes: tuple[str, ...],
    wanted: Filters,
    *,
    actor: str,
    reason: str,
) -> Export:
    """The whole search as one CSV file, oldest call first, or nothing: the file is finished and
    the audit line written, with the reason given, before a byte is handed over. Call records are
    never exported without a logged reason (SECURITY_AND_PRIVACY.md). Raises TooManyRows."""
    looked_for = search(days, wanted)
    raw: IO[bytes] = tempfile.SpooledTemporaryFile(max_size=_IN_MEMORY)
    try:
        out = _Counted(raw)
        lines = csv.writer(out, lineterminator="\r\n")
        lines.writerow(EXPORT_COLUMNS)
        rows = 0
        with scope() as repo:
            if repo.count(looked_for, prefixes) > MAX_EXPORT_ROWS:
                raise TooManyRows
            for call in repo.each(looked_for, prefixes, EXPORT_BATCH):
                rows += 1
                if rows > MAX_EXPORT_ROWS:  # calls kept arriving while it was read
                    raise TooManyRows
                lines.writerow(export_row(call))
            lines.writerow((ROW_COUNT_MARK, rows))
            digest = out.digest.hexdigest()
            repo.record_export(
                actor=actor,
                reason=reason,
                detail=(
                    f"{days.first} to {days.last}, {_filter_words(wanted)}, "
                    f"{rows} rows, sha256 {digest}"
                ),
            )
        raw.seek(0)
    except BaseException:
        raw.close()
        raise
    name = f"ratelplus-call-records-{days.first}-to-{days.last}.csv"
    return Export(raw, name, rows, out.size, digest)
