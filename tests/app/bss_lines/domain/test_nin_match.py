"""The NIN check's comparison of what staff typed with NIMC's record. Synthetic names only."""

from __future__ import annotations

from datetime import date

import pytest

from app.bss_lines.domain.nin_match import (
    DESCRIPTIONS,
    NimcIdentity,
    Outcome,
    is_nin,
    match,
    read_date,
)

DOB = date(1990, 2, 1)


def nimc(first: str = "Test", last: str = "Person", middle: str = "", dob: str = "1990-02-01"):  # type: ignore[no-untyped-def]
    return NimcIdentity(first_name=first, middle_name=middle, last_name=last, date_of_birth=dob)


@pytest.mark.parametrize(
    ("id_type", "id_number", "expected"),
    [
        ("NIN", "00000000000", True),
        ("NIN", "0000000000", False),
        ("NIN", "000000000000", False),
        ("NIN", "0000000000a", False),
        ("PASSPORT", "00000000000", False),
    ],
)
def test_only_an_11_digit_nin_is_checked(id_type: str, id_number: str, expected: bool) -> None:
    assert is_nin(id_type, id_number) is expected


@pytest.mark.parametrize("text", ["1990-02-01", "1990/02/01", "01-02-1990", "01/02/1990"])
def test_both_date_orders_are_read(text: str) -> None:
    assert read_date(text) == DOB


@pytest.mark.parametrize("text", ["", "1990-13-01", "31-02-1990", "Feb 1 1990", "90-02-01"])
def test_anything_else_is_unreadable(text: str) -> None:
    assert read_date(text) is None


@pytest.mark.parametrize(
    "typed",
    ["Test Person", "PERSON Test", "Test Middle Person", "  test,  person "],
)
def test_order_case_punctuation_and_extra_names_still_match(typed: str) -> None:
    assert match(typed, DOB, nimc()) is Outcome.MATCHED


def test_accents_are_ignored() -> None:
    assert match("Tést Persón", DOB, nimc()) is Outcome.MATCHED


def test_the_nimc_middle_name_is_not_required() -> None:
    assert match("Test Person", DOB, nimc(middle="Other")) is Outcome.MATCHED


def test_a_missing_surname_is_a_name_mismatch() -> None:
    assert match("Test", DOB, nimc()) is Outcome.NAME_MISMATCH


def test_a_different_date_is_a_dob_mismatch() -> None:
    assert match("Test Person", date(1990, 1, 2), nimc()) is Outcome.DOB_MISMATCH


def test_both_wrong() -> None:
    assert match("Other Name", date(1991, 2, 1), nimc()) is Outcome.NAME_AND_DOB_MISMATCH


def test_empty_nimc_names_never_match() -> None:
    assert match("Test Person", DOB, nimc(first="", last="")) is Outcome.NAME_MISMATCH


def test_an_unreadable_nimc_date_never_verifies() -> None:
    assert match("Test Person", DOB, nimc(dob="")) is Outcome.DOB_UNREADABLE


def test_every_outcome_has_a_history_text_without_digits() -> None:
    # Outcomes that never reach BIA (no_dob, not_a_nin, too_soon) are not written to the history.
    assert set(DESCRIPTIONS) >= set(Outcome) - {Outcome.NO_DOB, Outcome.NOT_A_NIN, Outcome.TOO_SOON}
    assert not any(ch.isdigit() for text in DESCRIPTIONS.values() for ch in text)
