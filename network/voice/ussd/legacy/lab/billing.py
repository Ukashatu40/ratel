"""Real RatelPay behind a private TLS proxy, fresh PostgreSQL and a local RatelLink fixture."""

# ruff: noqa: S603 (fixed system programs in the disconnected lab namespace)

import json
import logging
import os
import re
import secrets
import ssl
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import uvicorn
from legacy_555 import PrivateApi
from pydantic import SecretStr
from sqlalchemy import select

from app.bss_lines.models.lines import Bundle, Line, Plan, Sim
from app.bss_money.domain.entries import EntryKind, new_posting
from app.bss_money.domain.pins import hash_pin, pin_lookup
from app.bss_money.domain.vouchers import new_card_number, new_single_pin
from app.bss_money.models.allowance import AllowanceBucket
from app.bss_money.models.ledger import LedgerEntry
from app.bss_money.repositories.ports import NewVoucher
from app.bss_money.repositories.sql import SqlLedgerRepository, SqlVoucherRepository
from app.bss_money.services.vouchers import set_batch_state
from app.config import Settings
from app.main import create_app
from tests.app.bss_money.rating_data import seed_line
from tests.app.bss_money.vouchers_data import PATH


class Billing(PrivateApi):
    def __init__(self):
        super().__init__("https://127.0.0.1:45443", secrets.token_hex(24))
        logging.disable(logging.CRITICAL)
        pg = os.environ["DATABASE_URL"]
        if (
            not re.fullmatch(
                r"postgresql\+psycopg:///postgres\?host=/tmp/ratel-legacy555\.\w+/trial\.\w+&port=56483",
                pg,
            )
            or str(Path.cwd()) not in pg
        ):
            raise RuntimeError("isolated cluster required")
        lookup = secrets.token_hex(32)
        key = secrets.token_hex(32)
        self.restores = []
        self.lookups = []
        self.provisioned = False
        billing = self
        restores = self.restores
        lookups = self.lookups

        class LabLink(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                assert self.headers["Authorization"] == "Bearer " + key
                assert self.path == "/v1/lines/999700000000001"
                lookups.append(self.path)
                self.send_response(200)
                self.end_headers()
                if billing.provisioned:
                    self.wfile.write(b'{"status":"provisioned","msisdn":null}')
                else:
                    self.wfile.write(b'{"status":"active","msisdn":"2348000000001"}')

            def do_POST(self):
                assert self.headers["Authorization"] == "Bearer " + key
                assert self.path == "/v1/lines/999700000000001/activate"
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert body["msisdn"] == "2348000000001" and self.headers["Idempotency-Key"]
                assert body["voice"] is True and body["speed_dl_mbps"] == 10
                restores.append("full")
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"{}")

        self.server = HTTPServer(("127.0.0.1", 0), LabLink)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain("trial.crt", "trial.key")
        self.server.socket = tls.wrap_socket(self.server.socket, server_side=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        url = f"https://127.0.0.1:{self.server.server_port}"
        self.link = PrivateApi(url, key)
        self.app = create_app(
            Settings(
                ratel_link_base_url=url,
                ratel_link_api_key=SecretStr(key),
                database_url=SecretStr(pg),
                pay_api_key=SecretStr(self.key),
                voucher_pin_key=SecretStr(lookup),
            )
        )
        self.web = uvicorn.Server(
            uvicorn.Config(
                self.app,
                host="127.0.0.1",
                port=45443,
                access_log=False,
                log_config=None,
            )
        )
        self.thread = threading.Thread(target=self.web.run, daemon=True)
        self.thread.start()
        for _ in range(80):
            if self.web.started:
                break
            time.sleep(0.05)
        assert self.web.started
        self.start_relay()
        self.pin = new_single_pin()
        with self.app.state.session_factory.begin() as s:
            seed_line(s, 1, state="expired")
            first = s.get_one(Line, 1)
            first.imsi = "999700000000001"
            s.get_one(Sim, first.iccid).imsi = first.imsi
            s.add(
                Plan(
                    name="Ratel Lite",
                    price_kobo=100_000,
                    validity_days=30,
                    data_bytes=3_000_000_000,
                    speed_ul_mbps=5,
                    speed_dl_mbps=10,
                    channels="desk,sms,ussd",
                    on_exhaustion="stop",
                    state="on_sale",
                )
            )
            s.add(
                Bundle(
                    name="500 MB",
                    price_kobo=10_000,
                    validity_days=1,
                    data_bytes=500_000_000,
                    channels="sms",
                    state="on_sale",
                )
            )
            SqlLedgerRepository(s).append(
                new_posting(1, 50_000, EntryKind.TOP_UP, "synthetic-opening")
            )
            vouchers = SqlVoucherRepository(s)
            vouchers.add_all(
                [
                    NewVoucher(
                        new_card_number(),
                        hash_pin(self.pin),
                        100_000,
                        "trial",
                        None,
                        pin_lookup(self.pin, lookup.encode()),
                    )
                ]
            )
            for step in PATH:
                set_batch_state(vouchers, "trial", step)

    def start_relay(self):
        root = Path.cwd()
        config = (Path(__file__).resolve().parents[1] / "relay.conf.in").read_text()
        for name, value in {
            "CORE": "127.0.0.1",
            "ROOT": str(root),
            "LINK_HOST": "127.0.0.1",
            "LINK": f"127.0.0.1:{self.server.server_port}",
            "PAY": "127.0.0.1:45443",
            "PAY_KEY": str(root / "pay.secret"),
        }.items():
            config = config.replace(f"@{name}@", value)
        for name, token in [("lookup", self.link.key), ("pay", self.key)]:
            Path(name + ".secret").write_text(f'proxy_set_header Authorization "Bearer {token}";\n')
        Path("link.crt").write_bytes(Path("trial.crt").read_bytes())
        key = secrets.token_hex(32)
        hashed = subprocess.check_output(
            ["/usr/bin/openssl", "passwd", "-6", "-stdin"], input=key + "\n", text=True
        )
        Path("bridge.htpasswd").write_text("legacy555:" + hashed)
        Path("nginx.conf").write_text(
            f"daemon off; pid {root}/relay.pid; error_log {root}/relay.log; events {{}} "
            f"http {{ access_log off; client_body_temp_path {root}/body; "
            f"proxy_temp_path {root}/proxy; fastcgi_temp_path {root}/fcgi; "
            f"scgi_temp_path {root}/scgi; uwsgi_temp_path {root}/uwsgi; "
            f"server {{ listen 127.0.0.1:45444 ssl; ssl_certificate {root}/trial.crt; "
            f"ssl_certificate_key {root}/trial.key; " + config + "\n} }\n"
        )
        self.relay = subprocess.Popen(
            [
                "/usr/sbin/nginx",
                "-p",
                str(root),
                "-e",
                str(root / "relay.log"),
                "-c",
                str(root / "nginx.conf"),
            ],
            stderr=subprocess.DEVNULL,
        )
        self.base = "https://127.0.0.1:45444/_legacy555"
        self.key = key
        self.link = PrivateApi(self.base, key)
        for _ in range(50):
            time.sleep(0.1)
            assert self.relay.poll() is None
            if self._call("GET", "/v1/pay/bundles")[0] == 200:
                break
        else:
            raise AssertionError("relay unavailable")
        assert PrivateApi(self.base, "invalid")._call("GET", "/v1/pay/bundles")[0] == 401
        assert self._call("POST", "/v1/lines/999700000000001")[0] == 405
        for path in (
            "/v1/pay/calls/authorize",
            "/v1/pay/customer-sms",
            "/v1/lines/999700000000001/activate",
        ):
            assert self._call("POST", path)[0] == 404
        assert not self.restores and not self.lookups

    def close(self):
        self.relay.terminate()
        self.relay.wait(3)
        self.web.should_exit = True
        self.thread.join(3)
        self.server.shutdown()
        self.server.server_close()

    def check(self, expected, transactions, data):
        with self.app.state.session_factory() as s:
            postings = s.scalars(select(LedgerEntry).order_by(LedgerEntry.entry_id)).all()
            # Each tax-inclusive sale produces two linked postings.
            amounts = []
            for i, row in enumerate(postings):
                if row.kind == "vat":
                    assert postings[i - 1].kind == "purchase"
                    assert postings[i - 1].reference == row.reference
                    assert row.amount_kobo == {-93023: -6977, -9302: -698}[amounts[-1]]
                    amounts[-1] += row.amount_kobo
                else:
                    amounts.append(row.amount_kobo)
            assert amounts == transactions
            assert len({p.reference for p in postings if p.kind == "purchase"}) == len(amounts) - 2
            assert SqlLedgerRepository(s).balance(1) == expected
            assert sum(b.data_bytes_total for b in s.scalars(select(AllowanceBucket))) == data
            line = s.get_one(Line, 1)
            assert line.renewal_price_kobo is None
            if data:
                assert self.restores == ["full"]
                assert line.state == "active" and line.plan_id == 2
