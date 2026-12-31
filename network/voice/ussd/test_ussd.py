#!/usr/bin/env python3
"""Plays a phone (behind the S-CSCF) against ussd_as.py over UDP on localhost.

Starts the service with a fake payments API, runs whole USSD sessions and checks every step.
"""

# ruff: noqa: T201  (a test script run by hand on the voice VM: it prints its report)

import json
import os
import re
import select
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

HERE = os.path.dirname(os.path.abspath(__file__))
KEYFILE = os.path.join(tempfile.mkdtemp(prefix="ussd-test-"), "test.key")
AS = ("127.0.0.1", 15060)
BOUNDARY = "ratelboundary"


class FakePay(BaseHTTPRequestHandler):
    redeems: ClassVar[list] = []  # the bodies of the redeem calls
    calls: ClassVar[list] = []
    plans: ClassVar[list] = []
    balance: ClassVar[dict] = {
        "balance_kobo": 123450,
        "data_bytes_left": 2_500_000_000,
        "data_valid_to": 1795996800,
        "bundles": [
            dict(name="Ratel Week", data_bytes_left=1_000_000_000, valid_to=1795908600),
            dict(name="Ratel Plus", data_bytes_left=1_500_000_000, valid_to=1795996800),
        ],
    }
    offers: ClassVar[list] = [
        {
            "bundle_id": 7,
            "name": "Weekly 3GB",
            "price_kobo": 60000,
            "data_bytes": 3_000_000_000,
            "validity_days": 7,
        },
        {
            "bundle_id": 4,
            "name": "Daily 500MB",
            "price_kobo": 10000,
            "data_bytes": 500_000_000,
            "validity_days": 1,
        },
    ]

    def log_message(self, *a):
        pass

    def _send(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    renewal = dict(  # noqa: RUF012 (shared simulated server state)
        plan_id=6, name="Ratel Week", price_kobo=70000, enabled=False, version=0, can_enable=True
    )

    def do_GET(self):
        FakePay.calls.append(("GET", self.path, self.headers.get("Authorization")))
        if self.path.endswith("/balance?include_renewal=true"):
            return self._send(200, {"renewal": FakePay.renewal})
        if self.path.endswith("/balance?include_bundles=true"):
            return self._send(200, FakePay.balance)
        if self.path in (
            "/v1/pay/bundles?channel=sms&include_plans=true",
            "/v1/pay/bundles?channel=ussd&include_plans=true",
        ):
            return self._send(200, {"bundles": FakePay.offers, "plans": FakePay.plans})
        if self.path == "/v1/pay/airtime":
            return self._send(
                200,
                {
                    "presets_kobo": [10000, 20000, 50000, 100000],
                    "card_min_kobo": 10000,
                    "card_max_kobo": 100000000,
                },
            )
        self._send(404, {})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakePay.calls.append(("POST", self.path, body, self.headers.get("Idempotency-Key")))
        if self.path == "/v1/pay/payments":
            return self._send(
                200,
                {
                    "payment_id": "p1",
                    "status": "pending",
                    "amount_kobo": body["amount_kobo"],
                    "checkout_url": "https://checkout.paystack.com/abc123",
                },
            )
        if self.path.endswith("/balance"):
            if body["version"] != FakePay.renewal["version"]:
                return self._send(409, {})
            FakePay.renewal.update(enabled=body["enabled"], version=body["version"] + 1)
            return self._send(200, FakePay.renewal)
        if self.path.endswith("/purchases"):
            if "plan_id" in body:
                plan = next((p for p in FakePay.plans if p["plan_id"] == body["plan_id"]), None)
                if not plan or body.get("expected_price_kobo") != plan["price_kobo"]:
                    return self._send(409, {"error": {"code": "conflict"}})
                return self._send(
                    200, {"name": plan["name"], "balance_kobo": 40000, "replayed": False}
                )
            if body["bundle_id"] == 7 and body["channel"] == "sms":
                return self._send(
                    409, {"error": {"code": "insufficient_funds", "message": "short"}}
                )
            return self._send(
                200,
                {
                    "name": "Daily 500MB",
                    "price_kobo": 10000,
                    "balance_kobo": 113450,
                    "valid_to": 1795564800,
                    "replayed": False,
                },
            )  # 25 Nov 2026
        if self.path == "/v1/pay/calls/authorize":
            if body["dialled"].endswith("0999"):
                time.sleep(2.5)  # slower than the service waits: it must fall back to 2 minutes
            if "2348000000910" in body["caller"]:
                return self._send(
                    200, {"allowed": False, "max_seconds": 0, "reason": "insufficient_balance"}
                )
            return self._send(200, {"allowed": True, "max_seconds": 300, "reason": "limited"})
        if self.path == "/v1/pay/calls/end":
            return self._send(200, {"ended": True})
        if self.path == "/v1/pay/sms/charge":
            if body["recipient"] == "2348031234567":
                return self._send(
                    200, {"send": False, "reason": "refused_off_net", "charged_kobo": 0}
                )
            if "2348000000911" in body["sender"]:
                return self._send(
                    200, {"send": False, "reason": "refused_balance", "charged_kobo": 0}
                )
            return self._send(200, {"send": True, "reason": "charged", "charged_kobo": 200})
        if self.path == "/v1/pay/vouchers/redeem":
            FakePay.redeems.append(body)
            if body["pin"] == "11111111111111":
                return self._send(400, {})
            if body["pin"] == "9999999999999999":  # a PIN alone whose check digit is wrong
                return self._send(422, {})
            used = body["pin"] == "33333333333333"  # a card this number redeemed before
            return self._send(200, {"amount_kobo": 50000, "balance_kobo": 173450, "replayed": used})
        self._send(404, {})


def parse(data):
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    hdrs = {}
    for ln in lines[1:]:
        n, _, v = ln.partition(":")
        hdrs.setdefault(n.strip().lower(), []).append(v.strip())
    return lines[0], hdrs, body


class Phone:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(5)
        self.port = self.sock.getsockname()[1]
        self.cid = f"test-{time.time_ns()}"
        self.cseq = 1

    def recv(self):
        data, _ = self.sock.recvfrom(65535)
        return parse(data)

    def send(self, text, body=b""):
        msg = text.replace("\n", "\r\n") + f"Content-Length: {len(body)}\r\n\r\n"
        self.sock.sendto(msg.encode() + body, AS)

    def invite(self, code):
        xml = (
            f'<?xml version="1.0" encoding="UTF-8"?><ussd-data><language>en</language>'
            f"<ussd-string>{code}</ussd-string></ussd-data>"
        )
        sdp = (
            "v=0\r\no=- 1 1 IN IP4 10.46.0.11\r\ns=-\r\nc=IN IP4 10.46.0.11\r\n"
            "t=0 0\r\nm=audio 0 RTP/AVP 0\r\n"
        )
        body = (
            f"--{BOUNDARY}\r\nContent-Type: application/sdp\r\n\r\n{sdp}\r\n"
            f"--{BOUNDARY}\r\nContent-Type: application/vnd.3gpp.ussd+xml\r\n"
            f"Content-Disposition: render;handling=optional\r\n\r\n{xml}\r\n--{BOUNDARY}--\r\n"
        ).encode()
        self.send(
            f"INVITE tel:{code};phone-context=eps.ims.mnc002.mcc621.3gppnetwork.org SIP/2.0\n"
            f"Via: SIP/2.0/UDP 127.0.0.1:{self.port};branch=z9hG4bKinv{self.cid}\n"
            f"Via: SIP/2.0/UDP 10.46.0.11:5090;branch=z9hG4bKue1\n"
            "Record-Route: <sip:mo@127.0.0.1:6060;lr>\n"
            "Record-Route: <sip:mo@172.22.0.21;lr>\n"
            f"From: <sip:2348000000901@ims.mnc002.mcc621.3gppnetwork.org>;tag=ue{self.cid}\n"
            "To: <tel:*123%23>\n"
            f"Call-ID: {self.cid}\nCSeq: 1 INVITE\n"
            "Contact: <sip:621000000000901@10.46.0.11:5090>\n"
            "P-Asserted-Identity: <sip:2348000000901@ims.mnc002.mcc621.3gppnetwork.org>\n"
            "Recv-Info: g.3gpp.ussd\n"
            f"Content-Type: multipart/mixed;boundary={BOUNDARY}\n",
            body,
        )

    def ack(self, to):
        self.send(
            f"ACK sip:ussd@127.0.0.1:15060 SIP/2.0\n"
            f"Via: SIP/2.0/UDP 127.0.0.1:{self.port};branch=z9hG4bKack{time.time_ns()}\n"
            f"From: <sip:2348000000901@ims.mnc002.mcc621.3gppnetwork.org>;tag=ue{self.cid}\n"
            f"To: {to}\nCall-ID: {self.cid}\nCSeq: 1 ACK\n"
        )

    def ok_to(self, first, hdrs):
        vias = "".join(f"Via: {v}\n" for v in hdrs["via"])
        self.send(
            f"SIP/2.0 200 OK\n{vias}From: {hdrs['from'][0]}\nTo: {hdrs['to'][0]}\n"
            f"Call-ID: {hdrs['call-id'][0]}\nCSeq: {hdrs['cseq'][0]}\n"
        )

    def info(self, to, text):
        self.cseq += 1
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            f"<ussd-data><ussd-string>{text}</ussd-string></ussd-data>"
        )
        self.send(
            f"INFO sip:ussd@127.0.0.1:15060 SIP/2.0\n"
            f"Via: SIP/2.0/UDP 127.0.0.1:{self.port};branch=z9hG4bKinfo{time.time_ns()}\n"
            f"From: <sip:2348000000901@ims.mnc002.mcc621.3gppnetwork.org>;tag=ue{self.cid}\n"
            f"To: {to}\nCall-ID: {self.cid}\nCSeq: {self.cseq} INFO\n"
            "Info-Package: g.3gpp.ussd\nContent-Type: application/vnd.3gpp.ussd+xml\n",
            xml.encode(),
        )

    def expect(self, want_first):
        while True:
            first, hdrs, body = self.recv()
            if first.startswith(want_first):
                return first, hdrs, body
            print(f"   (skipping {first})")


def text_of(body):
    m = re.search(rb"<ussd-string>(.*?)</ussd-string>", body, re.S)
    return m.group(1).decode() if m else None


def session(code, answers, ignore_first_ok=False):
    p = Phone()
    p.invite(code)
    first, hdrs, body = p.expect("SIP/2.0 200")
    assert "g.3gpp.ussd" in hdrs.get("recv-info", [""])[0], "200 OK without Recv-Info"
    assert b"m=audio 0" in body, "SDP answer must reject media with port 0"
    assert hdrs["record-route"] == ["<sip:mo@127.0.0.1:6060;lr>", "<sip:mo@172.22.0.21;lr>"], hdrs[
        "record-route"
    ]
    to = hdrs["to"][0]
    if ignore_first_ok:  # do not ACK: the service must send the 200 OK again
        first, hdrs, body = p.expect("SIP/2.0 200")
        print("   200 OK retransmitted as required")
    p.ack(to)
    texts = []
    for ans in [*answers, None]:
        first, hdrs, body = p.recv()
        method = first.split()[0]
        assert method in ("INFO", "BYE"), first
        assert first.split()[1] == "sip:621000000000901@10.46.0.11:5090", (
            "Request-URI must be the phone's Contact"
        )
        assert hdrs["route"] == ["<sip:mo@127.0.0.1:6060;lr>", "<sip:mo@172.22.0.21;lr>"], hdrs.get(
            "route"
        )
        assert "application/vnd.3gpp.ussd+xml" in hdrs["content-type"][0]
        if method == "INFO":
            assert hdrs["info-package"][0] == "g.3gpp.ussd"
        texts.append((method, text_of(body)))
        p.ok_to(first, hdrs)
        if method == "BYE":
            break
        p.info(to, ans)
        p.expect("SIP/2.0 200")  # the service's 200 OK to our INFO
    return texts


# Settings of the service itself. A shell that loaded ussd.env must not change what a test sees.
SERVICE_SETTINGS = ("RATEL_PAY_", "USSD_", "SMS_", "SSL_CERT_")


def run(env_extra):
    inherited = {k: v for k, v in os.environ.items() if not k.startswith(SERVICE_SETTINGS)}
    env = {
        **inherited,
        "USSD_PUBLIC_IP": "127.0.0.1",
        "USSD_PORT": "15060",
        "USSD_BIND_IP": "127.0.0.1",
        "USSD_LOG_LEVEL": "INFO",
        **env_extra,
    }
    proc = subprocess.Popen(  # noqa: S603  (our own ussd_as.py, started for the test)
        [sys.executable, "-I", os.path.join(HERE, "ussd_as.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    # On a CPU-limited test server the first UDP request can arrive before bind().
    # Wait for the relevant listener, keeping the actual call and SMS timeouts intact.
    marker = b"listening on tcp " if env.get("SMS_PORT") else b"listening on udp "
    deadline = time.monotonic() + 10
    startup = b""
    while select.select([proc.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
        chunk = os.read(proc.stdout.fileno(), 4096)
        if not chunk:
            break
        startup += chunk
        if marker in startup:
            return proc
    proc.kill()
    proc.communicate()
    raise RuntimeError(f"Test service failed to start: {startup.decode(errors='replace')}")


class FakeSmsc(BaseHTTPRequestHandler):
    """Plays the SMSC's HTTP entry point: records every answer the 555 service queues."""

    sent: ClassVar[list] = []

    def log_message(self, *a):
        pass

    def do_GET(self):
        from urllib.parse import parse_qs, urlparse

        q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
        # the real SMSC decodes the answer from the hex parameter ({s.decode.hexa})
        q["text"] = bytes.fromhex(q.pop("hex", "")).decode()
        FakeSmsc.sent.append(q)
        self.send_response(200)
        self.send_header("Content-Length", "2")
        self.end_headers()
        self.wfile.write(b"OK")


def sms_get(path):
    """One request to the 555 service as the SMSC would make it; returns the HTTP status."""
    import http.client

    c = http.client.HTTPConnection("127.0.0.1", 18647, timeout=5)
    c.request("GET", path)
    status = c.getresponse().status
    c.close()
    return status


def http_get(path):
    """One GET to the service's HTTP port; returns (status, body text)."""
    import http.client

    c = http.client.HTTPConnection("127.0.0.1", 18647, timeout=10)
    c.request("GET", path)
    resp = c.getresponse()
    out = resp.status, resp.read().decode()
    c.close()
    return out


def prepaid_tests():
    """ADR 0013: the P-CSCF's and the SMSC's questions, relayed to bss-app (here FakePay)."""
    from urllib.parse import urlencode

    failures = 0
    proc = run(
        {
            "RATEL_PAY_URL": "http://127.0.0.1:18080",
            "SMS_PORT": "18647",
            "SMS_SMSC_URL": "http://127.0.0.1:17090",
            "SMS_ALLOWED": "127.0.0.1",
            "CALL_ALLOWED": "127.0.0.1",
        }
    )
    smsc = HTTPServer(("127.0.0.1", 17090), FakeSmsc)
    threading.Thread(target=smsc.serve_forever, daemon=True).start()
    caller = "sip:+2348000000905@ims.example"

    def authorize(call_id, who, dialled):
        q = urlencode({"call_id": call_id, "caller": who, "dialled": dialled})
        return http_get("/call/authorize?" + q)

    def charge(mid, sender, to):
        return http_get("/sms/charge?" + urlencode({"id": mid, "from": sender, "to": to}))

    try:
        before = len(FakeSmsc.sent)
        cases = [
            (
                "a call is limited",
                authorize("c1@10.46.0.2", caller, "tel:+2348000000906"),
                (200, "300"),
            ),
            (
                "a call is refused",
                authorize("c2", "sip:+2348000000910@ims.example", "tel:+2348000000906"),
                (402, "insufficient_balance"),
            ),
            (
                "bss-app too slow: 2 minutes",
                authorize("c3", caller, "tel:+2348000000999"),
                (200, "120"),
            ),
            ("a bad call id", authorize("has space", caller, "tel:1"), (400, "bad request")),
            ("a call end", http_get("/call/end?call_id=c1%4010.46.0.2&seconds=61"), (200, "ok")),
            ("a bad call end", http_get("/call/end?call_id=c1&seconds=-1"), (400, "bad request")),
            (
                "a text is charged",
                charge("m1", "+2348000000905", "2348000000906"),
                (200, "charged"),
            ),
            (
                "a text off-net",
                charge("m2", "+2348000000905", "2348031234567"),
                (402, "refused_off_net"),
            ),
            (
                "a text without airtime",
                charge("m3", "2348000000911", "2348000000906"),
                (402, "refused_balance"),
            ),
        ]
        for name, got, want in cases:
            ok = got == want
            print(f"   {'ok ' if ok else 'FAIL'} {name} -> {got} (want {want})")
            failures += not ok
        time.sleep(1)
        ends = [c for c in FakePay.calls if c[1] == "/v1/pay/calls/end"]
        ok = ends and ends[-1][2] == {"call_id": "c1@10.46.0.2", "seconds": 61}
        print(f"   {'ok ' if ok else 'FAIL'} the call end reached bss-app -> {ends[-1:]}")
        failures += not ok
        told = FakeSmsc.sent[before:]
        want_told = [
            ("2348000000905", "texts to other networks are not available yet"),
            ("2348000000911", "your airtime is too low"),
        ]
        ok = sorted((t["to"], t["msisdn"]) for t in told) == sorted(
            (n, "555") for n, _ in want_told
        ) and all(any(w in t["text"] and t["to"] == n for t in told) for n, w in want_told)
        ok = ok and all(len(t["text"]) <= 160 for t in told)
        print(f"   {'ok ' if ok else 'FAIL'} refused senders are told why, from 555 -> {told}")
        failures += not ok
        got = http_get("/call/authorize?call_id=x&caller=a&dialled=b")
        print(
            f"   {'ok ' if got[0] == 200 else 'FAIL'} the P-CSCF's path from its address -> {got}"
        )
        failures += got[0] != 200
    finally:
        smsc.shutdown()
        smsc.server_close()
        proc.terminate()
        out = proc.communicate()[0]
        print("".join("   | " + ln + "\n" for ln in out.splitlines()[-6:]))
        if "Traceback" in out:
            failures += 1
            print("FAIL: the service logged a traceback")
        if re.search(r"234[0-9]{10}", out):
            failures += 1
            print("FAIL: a full phone number reached the log")
    # The call paths only from the P-CSCF's address, the text paths only from the SMSC's.
    proc = run(
        {
            "RATEL_PAY_URL": "http://127.0.0.1:18080",
            "SMS_PORT": "18647",
            "SMS_ALLOWED": "127.0.0.1",
            "CALL_ALLOWED": "172.22.0.21",
        }
    )
    try:
        got = http_get("/call/authorize?call_id=x&caller=a&dialled=b")[0]
        print(f"   {'ok ' if got == 403 else 'FAIL'} a call question not from the P-CSCF -> {got}")
        failures += got != 403
    finally:
        proc.terminate()
        proc.communicate()
    return failures


def sms_case(msisdn, text):
    before = len(FakeSmsc.sent)
    status = sms_get(f"/sms?from={msisdn}&hex={text.encode().hex()}")
    for _ in range(50):
        if len(FakeSmsc.sent) > before:
            return status, FakeSmsc.sent[-1]
        time.sleep(0.1)
    return status, None


def bundle_balances(me):
    original = FakePay.balance
    before = len(FakePay.calls)
    try:
        # A single aggregate expiry from an older server would be misleading.
        FakePay.balance = {k: v for k, v in original.items() if k != "bundles"}
        assert sms_case(me, "BAL")[1]["text"] == "Airtime N1,234.50. Total data 2.5GB"
        FakePay.balance = dict(original, bundles=[], data_bytes_left=0, data_valid_to=None)
        assert "No data bundle" in sms_case(me, "1")[1]["text"]
        rows = [
            dict(name=f"Test {n} " + "x" * 40, data_bytes_left=500_000_000, valid_to=1795996800)
            for n in range(1, 10)
        ]
        FakePay.balance = dict(original, bundles=rows, data_bytes_left=4_500_000_000)
        sms = []
        for page in range(1, 10):
            status, sent = sms_case(me, f" BaLaNcE  {page} ")
            text = sent["text"]
            assert status == 200 and text.isascii() and len(text) <= 160
            sms.append(text)
            if not text.endswith("for more"):
                break
            assert f"Send BAL {page + 1} for more" in text
        assert "No more" in sms_case(me, "BAL 99")[1]["text"]
        screens = session("*123#", ["1"] + ["9"] * 9)[1:]
        assert screens[-1][0] == "BYE" and len(screens) > 1
        assert all(len(text) <= 182 for _, text in screens)
        for pages in (sms, [text for _, text in screens]):
            combined = " ".join(pages)
            assert re.findall(r"Test (\d+) ", combined) == [str(i) for i in range(1, 10)]
            assert combined.count("500MB expires 30 Nov 01:00 WAT") == 9
        assert all(call[0] == "GET" for call in FakePay.calls[before:])
        print("   ok  balance pages, no data, old billing, no purchases")
    finally:
        FakePay.balance = original


def sms_listing_tests(me):
    """Reading the menu and all pages must never buy anything."""
    before = len(FakePay.calls)
    original = FakePay.offers
    try:
        # One offer on sale. No reference to a second bundle, even in the help text.
        weekly = dict(original[0], name="Weekly 2GB", data_bytes=2_000_000_000, price_kobo=100_000)
        FakePay.offers = [weekly]
        status, sent = sms_case(me, "bUnDLeS")
        assert status == 200 and sent["text"] == (
            "To buy data with airtime, reply with a code. \r\n\r\n"
            "BUNDLE 1 - 2GB for 7 days, N1,000."
        )
        # Long names should not push the purchase code or the price out of one SMS.
        FakePay.offers = [
            dict(weekly, name="x" * 80, bundle_id=i, price_kobo=i * 100_000)
            for i in range(6, 0, -1)
        ]
        codes = []
        for page, command in enumerate(("DATA", " mOrE   2 ", "MORE 3"), 1):
            status, sent = sms_case(me, command)
            reply = sent["text"]
            assert status == 200 and len(reply) <= 160 and reply.isascii()
            assert not reply.endswith("...")
            assert reply.endswith(f"More? Send MORE {page + 1}.") == (page < 3)
            codes.extend(re.findall(r"BUNDLE (\d+) - 2GB for 7 days, N(\d+),000\.", reply))
        assert codes == [(str(i), str(i)) for i in range(1, 7)]
        for command in ("MORE 0", "MORE 4"):
            status, sent = sms_case(me, command)
            assert status == 200 and sent["text"].startswith("No such page.")
        assert all(call[0] == "GET" for call in FakePay.calls[before:])
        print("   ok  one and six offers, complete pages, no purchase while browsing")
        return 0
    except (AssertionError, TypeError, KeyError):
        print("   FAIL SMS bundle listing or unexpected purchase")
        return 1
    finally:
        FakePay.offers = original


def plan_tests(me):
    """Go through the real SMS and USSD listeners with overlapping IDs and multiple pages."""
    before = len(FakePay.calls)
    old = FakePay.offers
    amounts = [
        (1, 1, 200),
        (3, 7, 700),
        (3, 30, 1000),
        (5, 30, 1250),
        (10, 30, 2400),
        (15, 30, 3500),
        (30, 30, 6000),
        (75, 30, 12000),
        (1000, 30, 25000),
    ]
    FakePay.plans = [
        dict(
            plan_id=n,
            name=f"Plan {n}",
            data_bytes=gb * 10**9,
            price_kobo=price * 100,
            validity_days=days,
        )
        for n, (gb, days, price) in enumerate(amounts, 5)
    ]
    FakePay.offers = []

    def reply(text, who=me):
        status, sent = sms_case(who, text)
        assert status == 200 and sent and sent["to"] == who
        answer = sent["text"]
        assert len(answer) <= 160 and answer.isascii() and not answer.endswith("...")
        return answer

    def orders():
        return [c for c in FakePay.calls[before:] if c[0] == "POST"]

    def code():
        match = re.search(r"YES ([0-9]{6})", reply("pLaN 6"))
        assert match
        return match[1]

    try:
        page = reply("bundles")
        assert reply("pLaNs") == page
        rows = []
        for i in range(1, 11):
            rows.extend(int(n) for n in re.findall(r"PLAN ([0-9]+) -", page))
            if "Send MORE" not in page:
                break
            assert page.endswith(f"MORE {i + 1}.")
            page = reply(f"more {i + 1}")
        assert rows == list(range(5, 14))
        assert "No bundle" in reply("BUNDLE 6")
        assert "unavailable" in reply("PLAN 4")
        assert "No matching" in reply("YES")
        first = code()
        assert "No matching" in reply("YES " + first, "2348000000905")
        assert "cancelled" in reply("no")
        assert "No matching" in reply("YES " + first)
        assert not orders()
        second = code()
        confirmation = "yEs " + second
        assert reply(confirmation).startswith("Plan 6 is active")
        assert "No matching" in reply(confirmation)
        assert len(orders()) == 1 and orders()[0][2] == {
            "channel": "sms",
            "plan_id": 6,
            "expected_price_kobo": 70000,
            "auto_renew": False,
        }
        assert "1TB" in reply("PLAN 13")
        FakePay.plans[-1]["price_kobo"] += 1
        pending = reply("PLAN 13")
        FakePay.plans[-1]["price_kobo"] -= 1
        assert "declined" in reply("YES " + re.search(r"YES ([0-9]{6})", pending)[1])
        FakePay.offers = old
        assert "PLAN asks first. BUNDLE buys now." in reply("plans")
        assert "Daily 500MB is active" in reply("BUNDLE 1")
        assert orders()[-1][2] == {"bundle_id": 4, "channel": "sms"}
        FakePay.offers = []
        # Session indexes refer to the displayed page. 9 and 0 navigate without charging.
        n = len(orders())
        pages = session("*123#", ["3", "9", "0", "2", "0"])
        assert pages[-1][1] == "Purchase cancelled. No charge." and len(orders()) == n
        assert "3GB, 7 days, N700" in pages[1][1] and pages[1] == pages[3]
        pages = session("*123#", ["3", "9", "9", "3", "1"])
        assert all(len(t) <= 182 for _, t in pages)
        assert "1TB, 30 days, N25,000" in pages[-2][1] and "Confirm" in pages[-2][1]
        assert pages[-1][1].startswith("Plan 13 is active")
        assert len(orders()) == n + 1 and orders()[-1][2] == {
            "channel": "ussd",
            "plan_id": 13,
            "expected_price_kobo": 2500000,
            "auto_renew": False,
        }
        assert "OFF" in reply("sTaTuS")
        on = re.search(r"ON (\d{6})", reply("renew  On"))[1]
        assert "No matching" in reply("YES " + on)
        assert "ON." in reply("on " + on)
        assert "ON." in session("*123#", ["5", "0"])[1][1]
        assert "OFF." in session("*123#", ["5", "1"])[-1][1]
        assert "ON." in session("*123#", ["5", "2", "1"])[-1][1]
        pending = code()
        assert "OFF." in reply("sToP")
        assert "No matching" in reply("AUTO " + pending)
        assert "ON." in reply("auto " + code()) and orders()[-1][2]["auto_renew"]
        assert "ON." in session("*123#", ["3", "2", "2"])[-1][1] and orders()[-1][2]["auto_renew"]
        print(
            "   ok  nine plans, SMS confirmation, replay, prices, USSD navigation and cancellation"
        )
        return 0
    finally:
        FakePay.plans = []
        FakePay.offers = old


def sms_tests():
    failures = 0
    smsc = HTTPServer(("127.0.0.1", 17090), FakeSmsc)
    threading.Thread(target=smsc.serve_forever, daemon=True).start()
    proc = run(
        {
            "RATEL_PAY_URL": "http://127.0.0.1:18080",
            "RATEL_PAY_KEY_FILE": KEYFILE,
            "SMS_PORT": "18647",
            "SMS_SMSC_URL": "http://127.0.0.1:17090",
            "SMS_ALLOWED": "127.0.0.1",
        }
    )
    me = "2348000000902"
    menu = [
        "Ratelplus 555",
        "BAL - Balance",
        "BUY 500 - Top up",
        "PLANS - Buy data",
        "CARD PIN - Recharge",
        "Auto-renewal",
        "STATUS / STOP / RENEW ON",
    ]

    def complete_menu(answer):
        return answer == " \r\n\r\n".join(menu) and answer.replace("\r\n", "") == " ".join(menu)

    cases = [
        ("menu", complete_menu),
        ("MENU", complete_menu),
        (" \tMeNu\r\n", complete_menu),
        ("hElP", complete_menu),
        (
            "bAl",
            lambda a: (
                a == "Airtime N1,234.50. Total data 2.5GB \r\n\r\n"
                "Ratel Week 1GB expires 29 Nov 00:30 WAT \r\n\r\n"
                "Ratel Plus 1.5GB expires 30 Nov 01:00 WAT"
            ),
        ),
        ("bUy   500", lambda a: a == "Pay N500 at https://checkout.paystack.com/abc123"),
        ("BUY 20", lambda a: a.startswith("The amount must be between")),
        (
            "bundles",
            lambda a: (
                a == "To buy data with airtime, reply with a code. \r\n\r\n"
                "BUNDLE 1 - 500MB for 1 day, N100. \r\n\r\n"
                "BUNDLE 2 - 3GB for 7 days, N600."
            ),
        ),
        ("bUnDlE  1", lambda a: a == "Daily 500MB is active until 25 Nov. Airtime left N1,134.50"),
        ("BUNDLE 2", lambda a: a.startswith("Not enough airtime")),
        ("BUNDLE 9", lambda a: a.startswith("No bundle with that number")),
        (
            "CARD 1234 5678 9012 3456 7890 2222 2222 2222 22",
            lambda a: a.startswith("Recharge of N500.00 successful"),
        ),
        ("*12345678901234567890*11111111111111#", lambda a: a == "This card cannot be used."),
        # ADR 0015: the 16 digit PIN alone, with or without the word CARD, spaces or not
        ("cArD 1234 5678 9012 3452", lambda a: a.startswith("Recharge of N500.00 successful")),
        ("1234567890123452", lambda a: a.startswith("Recharge of N500.00 successful")),
        ("card 9999 9999 9999 9999", lambda a: a.startswith("That PIN does not look right")),
        ("card 123", lambda a: "16-digit PIN" in a and a.endswith("send just the PIN.")),
        ("hello there & more = 100%", lambda a: "Reply MENU" in a and "BAL" in a),
    ]
    try:
        failures += sms_listing_tests(me)
        failures += plan_tests(me)
        for text, check in cases:
            status, sent = sms_case(me, text)
            ok = (
                status == 200
                and sent is not None
                and sent.get("msisdn") == "555"
                and sent.get("to") == me
                and check(sent.get("text", ""))
                and len(sent["text"]) <= 160
                and sent["text"].isascii()
                and not sent["text"].endswith("...")
            )
            print(f"   {'ok ' if ok else 'FAIL'} {text!r} -> {sent and sent.get('text')!r}")
            failures += not ok
        bundle_balances(me)
        alone = [r for r in FakePay.redeems if r.get("pin") == "1234567890123452"]
        ok = len(alone) == 2 and all("card_number" not in r for r in alone)
        print(f"   {'ok ' if ok else 'FAIL'} a PIN alone is sent without a card number")
        failures += not ok
        for path, want in [
            ("/sms?from=999&hex=6869", 400),
            ("/sms?from=" + me + "&hex=zz", 400),
            ("/other", 404),
        ]:
            got = sms_get(path)
            print(f"   {'ok ' if got == want else 'FAIL'} {path} -> {got} (want {want})")
            failures += got != want
    finally:
        proc.terminate()
        out = proc.communicate()[0]
        print("".join("   | " + ln + "\n" for ln in out.splitlines()[-6:]))
        if "Traceback" in out:
            failures += 1
            print("FAIL: the service logged a traceback")
        if "1234567890" in out or "22222222" in out:
            failures += 1
            print("FAIL: a card number or PIN reached the log")
        if re.search(r"234[0-9]{10}", out):
            failures += 1
            print("FAIL: a full phone number reached the log")
    print("== --send-sms (one SMS from 555, as the welcome sender uses it)")
    env = {k: v for k, v in os.environ.items() if not k.startswith(SERVICE_SETTINGS)}
    env["SMS_SMSC_URL"] = "http://127.0.0.1:17090"
    here = os.path.dirname(os.path.abspath(__file__))
    cli = [sys.executable, "-I", os.path.join(here, "ussd_as.py"), "--send-sms"]
    welcome = "Welcome to Ratelplus! Your number is 08000000903."
    before = len(FakeSmsc.sent)
    done = subprocess.run(  # noqa: S603  (our own ussd_as.py, started for the test)
        [*cli, "2348000000903"], input=welcome, env=env, capture_output=True, text=True, timeout=20
    )
    got = FakeSmsc.sent[before:]
    ok = done.returncode == 0 and got == [{"msisdn": "555", "to": "2348000000903", "text": welcome}]
    ok = ok and "2348000000903" not in done.stdout + done.stderr  # only the last four in the log
    print(f"   {'ok ' if ok else 'FAIL'} sends one SMS from 555 -> exit {done.returncode}, {got}")
    failures += not ok
    for args, text in [
        (["0800000903"], welcome),
        (["2348000000903"], ""),
        (["2348000000903"], "x" * 161),
        ([], welcome),
    ]:
        done = subprocess.run(  # noqa: S603  (our own ussd_as.py, started for the test)
            cli + args, input=text, env=env, capture_output=True, text=True, timeout=20
        )
        ok = done.returncode == 2 and len(FakeSmsc.sent) == before + 1
        print(
            f"   {'ok ' if ok else 'FAIL'} refuses {args or 'no number'} / {len(text)} chars"
            f" -> exit {done.returncode}"
        )
        failures += not ok
    smsc.shutdown()
    smsc.server_close()
    proc = run(
        {
            "SMS_PORT": "18647",
            "SMS_SMSC_URL": "http://127.0.0.1:17090",
            "SMS_ALLOWED": "172.22.0.33",
        }
    )
    try:
        got = sms_get(f"/sms?from={me}&hex=6869")
        print(
            f"   {'ok ' if got == 403 else 'FAIL'} request from a non-SMSC address"
            f" -> {got} (want 403)"
        )
        failures += got != 403
    finally:
        proc.terminate()
        proc.communicate()
    return failures


def main():
    httpd = HTTPServer(("127.0.0.1", 18080), FakePay)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    keyfile = KEYFILE
    open(keyfile, "w").write("test-key")

    failures = 0
    print("== without the payments API")
    proc = run({})
    try:
        t = session("*123#", ["1"], ignore_first_ok=True)
        print("  ", t)
        assert t[0] == (
            "INFO",
            "Ratelplus\n1. My balance\n2. Buy airtime\n3. Buy data\n4. Recharge card"
            "\n5. Manage auto-renewal",
        )
        assert t[1][0] == "BYE" and "not available yet" in t[1][1]
    except AssertionError as e:
        failures += 1
        print("FAIL", e)
    finally:
        proc.terminate()
        print("".join("   | " + ln + "\n" for ln in proc.communicate()[0].splitlines()[-6:]))

    print("== with the payments API")
    proc = run({"RATEL_PAY_URL": "http://127.0.0.1:18080", "RATEL_PAY_KEY_FILE": keyfile})
    cases = [
        (
            "*123#",
            ["1"],
            "Airtime N1,234.50. Total data 2.5GB\n"
            "Ratel Week 1GB expires 29 Nov 00:30 WAT\n"
            "Ratel Plus 1.5GB expires 30 Nov 01:00 WAT",
        ),
        ("*123#", ["2", "3"], "Pay N500 at https://checkout.paystack.com/abc123"),
        ("*123#", ["3", "1", "1"], "Daily 500MB is active until 25 Nov. Airtime left N1,134.50"),
        (
            "*123#",
            ["4", "12345678901234567890*22222222222222"],
            "Recharge of N500.00 successful. New balance N1,734.50",
        ),
        ("*123*12345678901234567890*11111111111111#", [], "This card cannot be used."),
        (
            "*123*12345678901234567890*33333333333333#",
            [],
            "This card was already used on your number. Nothing more was added. Balance N1,734.50",
        ),
        ("*123#", ["9"], "Invalid choice. Dial *123# to start again."),
        ("*999#", [], "Unknown service code. Dial *123# for the Ratelplus menu."),
    ]
    try:
        for code, answers, want in cases:
            try:
                t = session(code, answers)
                got = t[-1]
                ok = got == ("BYE", want)
                print(f"   {'ok ' if ok else 'FAIL'} {code} {answers} -> {got[1]!r}")
                if not ok:
                    failures += 1
            except Exception as e:
                failures += 1
                print("   FAIL", code, answers, repr(e))
        auth = {c[2] for c in FakePay.calls if c[0] == "GET"}
        assert auth == {"Bearer test-key"}, auth
        pays = [c for c in FakePay.calls if c[1] == "/v1/pay/payments"]
        assert (
            pays and pays[0][2] == {"msisdn": "2348000000901", "amount_kobo": 50000} and pays[0][3]
        ), pays
        print("   payments API called with the key, the caller's number and an Idempotency-Key")
    except AssertionError as e:
        failures += 1
        print("FAIL", e)
    finally:
        proc.terminate()
        out = proc.communicate()[0]
        print("".join("   | " + ln + "\n" for ln in out.splitlines()[-8:]))
        if "Traceback" in out:
            failures += 1
            print("FAIL: the service logged a traceback")
        if re.search(r"234[0-9]{10}", out):
            failures += 1
            print("FAIL: a full phone number reached the log")
    print("== SMS short number 555")
    failures += sms_tests()
    print("== prepaid calls and texts (ADR 0013)")
    failures += prepaid_tests()
    httpd.shutdown()
    print("ALL PASSED" if failures == 0 else f"{failures} FAILED")
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
