"""SMS to customers: kinds, limits and the welcome text (docs/customer-sms.md).

Decided by the project lead on 2026-11-25. Every text fits one SMS in the GSM 7-bit alphabet: 160
characters, ASCII only. The naira sign is written N, because it is not in that alphabet and would
make the phone count 70 characters per SMS.
"""

from __future__ import annotations

import re
from enum import StrEnum

from app.bss_lines.domain.welcome import AIRTIME_KOBO, DATA_GB, VALIDITY_DAYS

SMS_LIMIT = 160
_MSISDN = re.compile(r"^234[0-9]{10}$")


class SmsKind(StrEnum):
    WELCOME = "welcome"  # once per line, after activation
    CALL = "call"  # after each charged call: duration, cost, balance
    DATA_LOW = "data_low"  # a fifth or less of the data left (bss_money/domain/data_warnings.py)
    DATA_FINISHED = "data_finished"  # the data ran out
    PLAN_ENDING = "plan_ending"  # the plan ends within a day
    PLAN_ENDED = "plan_ended"  # the plan ended
    RENEW_LOW = "renew_low"
    RENEW_ENDING = "renew_ending"
    RENEW_SHORT = "renew_short"
    TOP_UP = "top_up"  # money added to the wallet (voucher, payment, manual credit)
    PURCHASE = "purchase"  # a plan or bundle bought (desk, 555, RatelPay, auto-renew)


def national_number(msisdn: str) -> str:
    """2348000000000 as a customer dials it: 08000000000."""
    if not _MSISDN.match(msisdn):
        raise ValueError("not a Nigerian number in 234 form")
    return "0" + msisdn[3:]


def check_text(text: str) -> str:
    """The text if it fits one SMS of plain characters, else ValueError."""
    if not text or len(text) > SMS_LIMIT or not text.isascii():
        raise ValueError("an SMS text must be 1 to 160 plain (ASCII) characters")
    return text


def welcome_text(msisdn: str, *, welcome: bool = False) -> str:
    if welcome:
        return check_text(
            f"Welcome to Ratelplus! {national_number(msisdn)} includes {DATA_GB} GB "
            f"for {VALIDITY_DAYS} days from first connection and N{AIRTIME_KOBO // 100} airtime. "
            "Text MENU to 555 for options."
        )
    return check_text(
        f"Welcome to Ratelplus! Your number is {national_number(msisdn)}. "
        "Text MENU to 555 for balance, bundles and top-up."
    )
