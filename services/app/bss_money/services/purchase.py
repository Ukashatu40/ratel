"""Buying a plan or a bundle from the wallet (M-16), and renewing a plan when a top-up covers it.

One transaction does all of it, so a purchase is whole or not at all:
- the line is locked (two purchases for one line take turns, so the wallet cannot be overdrawn);
- the wallet is debited by the offer's price, as two ledger entries: the purchase and, on its own,
  the VAT (docs/PRODUCT_RULES.md), both under one reference;
- one allowance bucket is created, valid from now for the offer's validity.

A confirmed phone plan purchase also changes the base plan and records the move. The network
receives a speed change only when necessary. Existing allowances keep their original expiries.
A depleted line is restored using the new plan after commit by the normal rating path.

Idempotent: the same `reference` again changes nothing and returns the first result (`replayed`).
Nothing here logs a name, a phone number or a balance.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from app.bss_lines.domain.state_machine import LineState
from app.bss_money.domain.allowance import bucket_for
from app.bss_money.domain.entries import new_posting
from app.bss_money.domain.money_sms import purchase_sms
from app.bss_money.domain.plans import Bundle, Plan
from app.bss_money.domain.purchase import OfferKind, split_vat
from app.bss_money.repositories.ports import PurchaseRepositories, PurchaseScope
from app.bss_money.services.ledger import post_entry
from common.logging import log_event

log = logging.getLogger("ratel.bss.money.purchase")

# TODO(PRD): which states may buy. A suspended line is a care decision and a terminated one is over.
_CANNOT_BUY = frozenset({LineState.SUSPENDED, LineState.TERMINATED})


class PurchaseError(Exception):
    """A purchase that was refused. Nothing was changed."""


class LineNotFound(PurchaseError):
    pass


class LineCannotBuy(PurchaseError):
    pass


class OfferNotAvailable(PurchaseError):
    pass


class ReferenceReused(PurchaseError):
    """This reference already paid for something else."""


class InsufficientFunds(PurchaseError):
    def __init__(self, shortfall_kobo: int) -> None:
        super().__init__("the wallet does not cover the price")
        self.shortfall_kobo = shortfall_kobo


@dataclass(frozen=True)
class PurchaseResult:
    price_kobo: int
    net_kobo: int
    vat_kobo: int
    balance_kobo: int
    bucket_id: int | None  # None when this was a replay of an earlier purchase
    valid_to: datetime | None
    name: str
    replayed: bool = False


def buy_offer(
    scope: PurchaseScope,
    *,
    line_id: int,
    kind: OfferKind,
    offer_id: int,
    reference: str,
    now: datetime,
    vat_rate_bps: int,
    channel: str | None = None,
    expected_price_kobo: int | None = None,
    auto_renew: bool = False,
    staff_id: int | None = None,
) -> PurchaseResult:
    """Debit the line's wallet for the offer and create its allowance bucket."""
    _require_utc(now)
    with scope() as repositories:
        line = repositories.purchases.lock_line(line_id)
        if line is None:
            raise LineNotFound("no such line")
        if line.state in _CANNOT_BUY:
            raise LineCannotBuy("this line cannot buy in its current state")
        if channel is not None and line.state not in (
            LineState.ACTIVE,
            LineState.OUT_OF_DATA,
            LineState.EXPIRED,
        ):
            raise LineCannotBuy("phone purchases require an activated line")
        offer = _offer(repositories, kind, offer_id)
        if channel is not None and channel not in offer.channels:
            raise OfferNotAvailable("not sold on this channel")
        if expected_price_kobo is not None and expected_price_kobo != offer.price_kobo:
            raise OfferNotAvailable("price changed since confirmation")
        switching = (
            channel in ("sms", "ussd", "pay")
            and isinstance(offer, Plan)
            and offer.plan_id != line.plan.plan_id
        )
        result = _buy_locked(
            repositories,
            line_id,
            kind,
            offer,
            reference,
            now,
            vat_rate_bps,
            respect_call_holds=channel is not None or staff_id is not None,
            switching=switching,
        )
        if isinstance(offer, Plan) and not result.replayed and (channel or staff_id is not None):
            if repositories.apply_plan_sale is None or result.bucket_id is None:
                raise LineCannotBuy("plan preferences unavailable")
            actor = f"selfcare:{channel}" if channel else f"staff:{staff_id}"
            repositories.apply_plan_sale(line_id, offer_id, actor, result.bucket_id, auto_renew)
    if not result.replayed:
        _log_purchase(line_id, kind, offer_id, result)
    return result


def renew_plan_if_covered(
    scope: PurchaseScope, *, line_id: int, now: datetime, vat_rate_bps: int
) -> PurchaseResult | None:
    """Buy the line's own plan again, if it ran out and the wallet covers it. None if not.

    Only for a line that is out of data or expired, has no allowance left or coming, and whose plan
    is still on sale and costs something. Bought at most once per second per line (the reference
    carries the time), and once it is bought the line has allowance, so the next run does nothing.

    The deployment switch only starts the job. Check the agreed price under the same line
    lock as STOP, purchases and call reservations before spending any airtime.
    """
    _require_utc(now)
    with scope() as repositories:
        line = repositories.purchases.lock_line(line_id)
        if line is None or line.state not in (LineState.OUT_OF_DATA, LineState.EXPIRED):
            return None
        if any(
            b.remaining_bytes > 0 and (b.is_valid_at(now) or b.valid_from > now)
            for b in repositories.purchases.buckets(line_id)
        ):
            return None  # allowance is there, or on its way: nothing to buy
        plan = repositories.purchases.get_offer(OfferKind.PLAN, line.plan.plan_id)
        if plan is None or plan.price_kobo <= 0 or line.renewal_price_kobo != plan.price_kobo:
            return None
        balance = repositories.ledger.balance(line_id) or 0
        # Renewals must leave enough for calls that have not settled yet.
        if balance - repositories.purchases.held_kobo(line_id, now) < plan.price_kobo:
            return None
        reference = f"auto-renew-{line_id}-{int(now.timestamp())}"
        result = _buy_locked(
            repositories, line_id, OfferKind.PLAN, plan, reference, now, vat_rate_bps
        )
    if not result.replayed:
        _log_purchase(line_id, OfferKind.PLAN, line.plan.plan_id, result)
    return result


def _offer(repositories: PurchaseRepositories, kind: OfferKind, offer_id: int) -> Plan | Bundle:
    try:
        offer = repositories.purchases.get_offer(kind, offer_id)
    except ValueError:  # a stored row that does not pass the offer's own rules
        raise OfferNotAvailable("this offer cannot be sold") from None
    if offer is None:
        raise OfferNotAvailable("no such offer on sale")
    if offer.price_kobo <= 0:
        # TODO(PRD): free offers. The ledger refuses a zero entry, and a purchase with no entry
        # could not be made idempotent, so they are not sold until the PRD says how.
        raise OfferNotAvailable("free offers cannot be bought yet")
    return offer


def _buy_locked(
    repositories: PurchaseRepositories,
    line_id: int,
    kind: OfferKind,
    offer: Plan | Bundle,
    reference: str,
    now: datetime,
    vat_rate_bps: int,
    *,
    respect_call_holds: bool = False,
    switching: bool = False,
) -> PurchaseResult:
    price = offer.price_kobo
    net, vat = split_vat(price, vat_rate_bps)
    earlier = repositories.ledger.find(line_id, "purchase", reference)
    if earlier is not None:  # the same reference again: the first purchase stands, nothing changes
        earlier_vat = repositories.ledger.find(line_id, "vat", reference)
        net_paid = -earlier.amount_kobo
        vat_paid = 0 if earlier_vat is None else -earlier_vat.amount_kobo
        original = repositories.purchases.receipt_offer(earlier.entry_id)
        offer_id = offer.plan_id if isinstance(offer, Plan) else offer.bundle_id
        # Older entries may predate receipts. Never treat a different same-price offer as a replay.
        if net_paid + vat_paid != price or (original is not None and original != (kind, offer_id)):
            raise ReferenceReused("this reference paid for something else")
        balance_now = repositories.ledger.balance(line_id) or 0
        return PurchaseResult(
            net_paid + vat_paid,
            net_paid,
            vat_paid,
            balance_now,
            None,
            None,
            offer.name,
            replayed=True,
        )
    balance = repositories.ledger.balance(line_id) or 0
    # The line lock also serializes prepaid call authorization and settlement.
    held = repositories.purchases.held_kobo(line_id, now) if respect_call_holds else 0
    available = max(0, balance - held)
    if available < price:
        raise InsufficientFunds(price - available)
    debit = post_entry(repositories.ledger, new_posting(line_id, -net, "purchase", reference))
    if vat > 0:
        post_entry(repositories.ledger, new_posting(line_id, -vat, "vat", reference))
    bucket = bucket_for(offer, 0, now)
    bucket_id = repositories.purchases.add_bucket(
        line_id, bucket, entry_id=debit.entry_id, offer_name=offer.name
    )
    # The customer is told in the same transaction, so the SMS exists exactly when the purchase
    # does. A replay (the same reference) returned above and queues nothing.
    sms = purchase_sms(
        bucket_id=bucket_id,
        offer_name=offer.name,
        is_plan=isinstance(offer, Plan),
        plan_changed=switching,
        data_bytes=bucket.data_bytes_total,
        valid_to=bucket.valid_to,
        balance_kobo=balance - price,
    )
    repositories.sms.add(
        line_id=line_id, kind=sms.kind.value, dedupe_key=sms.dedupe_key, text=sms.text
    )
    return PurchaseResult(price, net, vat, balance - price, bucket_id, bucket.valid_to, offer.name)


def _log_purchase(line_id: int, kind: OfferKind, offer_id: int, result: PurchaseResult) -> None:
    log_event(
        log,
        logging.INFO,
        "purchase.completed",
        line_id=line_id,
        kind=kind.value,
        offer_id=offer_id,
        price_kobo=result.price_kobo,
        vat_kobo=result.vat_kobo,
        bucket_id=result.bucket_id,
    )


def _require_utc(now: datetime) -> None:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (UTC)")
