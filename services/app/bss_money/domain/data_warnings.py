"""Warning SMS before and when a line's data or plan runs out (customer satisfaction, item 1).

Pure rules, no I/O. The rating job asks, after it has judged a line, which warnings are due; each
one has a key that makes it happen once (`customer_sms.dedupe_key`), so asking again every run
queues nothing more. A new purchase makes a new bucket or a new end date, so the same warning
can come again for the new allowance.

- `data_low`: an active line with a fifth or less of its current data left.
- `data_finished`: the line is out of data.
- `plan_ending`: an active line whose plan ends within a day and has no renewal waiting.
- `plan_ended`: the line expired. Only within a day of the end, so lines that expired long before
  this was deployed are not texted all at once.

Every text fits one SMS of plain characters (bss_lines/domain/customer_sms.py). Times are shown in
West Africa Time, which has no daylight saving, so a fixed UTC+1 is exact.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.bss_lines.domain.customer_sms import SmsKind, check_text
from app.bss_lines.domain.state_machine import LineState
from app.bss_money.domain.allowance import Bucket
from app.bss_money.domain.plans import OnExhaustion

WAT = timezone(timedelta(hours=1), "WAT")
LOW_SHARE = 0.2  # warn at a fifth of the data left
ENDING_WINDOW = timedelta(days=1)  # warn when the plan ends within a day
ENDED_WINDOW = timedelta(days=1)  # tell an expired line only within a day of the end

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class DataWarning:
    kind: SmsKind
    dedupe_key: str
    text: str


def amount(data_bytes: int) -> str:
    """Bytes as the plans show them (decimal): 1.5GB, 300MB, under 1MB."""
    if data_bytes >= 1_000_000_000:
        return f"{data_bytes / 1_000_000_000:.1f}GB"
    if data_bytes >= 1_000_000:
        return f"{data_bytes // 1_000_000}MB"
    return "under 1MB"


def when(moment: datetime) -> str:
    """A UTC time as a customer reads it in Nigeria: 13 Dec at 14:05."""
    local = moment.astimezone(WAT)
    return f"{local.day} {_MONTHS[local.month - 1]} at {local:%H:%M}"


def warnings_for(
    line_id: int,
    state: LineState,
    on_exhaustion: OnExhaustion,
    buckets: Iterable[Bucket],
    now: datetime,
) -> list[DataWarning]:
    if now.tzinfo is None or now.utcoffset() != timedelta(0):
        raise ValueError("now must be timezone-aware UTC")
    held = list(buckets)
    if not held:
        return []
    current = [b for b in held if b.is_valid_at(now)]

    if state is LineState.EXPIRED:
        ended = max(b.valid_to for b in held)
        if now - ended > ENDED_WINDOW:
            return []
        return [
            DataWarning(
                SmsKind.PLAN_ENDED,
                f"plan_ended:{line_id}:{int(ended.timestamp())}",
                check_text(
                    "Ratelplus: your plan has ended. Calls and texts still work. "
                    "Text MENU to 555 to renew and browse again."
                ),
            )
        ]

    if not current:
        return []
    remaining = sum(b.remaining_bytes for b in current)
    total = sum(b.data_bytes_total for b in current)
    newest_current = max(b.bucket_id for b in current)

    if state is LineState.OUT_OF_DATA:
        if on_exhaustion is OnExhaustion.SLOW:
            text = (
                "Ratelplus: your data is finished, so browsing is now slow. "
                "Text MENU to 555 to buy a bundle for full speed."
            )
        else:
            text = (
                "Ratelplus: your data is finished. Calls and texts still work. "
                "Text MENU to 555 to buy a bundle."
            )
        return [
            DataWarning(
                SmsKind.DATA_FINISHED,
                f"data_finished:{line_id}:{newest_current}",
                check_text(text),
            )
        ]

    if state is not LineState.ACTIVE:
        return []
    due: list[DataWarning] = []
    if 0 < remaining <= total * LOW_SHARE:
        due.append(
            DataWarning(
                SmsKind.DATA_LOW,
                f"data_low:{line_id}:{newest_current}",
                check_text(
                    f"Ratelplus: you have {amount(remaining)} of data left. "
                    "Text MENU to 555 to buy more before it runs out."
                ),
            )
        )
    ends = max(b.valid_to for b in current)
    renewal_waiting = any(b.valid_from > now for b in held)
    if remaining > 0 and ends - now <= ENDING_WINDOW and not renewal_waiting:
        due.append(
            DataWarning(
                SmsKind.PLAN_ENDING,
                f"plan_ending:{line_id}:{int(ends.timestamp())}",
                check_text(
                    f"Ratelplus: your plan ends on {when(ends)}. "
                    "Text MENU to 555 to renew and keep browsing."
                ),
            )
        )
    return due
