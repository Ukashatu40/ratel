"""OPay Nigeria Express Checkout. Only the backend uses the LTE merchant credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.bss_money.domain.payments import (
    Checkout,
    GatewayError,
    Outcome,
    Verification,
    WebhookEvent,
)
from app.config import Settings


def configured_opay(settings: Settings) -> OPayGateway | None:
    mode = settings.lte_opay_mode
    if mode == "off":
        return None
    if not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::8443)?", settings.lte_pay_origin):
        raise ValueError("LTE checkout requires an HTTPS origin")
    if (
        mode == "live"
        and settings.lte_pay_origin.removesuffix(":8443") != "https://pay.ratelplus.net.ng"
    ):
        raise ValueError("Unexpected LTE production return address")
    if (mode == "live") != (settings.ratel_env == "production"):
        raise ValueError("LTE OPay environment mismatch")
    keys = (
        settings.lte_opay_merchant_id,
        settings.lte_opay_public_key,
        settings.lte_opay_private_key,
    )
    merchant, public, private = (k.get_secret_value().strip() if k else "" for k in keys)
    if any(k in ("", "CHANGE_ME") for k in (merchant, public, private)):
        raise ValueError("Missing LTE OPay configuration")
    return OPayGateway(merchant, public, private, live=mode == "live")


class OPayGateway:
    def __init__(
        self,
        merchant: str,
        public: str,
        private: str,
        *,
        live: bool = False,
        client: httpx.Client | None = None,
    ) -> None:
        self.name = "opay" if live else "opay_test"
        self._merchant = merchant
        self._public = public
        self._private = private.encode()
        host = "liveapi" if live else "testapi"
        self._cashier = "cashier" if live else "sandboxcashier"
        self._client = client or httpx.Client(
            base_url=f"https://{host}.opaycheckout.com",
            timeout=8,
            follow_redirects=False,
            trust_env=False,
        )

    def _call(self, path: str, body: dict[str, Any], *, public: bool = False) -> dict[str, Any]:
        raw = json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        token = self._public if public else hmac.new(self._private, raw, hashlib.sha512).hexdigest()
        try:
            response = self._client.post(
                "/api/v1/international/" + path,
                content=raw,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + token,
                    "MerchantId": self._merchant,
                },
            )
            response.raise_for_status()
            doc = response.json()
        except (httpx.HTTPError, ValueError):
            raise GatewayError("OPay unavailable") from None
        if path == "cashier/status" and isinstance(doc, dict) and doc.get("code") == "02006":
            # No order after an uncertain create. Keep reconciling until the expiry window.
            return {"status": "PENDING", "reference": body["reference"]}
        if not isinstance(doc, dict) or doc.get("code") != "00000":
            raise GatewayError("OPay did not confirm the request")
        result = doc.get("data")
        if (
            not isinstance(result, dict)
            or result.get("reference") != body["reference"]
            or str(result.get("merchantId", self._merchant)) != self._merchant
        ):
            raise GatewayError("OPay order mismatch")
        return result

    def initialize(
        self, *, amount_kobo: int, reference: str, email: str, callback_url: str
    ) -> Checkout:
        return self.create(amount_kobo, reference, callback_url, "checkout", None)

    def create(
        self, kobo: int, reference: str, origin: str, method: str, bank: str | None
    ) -> Checkout:
        body: dict[str, Any] = {
            "amount": {"total": kobo, "currency": "NGN"},
            "country": "NG",
            "reference": reference,
            "expireAt": 30,
            # OPay sends server notifications to standard HTTPS even on a shared IP.
            "callbackUrl": origin.removesuffix(":8443") + "/v1/pay/webhooks/opay",
            "product": {"name": "Ratelplus LTE", "description": "Ratelplus prepaid recharge"},
        }
        if method == "checkout":
            body.update(returnUrl=origin + "/", cancelUrl=origin + "/", evokeOpay=False)
            result = self._call("cashier/create", body, public=True)
            url = result.get("cashierUrl")
            if not isinstance(url, str) or len(url) > 500 or "\\" in url or not url.isascii():
                raise GatewayError("Invalid checkout address")
            try:
                parts = urlsplit(url)
            except ValueError:
                raise GatewayError("Invalid checkout address") from None
            if parts.scheme != "https" or parts.netloc != self._cashier + ".opaycheckout.com":
                raise GatewayError("Unexpected OPay checkout host")
            return Checkout(url)
        body["payMethod"] = "BankTransfer" if method == "transfer" else "BankUssd"
        if method == "ussd":
            body["bankCode"] = bank
        result = self._call("payment/create", body)
        action = result.get("nextAction")
        if result.get("amount") != body["amount"] or not isinstance(action, dict):
            raise GatewayError("Missing payment instructions")
        if method == "transfer" and action.get("actionType") == "TRANSFER_ACCOUNT":
            account = str(action.get("transferAccountNumber"))
            name = action.get("transferBankName")
            until = str(action.get("expiredTimestamp"))
            if (
                re.fullmatch("[0-9]{10}", account)
                and isinstance(name, str)
                and 0 < len(name) <= 100
                and re.fullmatch("[0-9]{10}", until)
            ):
                return Checkout("", {"bank": name, "account": account, "expires": int(until)})
        if method == "ussd" and action.get("actionType") == "SHOW_USSD":
            code = str(action.get("ussd"))
            if re.fullmatch(r"\*[0-9*]{2,60}#", code):
                return Checkout("", {"ussd": code})
        raise GatewayError("Invalid payment instructions")

    def verify(self, reference: str) -> Verification:
        result = self._call("cashier/status", {"country": "NG", "reference": reference})
        status = result.get("status")
        if status in ("FAIL", "CLOSE") or result.get("isVoided") or result.get("refunded"):
            return Verification(Outcome.FAILED, 0, "NGN", None)
        if status != "SUCCESS":
            return Verification(Outcome.PENDING, 0, "NGN", None)
        amount = result.get("amount")
        txn = result.get("orderNo")
        if (
            not isinstance(amount, dict)
            or type(amount.get("total")) is not int
            or not isinstance(txn, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", txn)
        ):
            raise GatewayError("Incomplete payment confirmation")
        return Verification(Outcome.SUCCESS, amount["total"], str(amount.get("currency")), txn)

    @staticmethod
    def _payload(raw: bytes) -> tuple[dict[str, Any], str]:
        if len(raw) > 16384:
            return {}, ""
        try:
            doc = json.loads(raw)
        except (ValueError, RecursionError):
            return {}, ""
        if not isinstance(doc, dict) or doc.get("type") != "transaction-status":
            return {}, ""
        payload, sig = doc.get("payload"), doc.get("sha512")
        if not isinstance(payload, dict) or not isinstance(sig, str):
            return {}, ""
        return payload, sig

    def signature_valid(self, raw_body: bytes, signature: str) -> bool:
        # OPay puts the signature inside the envelope and signs a fixed field order.
        p, sig = self._payload(raw_body)
        if type(p.get("refunded")) is not bool or not re.fullmatch("[0-9a-fA-F]{128}", sig):
            return False
        fields = ("amount", "currency", "reference", "status", "timestamp", "transactionId")
        if any(type(p.get(key)) not in (str, int) for key in fields):
            return False
        values = [str(p[key]) for key in fields] + [str(p.get("token") or "")]
        if any('"' in v or "\\" in v or "\n" in v for v in values):
            return False
        amount, currency, ref, status, stamp, txn, token = values
        flag = "t" if p["refunded"] else "f"
        message = (
            f'{{Amount:"{amount}",Currency:"{currency}",Reference:"{ref}",Refunded:{flag},'
            f'Status:"{status}",Timestamp:"{stamp}",Token:"{token}",TransactionID:"{txn}"}}'
        )
        expected = hmac.new(self._private, message.encode(), hashlib.sha3_512).hexdigest()
        return hmac.compare_digest(sig.lower(), expected)

    def parse_event(self, raw_body: bytes) -> WebhookEvent | None:
        p, _ = self._payload(raw_body)
        ref = p.get("reference")
        if (
            p.get("refunded") is False
            and isinstance(ref, str)
            and re.fullmatch("rp[a-f0-9]{40}", ref)
        ):
            return WebhookEvent(ref)
        return None
