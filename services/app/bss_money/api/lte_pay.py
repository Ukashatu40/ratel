"""Restricted RatelPay endpoints. No subscriber details, balance or generic debit route."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from starlette.concurrency import run_in_threadpool

from app.bss_money.api.dependencies import require_pay_key
from app.bss_money.api.payments import _json, _unavailable
from app.bss_money.domain.payments import GatewayError, LteGateway, new_provider_ref, new_public_id
from app.bss_money.repositories.ports import DuplicateKey, PaymentScope, StoredPayment
from app.bss_money.services import catalogue
from app.bss_money.services.lte_orders import UnavailableOrder, quote
from app.bss_money.services.payments import (
    GatewayUnavailable,
    InvalidSignature,
    get_payment,
    handle_webhook,
)
from common.errors import error_body

router = APIRouter(prefix="/v1/pay", dependencies=[Depends(require_pay_key)])


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid")
    msisdn: str = Field(pattern=r"^234206473[0-9]{4}$")
    kind: Literal["airtime", "plan", "bundle"]
    offer_id: StrictInt | None = Field(default=None, ge=1, le=2147483647)
    amount_kobo: StrictInt = Field(ge=1)
    method: Literal["checkout", "transfer", "ussd"] = "checkout"
    bank: str | None = Field(default=None, pattern=r"^[0-9]{3,6}$")


def _limits(request: Request) -> tuple[int, int]:
    state = request.app.state
    return catalogue.card_limits(
        state.catalogue_scope,
        floor_kobo=state.settings.payment_min_kobo,
        ceiling_kobo=state.settings.payment_max_kobo,
    )


@router.get("/lte/offers")
def offers(request: Request) -> JSONResponse:
    state = request.app.state
    if state.opay is None:
        return _unavailable()
    low, high = _limits(request)
    products = [
        dict(
            kind=p.kind.value,
            offer_id=p.offer_id,
            name=p.name,
            amount_kobo=p.price_kobo,
            data_bytes=p.data_bytes,
            days=p.validity_days,
        )
        for p in catalogue.view(state.catalogue_scope).offers
        if p.state == catalogue.ON_SALE
        and "pay" in p.channels
        and p.data_bytes > 0
        and low <= p.price_kobo <= high
    ]
    return _json(
        200,
        dict(
            offers=products,
            minimum=low,
            maximum=high,
            transfer=state.settings.lte_opay_transfer,
            banks=state.settings.lte_opay_ussd_banks,
        ),
    )


def _view(p: StoredPayment) -> JSONResponse:
    order = p.lte_order or {}
    data: dict[str, object] = dict(
        payment_id=p.public_id, status=p.status, amount_kobo=p.amount_kobo, kind=order.get("kind")
    )
    if p.status == "pending":
        data.update(checkout_url=p.checkout_url, action=order.get("action"))
    return _json(200, data)


@router.post("/lte/orders")
def start(
    request: Request,
    order: Order,
    key: Annotated[str, Header(alias="Idempotency-Key", pattern=r"^[A-Za-z0-9_-]{24,80}$")],
) -> JSONResponse:
    state = request.app.state
    gateway: LteGateway | None = state.opay
    if gateway is None:
        return _unavailable()
    scope: PaymentScope = state.payment_scope
    low, high = _limits(request)
    if (
        not low <= order.amount_kobo <= high
        or (order.method == "transfer" and not state.settings.lte_opay_transfer)
        or (order.method == "ussd" and order.bank not in state.settings.lte_opay_ussd_banks)
        or (order.method != "ussd" and order.bank is not None)
    ):
        return _json(400, error_body("invalid_order", "Choose an available amount and method."))
    key = "lte:" + key
    try:
        with scope() as r:
            line_id = r.lines.line_id_for_msisdn(order.msisdn)
            if line_id is None or not r.save_order:
                raise UnavailableOrder
            terms = quote(
                r, line_id, order.kind, order.offer_id, order.amount_kobo, order.method, order.bank
            )
            old = r.payments.by_idempotency_key(key)
            if old is None:
                try:
                    payment = r.payments.add(
                        public_id=new_public_id(),
                        line_id=line_id,
                        provider=gateway.name,
                        provider_ref=new_provider_ref(),
                        idempotency_key=key,
                        amount_kobo=order.amount_kobo,
                    )
                except DuplicateKey:
                    old = r.payments.by_idempotency_key(key)
                    if old is None:
                        raise
            if old:
                if (
                    old.line_id != line_id
                    or old.provider != gateway.name
                    or old.amount_kobo != order.amount_kobo
                    or any((old.lte_order or {}).get(k) != v for k, v in terms.items())
                ):
                    return _json(409, error_body("conflict", "Order details have changed."))
                return _view(old)
            r.save_order(payment.payment_id, terms)
    except UnavailableOrder:
        return _json(
            400, error_body("payment_refused", "Check the Ratel LTE number and selected offer.")
        )
    try:
        checkout = gateway.create(
            payment.amount_kobo,
            payment.provider_ref,
            state.settings.lte_pay_origin,
            order.method,
            order.bank,
        )
    except GatewayError:
        # No payment instructions have been released. Do not turn an ambiguous timeout
        # into a terminal failure. Reconcile by the committed unique reference.
        return _json(
            202,
            dict(
                payment_id=payment.public_id,
                status="pending",
                kind=order.kind,
                amount_kobo=order.amount_kobo,
            ),
        )
    with scope() as r:
        latest = r.payments.by_reference(payment.provider_ref, lock=True)
        if latest is None or latest.status != "pending":
            return _view(latest) if latest else _unavailable()
        if checkout.action and r.save_order:
            r.save_order(payment.payment_id, {**terms, "action": checkout.action})
        if checkout.url:
            r.payments.set_checkout(payment.payment_id, checkout.url)
        saved = r.payments.by_public_id(payment.public_id)
        assert saved
        return _view(saved)


@router.get("/lte/orders/{payment_id}")
def status(request: Request, payment_id: str) -> JSONResponse:
    scope: PaymentScope = request.app.state.payment_scope
    gateway: LteGateway | None = request.app.state.opay
    if gateway is None:
        return _unavailable()
    if len(payment_id) == 32:
        with scope() as r:
            p = r.payments.by_public_id(payment_id)
        if p and p.provider == gateway.name and p.lte_order:
            get_payment(scope, gateway, payment_id, datetime.now(UTC))
            with scope() as r:
                return _view(r.payments.by_public_id(payment_id) or p)
    return _json(404, error_body("not_found", "Unknown order."))


@router.post("/webhooks/opay")
async def notify(request: Request) -> JSONResponse:
    gateway: LteGateway | None = request.app.state.opay
    if gateway is None:
        return _unavailable()
    try:
        await run_in_threadpool(
            handle_webhook,
            request.app.state.payment_scope,
            gateway,
            raw_body=await request.body(),
            signature="body",
            now=datetime.now(UTC),
        )
    except InvalidSignature:
        return _json(401, error_body("unauthorized", "Invalid signature."))
    except GatewayUnavailable:
        return _unavailable()
    return _json(200, {"received": True})
