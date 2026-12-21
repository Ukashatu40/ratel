"""The SMS after a top-up and after a purchase (decided by the project lead on 2026-12-19).

Pure rules, no I/O. Queued in the same transaction as the ledger entry it reports, with a key that
makes it happen once (`customer_sms.dedupe_key`): `top_up:<ledger entry>`, `purchase:<bucket>`.

    N25,000 added to your Ratelplus line. Balance N25,000. Text MENU to 555.
    Ratel Max 30 is active: 1TB until 18 Jan. Balance N0. Text MENU to 555.

Every text fits one SMS of plain characters (bss_lines/domain/customer_sms.py). An offer name with
other characters, or one too long to fit, is left out ("Your bundle is active"), so a name can never
make the purchase fail. Dates are West Africa Time, which has no daylight saving.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from app.bss_lines.domain.customer_sms import SMS_LIMIT, SmsKind, check_text

WAT = timezone(timedelta(hours=1), "WAT")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


@dataclass(frozen=True)
class MoneySms:
    kind: SmsKind
    dedupe_key: str
    text: str


def naira(kobo: int) -> str:
    """Kobo as an SMS shows money: N25,000 for whole naira, N22.50 otherwise (no naira sign)."""
    sign = "-" if kobo < 0 else ""
    whole, part = divmod(abs(kobo), 100)
    return f"{sign}N{whole:,}" if part == 0 else f"{sign}N{whole:,}.{part:02d}"


def data_text(data_bytes: int) -> str:
    """Bytes as an offer is sold (decimal units): 1TB, 1.5TB, 2GB, 1.5GB, 500MB."""
    for size, unit in ((1_000_000_000_000, "TB"), (1_000_000_000, "GB"), (1_000_000, "MB")):
        if data_bytes >= size:
            value = round(data_bytes / size, 1)
            return f"{value:g}{unit}"
    return f"{max(data_bytes, 0) // 1000}KB"


def day_text(moment: datetime) -> str:
    """A UTC time as the day a customer reads in Nigeria: 18 Jan."""
    if moment.tzinfo is None:
        raise ValueError("moment must be timezone-aware")
    local = moment.astimezone(WAT)
    return f"{local.day} {_MONTHS[local.month - 1]}"


def top_up_sms(*, entry_id: int, amount_kobo: int, balance_kobo: int) -> MoneySms:
    text = (
        f"{naira(amount_kobo)} added to your Ratelplus line. "
        f"Balance {naira(max(balance_kobo, 0))}. Text MENU to 555."
    )
    return MoneySms(SmsKind.TOP_UP, f"top_up:{entry_id}", check_text(text))


def purchase_sms(
    *,
    bucket_id: int,
    offer_name: str,
    is_plan: bool,
    plan_changed: bool = False,
    data_bytes: int,
    valid_to: datetime,
    balance_kobo: int,
) -> MoneySms:
    rest = (
        f" is active: {data_text(data_bytes)} until {day_text(valid_to)}. "
        f"Balance {naira(max(balance_kobo, 0))}. Text MENU to 555."
    )
    name = " ".join(offer_name.split())
    if plan_changed and name:
        name = f"New plan - {name}"
    if (
        not name
        or not name.isascii()
        or not name.isprintable()
        or len(name) + len(rest) > SMS_LIMIT
    ):
        name = "Your plan" if is_plan else "Your bundle"
        if plan_changed:
            name = "Your new plan"
    return MoneySms(SmsKind.PURCHASE, f"purchase:{bucket_id}", check_text(name + rest))
