"""Does the identity NIMC holds for a NIN match the customer registered in RatelDesk?

Pure: no I/O. Decided by the project lead on 2026-12-14: a customer is verified automatically
when the NIN check (through BIA) matches on **name and date of birth**.

- Name: NIMC's first name and surname must both be among the words of the name typed in RatelDesk,
  ignoring case, word order, accents and punctuation. A middle name may be typed or left out.
- Date of birth: the same calendar date. BIA sends it as 10 characters; both `YYYY-MM-DD` and
  `DD-MM-YYYY` (with `-` or `/`) are read. A date in any other form is not compared: the outcome
  says so and the customer stays pending, so an unread date can never verify anyone.

Nothing here keeps or logs what NIMC returned. The outcome names only which part did not match.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class Outcome(StrEnum):
    MATCHED = "matched"
    NAME_MISMATCH = "name_mismatch"
    DOB_MISMATCH = "dob_mismatch"
    NAME_AND_DOB_MISMATCH = "name_and_dob_mismatch"
    DOB_UNREADABLE = "dob_unreadable"  # NIMC's date of birth came in a form we do not read
    NOT_FOUND = "not_found"  # BIA found no record for the NIN
    NO_DOB = "no_dob"  # the customer has no date of birth recorded: BIA is not asked
    NOT_A_NIN = "not_a_nin"  # the ID is not an 11-digit NIN: BIA is not asked
    PROVIDER_ERROR = "provider_error"  # BIA refused or could not be reached
    TOO_SOON = "too_soon"  # checked moments ago: not asked again (each check is paid)


# What a customer sees in the history, without any personal data.
DESCRIPTIONS = {
    Outcome.MATCHED: "NIN matched NIMC record (name and date of birth) via BIA",
    Outcome.NAME_MISMATCH: "NIN check via BIA: name does not match NIMC record",
    Outcome.DOB_MISMATCH: "NIN check via BIA: date of birth does not match NIMC record",
    Outcome.NAME_AND_DOB_MISMATCH: "NIN check via BIA: name and date of birth do not match",
    Outcome.DOB_UNREADABLE: "NIN check via BIA: NIMC date of birth could not be read",
    Outcome.NOT_FOUND: "NIN check via BIA: no NIMC record found for this NIN",
    Outcome.PROVIDER_ERROR: "NIN check via BIA failed (BIA refused or could not be reached)",
}


@dataclass(frozen=True, repr=False)  # no personal data in a repr, should one reach a log
class NimcIdentity:
    """NIMC's record for a NIN, as BIA returned it.

    The match uses the names and the date of birth. The whole record is kept only when it matches
    the customer (`customer_nimc_record`, for the NCC monthly KYC report, decided 2026-12-14); a
    record that does not match may be a stranger's (a mistyped NIN) and is dropped after the check.
    """

    first_name: str
    middle_name: str
    last_name: str
    date_of_birth: str  # as BIA sent it
    gender: str = ""
    phone: str = ""
    address: str = ""
    photo: str = ""  # base64 image, about 21 KB


def is_nin(id_type: str, id_number: str) -> bool:
    return id_type.strip().upper() == "NIN" and re.fullmatch(r"\d{11}", id_number) is not None


def words(name: str) -> set[str]:
    """Lower-case words of a name, accents and punctuation removed."""
    plain = unicodedata.normalize("NFKD", name)
    plain = "".join(c for c in plain if not unicodedata.combining(c)).lower()
    return {w for w in re.split(r"[^a-z]+", plain) if w}


def read_date(value: str) -> date | None:
    """`YYYY-MM-DD` or `DD-MM-YYYY`, with `-` or `/`. None for anything else, or no such day."""
    text = value.strip()
    if m := re.fullmatch(r"(\d{4})[-/](\d{2})[-/](\d{2})", text):
        year, month, day = m.groups()
    elif m := re.fullmatch(r"(\d{2})[-/](\d{2})[-/](\d{4})", text):
        day, month, year = m.groups()
    else:
        return None
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


def match(typed_name: str, typed_dob: date, nimc: NimcIdentity) -> Outcome:
    typed = words(typed_name)
    first, last = words(nimc.first_name), words(nimc.last_name)
    name_ok = bool(first) and bool(last) and first <= typed and last <= typed
    nimc_dob = read_date(nimc.date_of_birth)
    if nimc_dob is None:
        return Outcome.DOB_UNREADABLE
    dob_ok = nimc_dob == typed_dob
    if name_ok and dob_ok:
        return Outcome.MATCHED
    if not name_ok and not dob_ok:
        return Outcome.NAME_AND_DOB_MISMATCH
    return Outcome.NAME_MISMATCH if not name_ok else Outcome.DOB_MISMATCH
