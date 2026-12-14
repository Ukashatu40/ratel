"""The NCC monthly KYC report (decided 2026-12-14): its rows, from what RatelBSS holds.

One row per NIN of a verified customer whose NIN matched NIMC (through BIA) in the month, and who
has been given a number. A NIN with several numbers has them in one cell. Pure: the query is in
repositories/ncc_report.py, the file in domain/xlsx.py. Times are shown in WAT (Africa/Lagos).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone

WAT = timezone(timedelta(hours=1), "WAT")  # Nigeria keeps no daylight saving

COLUMNS = (
    "S/NO",
    "RATEL NUMBER",
    "NIN",
    "VERIFICATION STATUS",
    "NIMC FIRST NAME",
    "NIMC LAST NAME",
    "NIMC MIDDLE NAME",
    "GENDER",
    "DATE OF BIRTH",
    "STATE OF ORIGIN",
    "LGA",
    "CONTACT PHONE NUMBER",
    "ADDRESS",
    "REGISTRATION STATUS",
    "REGISTRATION MODE",
    "VERIFIED AT",
    "COMPLETED AT",
)


@dataclass(frozen=True, repr=False)  # personal data: never in a repr
class KycSubject:
    nin: str
    numbers: tuple[str, ...]  # MSISDNs (234...), lines not terminated, oldest line first
    first_name: str
    last_name: str
    middle_name: str
    gender: str
    date_of_birth: date
    state_of_origin: str | None
    lga: str | None
    contact_phone: str
    address: str
    verified_at: datetime  # when the NIN matched NIMC
    completed_at: datetime | None  # the customer's first line activation


def month_bounds(month: str) -> tuple[datetime, datetime]:
    """`YYYY-MM` as [start, end) in UTC, the month being counted in WAT."""
    year, mon = (int(part) for part in month.split("-"))
    start = datetime(year, mon, 1, tzinfo=WAT)
    end = datetime(year + (mon == 12), mon % 12 + 1, 1, tzinfo=WAT)
    return start.astimezone(UTC), end.astimezone(UTC)


def local_number(msisdn: str) -> str:
    """2342064730000 -> 02064730000, as Nigerian numbers are written."""
    return "0" + msisdn[3:] if msisdn.startswith("234") and len(msisdn) > 3 else msisdn


def _when(at: datetime | None) -> str:
    return "" if at is None else at.astimezone(WAT).strftime("%Y-%m-%d %H:%M:%S")


def rows(subjects: list[KycSubject]) -> list[list[str]]:
    """The report's rows, header first. One per NIN, oldest verification first."""
    by_nin: dict[str, KycSubject] = {}
    numbers: dict[str, list[str]] = {}
    for s in sorted(subjects, key=lambda s: s.verified_at):
        by_nin.setdefault(s.nin, s)  # a NIN on two customer records: the first verified one
        bucket = numbers.setdefault(s.nin, [])
        bucket.extend(n for n in s.numbers if n not in bucket)
    out: list[list[str]] = [list(COLUMNS)]
    for i, (nin, s) in enumerate(by_nin.items(), start=1):
        completed = min(
            (x.completed_at for x in subjects if x.nin == nin and x.completed_at is not None),
            default=None,
        )
        out.append(
            [
                str(i),
                ", ".join(local_number(n) for n in numbers[nin]),
                nin,
                "Match",
                s.first_name,
                s.last_name,
                s.middle_name,
                s.gender,
                s.date_of_birth.isoformat(),
                s.state_of_origin or "",
                s.lga or "",
                s.contact_phone,
                s.address,
                "Completed" if completed is not None else "Pending",
                "Agent",
                _when(s.verified_at),
                _when(completed),
            ]
        )
    return out
