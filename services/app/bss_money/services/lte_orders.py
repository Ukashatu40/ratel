"""An LTE order is bound to a line, a quoted product and one OPay payment method."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import datetime

from app.bss_lines.domain.state_machine import LineState
from app.bss_money.domain.purchase import OfferKind
from app.bss_money.repositories.ports import PaymentRepositories, StoredPayment
from app.bss_money.services.purchase import buy_offer


class UnavailableOrder(Exception):
    """The number or product is no longer eligible. Do not substitute airtime."""


def quote(
    repo: PaymentRepositories,
    line_id: int,
    kind: str,
    offer_id: int | None,
    kobo: int,
    method: str,
    bank: str | None,
) -> dict[str, object]:
    if repo.purchase is None:
        raise UnavailableOrder
    purchases = repo.purchase.purchases
    line = purchases.lock_line(line_id)
    if line is None or line.state not in (
        LineState.ACTIVE,
        LineState.OUT_OF_DATA,
        LineState.EXPIRED,
    ):
        raise UnavailableOrder
    order: dict[str, object] = {"kind": kind, "offer_id": offer_id, "method": method, "bank": bank}
    if kind == "airtime" and offer_id is None:
        return order
    if kind == "airtime" or offer_id is None:
        raise UnavailableOrder
    product = purchases.get_offer(OfferKind(kind), offer_id)
    if (
        not product
        or product.price_kobo != kobo
        or "pay" not in product.channels
        or product.data_bytes <= 0
    ):
        raise UnavailableOrder
    order.update(
        data_bytes=product.data_bytes, validity_days=product.validity_days, name=product.name
    )
    return order


def check_order(repo: PaymentRepositories, payment: StoredPayment) -> bool:
    """Lock line before posting. Decline a changed sale, leaving it pending for reconciliation."""
    order = payment.lte_order
    if not order:
        raise UnavailableOrder
    offer_id = order.get("offer_id")
    bank = order.get("bank")
    current = quote(
        repo,
        payment.line_id,
        str(order["kind"]),
        offer_id if isinstance(offer_id, int) else None,
        payment.amount_kobo,
        str(order["method"]),
        bank if isinstance(bank, str) else None,
    )
    if any(order.get(k) != v for k, v in current.items()):
        raise UnavailableOrder
    return current["kind"] != "airtime"


def deliver_data(repo: PaymentRepositories, payment: StoredPayment, now: datetime) -> None:
    # Credit and debit are in the same DB transaction. Only the purchase queues an SMS.
    order = payment.lte_order
    sale = repo.purchase
    if not sale or not order or not isinstance(order["offer_id"], int):
        raise UnavailableOrder
    buy_offer(
        lambda: nullcontext(sale),
        line_id=payment.line_id,
        kind=OfferKind(str(order["kind"])),
        offer_id=order["offer_id"],
        reference=f"lte-pay-{payment.payment_id}",
        now=now,
        vat_rate_bps=repo.vat_rate_bps,
        channel="pay",
        auto_renew=False,
        expected_price_kobo=payment.amount_kobo,
    )
