"""The SMS after a top-up and after a purchase: texts, units, dates and the one-SMS limit."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.bss_lines.domain.customer_sms import SMS_LIMIT, SmsKind
from app.bss_money.domain.money_sms import (
    data_text,
    day_text,
    naira,
    purchase_sms,
    top_up_sms,
)

END = datetime(2027, 1, 18, 7, 9, tzinfo=UTC)


@pytest.mark.parametrize(
    ("kobo", "text"),
    [(2_500_000, "N25,000"), (2_250, "N22.50"), (0, "N0"), (5, "N0.05"), (-150, "-N1.50")],
)
def test_money_is_whole_naira_when_it_can_be(kobo: int, text: str) -> None:
    assert naira(kobo) == text


@pytest.mark.parametrize(
    ("data_bytes", "text"),
    [
        (1_000_000_000_000, "1TB"),
        (1_500_000_000_000, "1.5TB"),
        (2_000_000_000, "2GB"),
        (1_500_000_000, "1.5GB"),
        (500_000_000, "500MB"),
        (20_000_000, "20MB"),
        (5_000, "5KB"),
    ],
)
def test_data_is_shown_in_the_units_offers_are_sold_in(data_bytes: int, text: str) -> None:
    assert data_text(data_bytes) == text


def test_the_day_is_the_day_in_nigeria() -> None:
    assert day_text(END) == "18 Jan"
    assert day_text(datetime(2027, 1, 17, 23, 30, tzinfo=UTC)) == "18 Jan"  # 00:30 WAT
    with pytest.raises(ValueError):
        day_text(datetime(2027, 1, 18))  # noqa: DTZ001  (a naive time is refused)


def test_the_top_up_text_is_the_one_agreed() -> None:
    sms = top_up_sms(entry_id=67, amount_kobo=2_500_000, balance_kobo=2_500_000)
    assert sms.kind is SmsKind.TOP_UP
    assert sms.dedupe_key == "top_up:67"
    assert sms.text == "N25,000 added to your Ratelplus line. Balance N25,000. Text MENU to 555."


def test_the_purchase_text_is_the_one_agreed() -> None:
    sms = purchase_sms(
        bucket_id=23,
        offer_name="Ratel Max 30",
        is_plan=False,
        data_bytes=1_000_000_000_000,
        valid_to=END,
        balance_kobo=0,
    )
    assert sms.kind is SmsKind.PURCHASE
    assert sms.dedupe_key == "purchase:23"
    assert sms.text == "Ratel Max 30 is active: 1TB until 18 Jan. Balance N0. Text MENU to 555."


@pytest.mark.parametrize(
    ("name", "is_plan", "starts"),
    [
        ("Ratel Max 30 ₦", False, "Your bundle is active"),  # not in the SMS alphabet
        ("x" * 120, True, "Your plan is active"),  # too long to fit one SMS
        ("   ", False, "Your bundle is active"),
        ("Night\tOwl  1GB", False, "Night Owl 1GB is active"),  # spaces tidied
    ],
)
def test_a_name_that_cannot_be_sent_is_left_out_never_failing_the_purchase(
    name: str, is_plan: bool, starts: str
) -> None:
    sms = purchase_sms(
        bucket_id=1,
        offer_name=name,
        is_plan=is_plan,
        data_bytes=1_000_000_000,
        valid_to=END,
        balance_kobo=999_999_999_99,
    )
    assert sms.text.startswith(starts)
    assert len(sms.text) <= SMS_LIMIT and sms.text.isascii()


def test_a_negative_balance_is_shown_as_nothing_left() -> None:
    sms = top_up_sms(entry_id=1, amount_kobo=10_000, balance_kobo=-500)
    assert "Balance N0." in sms.text
