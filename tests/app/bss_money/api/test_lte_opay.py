"""Synthetic payment proof. The same exercise can run on a disposable migrated Postgres DB."""

import hashlib
import hmac
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.bss_lines.models.lines import CustomerSms, Line, Number, Plan
from app.bss_money.gateways.opay import OPayGateway
from app.bss_money.models.allowance import AllowanceBucket
from app.bss_money.models.ledger import LedgerEntry
from app.bss_money.models.payments import Payment
from app.bss_money.repositories.sql import SqlLedgerRepository
from app.config import Settings
from app.db import Base
from app.main import create_app
from tests.app.bss_money.rating_data import seed_line

PATH = "/v1/pay/lte/orders"
AUTH = {"Authorization": "Bearer qa-pay"}
SECRET = b"simulated-private"
HOOK = "/v1/pay/webhooks/opay"


class Simulated:
    def __init__(self):
        self.orders = {}
        self.status = "SUCCESS"
        self.delta = 0
        self.currency = "NGN"
        self.wrong_ref = False
        self.untrusted = False
        self.bad_txn = False
        self.refunded = False
        self.down = False

    def handle(self, req):
        assert req.headers["MerchantId"] == "qa-lte"
        body = json.loads(req.content)
        assert "234206473" not in str(body)
        assert body["country"] == "NG"
        ref = body["reference"]
        path = req.url.path
        auth = (
            "qa-public"
            if path.endswith("cashier/create")
            else hmac.new(
                SECRET,
                json.dumps(body, separators=(",", ":"), sort_keys=True).encode(),
                hashlib.sha512,
            ).hexdigest()
        )
        assert req.headers["authorization"] == "Bearer " + auth
        data = {"reference": ref}
        if path.endswith("/create"):
            assert ref not in self.orders
            self.orders[ref] = body["amount"]["total"]
            assert body["callbackUrl"] == "https://pay.ratelplus.net.ng" + HOOK
            if "payMethod" not in body:
                assert (
                    body["returnUrl"] == body["cancelUrl"] == "https://pay.ratelplus.net.ng:8443/"
                )
                host = "wrong.invalid" if self.untrusted else "sandboxcashier.opaycheckout.com"
                data["cashierUrl"] = "https://" + host + "/mock"
            else:
                data["amount"] = body["amount"]
                data["nextAction"] = (
                    {
                        "actionType": "TRANSFER_ACCOUNT",
                        "transferAccountNumber": "0000000000",
                        "transferBankName": "QA",
                        "expiredTimestamp": 1999999999,
                    }
                    if body["payMethod"] == "BankTransfer"
                    else {"actionType": "SHOW_USSD", "ussd": "*000*000#"}
                )
        else:
            assert path.endswith("/cashier/status")
            if self.down:
                raise httpx.ConnectError("test outage")
            data.update(
                reference="wrong" if self.wrong_ref else ref,
                orderNo=ref,
                status=self.status,
                amount={"currency": self.currency, "total": self.orders[ref] + self.delta},
                refunded=self.refunded,
            )
        return httpx.Response(200, json={"code": "00000", "data": data})

    def webhook(self, ref):
        amount = str(self.orders[ref])
        text = (
            f'{{Amount:"{amount}",Currency:"NGN",Reference:"{ref}",Refunded:f,'
            'Status:"SUCCESS",Timestamp:"1000",Token:"",TransactionID:"T"}'
        )
        return {
            "type": "transaction-status",
            "sha512": hmac.new(SECRET, text.encode(), hashlib.sha3_512).hexdigest(),
            "payload": dict(
                amount=amount,
                currency="NGN",
                reference=ref,
                refunded=False,
                status="SUCCESS",
                timestamp="1000",
                token="",
                transactionId="T",
            ),
        }


def exercise(url, *, migrate=False):
    app = create_app(
        Settings(
            database_url=url,
            pay_api_key="qa-pay",
            meter_api_key="qa-meter",
            ratel_link_api_key="dummy-qa",
            ratel_env="test",
            lte_opay_mode="sandbox",
            lte_pay_origin="https://pay.ratelplus.net.ng:8443",
            lte_opay_merchant_id="qa-lte",
            lte_opay_public_key="qa-public",
            lte_opay_private_key=SECRET.decode(),
            lte_opay_transfer=True,
            lte_opay_ussd_banks={"001": "Test bank"},
        )
    )
    if not migrate:
        Base.metadata.create_all(app.state.engine)
    provider = Simulated()
    app.state.opay = OPayGateway(
        "qa-lte",
        "qa-public",
        SECRET.decode(),
        client=httpx.Client(
            base_url="https://mock.invalid", transport=httpx.MockTransport(provider.handle)
        ),
    )
    sessions = app.state.session_factory
    wake = []
    original_restore = app.state.restore_line_now

    def restored(line, now):
        wake.append(line)
        return original_restore(line, now)

    app.state.restore_line_now = restored
    expiry = (datetime.now(UTC) + timedelta(days=3)).replace(microsecond=0)
    phones = ["234206473900" + str(n) for n in range(5)]
    lines = []
    with sessions.begin() as s:
        for n, state in enumerate(["active", "expired", "out_of_data", "suspended", "active"]):
            info = seed_line(s, n + 1, state=state, on_exhaustion="stop", auto_renew=True)
            lines.append(info.line_id)
            s.add(Number(msisdn=phones[n], state="in_use"))
            s.flush()
            s.get(Line, info.line_id).msisdn = phones[n]
            if n == 0:
                carried = AllowanceBucket(
                    line_id=info.line_id,
                    source_kind="plan",
                    source_id=info.plan_id,
                    data_bytes_total=3_000_000_000,
                    data_bytes_used=2_000_000_000,
                    valid_from=expiry - timedelta(days=7),
                    valid_to=expiry,
                )
                s.add(carried)
            if n == 4:
                plan_id = info.plan_id
                plan = s.get(Plan, plan_id)
                plan.channels = "pay,sms"
                plan.data_bytes = 3_000_000_000
                plan.price_kobo = 100_000
                plan.name = "QA Plus"
        s.flush()
    with patch("app.main.RatelLinkClient"), TestClient(app, headers=AUTH) as c:

        def blocks():
            return c.get("/v1/data-blocks", headers={"Authorization": "Bearer qa-meter"}).json()[
                "imsis"
            ]

        assert len(blocks()) == 2
        cursor = app.state.gate_changes.cursor()

        def start(n, key, **options):
            body = {"msisdn": phones[n], "kind": "airtime", "amount_kobo": 100_000, **options}
            return c.post(
                PATH, json=body, headers={"Idempotency-Key": "synthetic-order-reference-" + key}
            )

        def webhook(ref):
            return c.post(HOOK, json=provider.webhook(ref))

        data = dict(kind="plan", offer_id=plan_id)
        offers = c.get("/v1/pay/lte/offers").json()["offers"]
        assert len(offers) == 1 and offers[0]["offer_id"] == plan_id
        assert start(0, "wrong", msisdn="2342064700000").status_code == 422
        assert start(3, "barred").status_code == 400
        assert start(0, "nosim", msisdn="2342064730000").status_code == 400
        assert start(0, "cheap", amount_kobo=50000, **data).status_code == 400
        assert start(0, "hidden", kind="plan", offer_id=1).status_code == 400
        assert start(0, "ussd", method="ussd", bank="100").status_code == 400
        assert not provider.orders
        for n, method in enumerate(["checkout", "transfer", "ussd"]):
            options = {**data, "method": method, "bank": "001" if n == 2 else None}
            resp = start(n, str(n), **options)
            assert resp.status_code == 200, resp.text
            receipt = resp.json()
            assert receipt["status"] == "pending"
            if n == 0:
                assert receipt["checkout_url"].startswith("https://sandboxcashier.")
            if n == 1:
                assert receipt["action"]["bank"] == "QA"
            if n == 2:
                assert receipt["action"]["ussd"] == "*000*000#"
            ref = list(provider.orders)[-1]
            assert start(n, str(n), **options).json() == receipt
            assert start(4, str(n), **options).status_code == 409
            bad = provider.webhook(ref)
            bad["payload"]["amount"] = "2"
            assert c.post(HOOK, json=bad).status_code == 401
            provider.status = "PENDING"
            assert webhook(ref).status_code == 200
            assert wake == lines[:n]
            provider.status = "SUCCESS"
            provider.wrong_ref = True
            assert webhook(ref).status_code == 503
            provider.wrong_ref = False
            if n == 1 and migrate:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(webhook, [ref] * 4))
                assert all(response.status_code == 200 for response in results)
            if n == 2:
                with sessions.begin() as s:
                    s.execute(
                        update(Payment)
                        .where(Payment.provider_ref == ref)
                        .values(created_at=datetime.now(UTC) - timedelta(seconds=90))
                    )
                assert c.get(PATH + "/" + receipt["payment_id"]).json()["status"] == "succeeded"
            assert webhook(ref).status_code == 200
            assert webhook(ref).status_code == 200
            status = c.get(PATH + "/" + receipt["payment_id"]).json()
            assert status["status"] == "succeeded" and "checkout_url" not in status
            assert "balance" not in str(status) and phones[n] not in str(status)
            assert wake == lines[: n + 1]
            assert len(blocks()) == 2 - n
            assert cursor != app.state.gate_changes.cursor()
            cursor = app.state.gate_changes.cursor()
            with sessions() as s:
                line = s.get(Line, lines[n])
                assert line.state == "active"
                previous = s.get(AllowanceBucket, carried.bucket_id)
                assert previous.valid_to.replace(tzinfo=UTC) == expiry
                assert previous.data_bytes_total - previous.data_bytes_used == 1_000_000_000
                assert line.plan_id == plan_id and line.renewal_price_kobo is None
                assert SqlLedgerRepository(s).balance(line.line_id) == 0
                assert s.scalar(select(func.count()).select_from(AllowanceBucket)) == n + 2
                assert s.scalar(select(func.count()).select_from(CustomerSms)) == n + 1
        p = start(0, "airtime").json()
        ref = list(provider.orders)[-1]
        provider.down = True
        assert webhook(ref).status_code == 503
        provider.down = False
        assert webhook(ref).status_code == 200 and webhook(ref).status_code == 200
        assert c.get(PATH + "/" + p["payment_id"]).json()["status"] == "succeeded"
        for i, (delta, currency, refunded) in enumerate(
            [(100, "NGN", False), (0, "USD", False), (0, "NGN", True)]
        ):
            provider.delta, provider.currency, provider.refunded = delta, currency, refunded
            failed = start(0, "failure" + str(i)).json()
            assert webhook(list(provider.orders)[-1]).status_code == 200
            assert c.get(PATH + "/" + failed["payment_id"]).json()["status"] == "failed"
        provider.untrusted = True
        assert start(0, "wrong-host").status_code == 202
        assert wake == lines[:3]
        with sessions() as s:
            assert SqlLedgerRepository(s).balance(lines[0]) == 100000
            assert s.scalar(select(func.count()).select_from(CustomerSms)) == 4
            assert s.scalar(select(func.count()).select_from(LedgerEntry)) == 10
        return len(provider.orders)


def test_lte_checkout(tmp_path: Path):
    assert exercise(f"sqlite:///{tmp_path / 'qa.sqlite'}") == 8
