#!/usr/bin/env python3
"""RatelPlus USSD service: USSD over IMS (USSI), 3GPP TS 24.390, user-initiated sessions.

The S-CSCF forwards an INVITE whose Request-URI is a dial string (*123#) to this service. The
session then runs like this:

    phone                    S-CSCF / P-CSCF                  this service
      INVITE *123#  (SDP with port 0, ussd-data)  ------------->  200 OK (SDP with port 0)
      ACK  ---------------------------------------------------->
      <-------------------------------------- INFO (ussd-data: the menu, Info-Package g.3gpp.ussd)
      200 OK  -------------------------------------------------->
      INFO (ussd-data: the user's choice)  ---------------------->  200 OK
      <------------------------------- BYE (ussd-data: the final answer) or INFO (the next menu)
      200 OK  -------------------------------------------------->

Standard library only, so it runs in a plain python image. UDP towards the S-CSCF, with the
retransmissions SIP requires on UDP. One process, one thread, asyncio.

Configuration, from the environment:
    USSD_BIND_IP        address to listen on (default 0.0.0.0)
    USSD_PUBLIC_IP      address written in Via and Contact (required: the container's own IP)
    USSD_PORT           default 5060
    USSD_LOG_LEVEL      default INFO
    RATEL_PAY_URL       base URL of ratel-app's payments API, for example https://bss-app/...
    RATEL_PAY_KEY_FILE  optional file holding the payments API key (never in the environment);
                        not needed through bss-app's nginx, which adds the key on the public paths
    SSL_CERT_FILE       certificates to trust for RATEL_PAY_URL (bss-app's is self-signed)
    SMS_PORT            TCP port for the 555 SMS service (off when unset)
    SMS_SMSC_URL        the SMSC's HTTP entry point (default http://172.22.0.33:7090)
    SMS_ALLOWED         comma-separated addresses allowed to post texts (default 172.22.0.33)
    CALL_ALLOWED        comma-separated addresses allowed to ask about calls (default 172.22.0.21,
                        the P-CSCF)
Without RATEL_PAY_URL the menu still works and answers that the option is not available yet.

On the same HTTP port it relays the prepaid checks (ADR 0013, docs/catalogue.md) to bss-app and
answers in plain text, so the Kamailio configs need no JSON or TLS:
    GET /call/authorize?call_id=&caller=&dialled=   (P-CSCF, at call set-up)
        200 "<max seconds>" (0: no limit) | 402 "<reason>". bss-app not answering: 200 "120".
    GET /call/end?call_id=&seconds=                  (P-CSCF, at hang-up or a failed call) 200 "ok"
    GET /sms/charge?id=&from=&to=                    (SMSC, before queueing a text from a phone)
        200 "<reason>": send it | 402 "<reason>": do not, and the sender gets an SMS from 555
        saying why. bss-app not answering: 200 "unchecked" (the text goes, uncharged).

The same process also serves the SMS short number 555 (SmsService below), because USSD over IMS
only works on some Android phones: iPhones need Apple's carrier bundle and feature phones dial the
code as a call. Text messages reach every phone.

`python -I ussd_as.py --send-sms 234XXXXXXXXXX` (text on standard input) sends one SMS from 555
and exits: 0 when the SMSC took it. The customer SMS sender (customer_sms.py) runs it inside this
container with `docker exec`, because the SMSC takes requests from this address only.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import re
import secrets
import ssl
import string
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from decimal import Decimal
from xml.sax.saxutils import escape

log = logging.getLogger("ussd")

T1 = 0.5  # SIP timer T1 (s)
T2 = 4.0  # SIP timer T2 (s)
TIMEOUT = 32.0  # 64 * T1: give up on a transaction
SESSION_IDLE = 120.0  # a USSD session with no traffic for this long is closed
USSD_MAX = 182  # characters in one USSD string

ALLOW = "INVITE, ACK, BYE, CANCEL, INFO, OPTIONS"
USSD_TYPE = "application/vnd.3gpp.ussd+xml"
COMPACT = {
    "i": "call-id",
    "m": "contact",
    "e": "content-encoding",
    "l": "content-length",
    "c": "content-type",
    "f": "from",
    "s": "subject",
    "k": "supported",
    "t": "to",
    "v": "via",
}


def last_four(msisdn: str | None) -> str:
    """A phone number as the logs show it: the last four digits only (customer data stays out)."""
    digits = "".join(c for c in (msisdn or "") if c.isdigit())
    return "..." + digits[-4:] if len(digits) >= 4 else "unknown"


def masked_code(code: str) -> str:
    """A dialled USSD code with any run of five digits or more hidden (it may carry a card)."""
    return re.sub(r"[0-9]{5,}", lambda m: "*" * len(m.group(0)), code)


def first_word(data: bytes) -> str:
    """The SIP method of a request, or `SIP/2.0` for a response: nothing that names anyone."""
    return data.split(b" ", 1)[0][:16].decode("ascii", "replace")


def token(n: int = 10) -> str:
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


# ---------------------------------------------------------------------------------------------
# SIP message parsing and building
# ---------------------------------------------------------------------------------------------


@dataclass
class Msg:
    first: str
    headers: list[tuple[str, str]]  # (lower-case name, value) in order, one entry per value line
    body: bytes = b""

    @property
    def is_request(self) -> bool:
        return not self.first.startswith("SIP/2.0")

    @property
    def method(self) -> str:
        return self.first.split(" ", 1)[0] if self.is_request else self.cseq_method

    @property
    def ruri(self) -> str:
        return self.first.split(" ")[1]

    @property
    def status(self) -> int:
        return int(self.first.split(" ")[1])

    def get(self, name: str) -> str | None:
        for n, v in self.headers:
            if n == name:
                return v
        return None

    def all(self, name: str) -> list[str]:
        return [v for n, v in self.headers if n == name]

    @property
    def call_id(self) -> str:
        return self.get("call-id") or ""

    @property
    def cseq_num(self) -> int:
        return int((self.get("cseq") or "0 X").split()[0])

    @property
    def cseq_method(self) -> str:
        return (self.get("cseq") or "0 X").split()[1]

    @property
    def branch(self) -> str:
        m = re.search(r";branch=([^;,\s]+)", self.get("via") or "")
        return m.group(1) if m else ""


def split_list(value: str) -> list[str]:
    """Split a comma-separated header value, ignoring commas inside <...> or quotes."""
    out, cur, depth, quoted = [], "", 0, False
    for ch in value:
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "<":
            depth += 1
        elif not quoted and ch == ">":
            depth -= 1
        if ch == "," and depth == 0 and not quoted:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out


MULTI = {"via", "route", "record-route", "contact"}


def parse(data: bytes) -> Msg | None:
    head, sep, body = data.partition(b"\r\n\r\n")
    if not sep:
        return None
    lines = head.decode("utf-8", "replace").split("\r\n")
    headers: list[tuple[str, str]] = []
    for line in lines[1:]:
        if line[:1] in (" ", "\t") and headers:  # folded line
            n, v = headers[-1]
            headers[-1] = (n, v + " " + line.strip())
            continue
        name, _, value = line.partition(":")
        name = name.strip().lower()
        name = COMPACT.get(name, name)
        value = value.strip()
        if name in MULTI:
            headers.extend((name, v) for v in split_list(value))
        else:
            headers.append((name, value))
    msg = Msg(lines[0], headers)
    length = msg.get("content-length")
    msg.body = body[: int(length)] if length is not None and length.isdigit() else body
    return msg


def build(first: str, headers: list[tuple[str, str]], body: bytes = b"") -> bytes:
    lines = [first] + [f"{n}: {v}" for n, v in headers] + [f"Content-Length: {len(body)}", "", ""]
    return "\r\n".join(lines).encode() + body


def uri_of(nameaddr: str) -> str:
    m = re.search(r"<([^>]+)>", nameaddr)
    return m.group(1) if m else nameaddr.split(";")[0].strip()


def user_digits(nameaddr: str) -> str | None:
    """The phone number in sip:2348000000901@... or tel:2348000000901, if it is one."""
    m = re.search(r"(?:sip:|tel:)\+?([0-9]{10,15})(?:[@;>]|$)", nameaddr or "")
    return m.group(1) if m else None


def body_parts(msg: Msg) -> dict[str, bytes]:
    """Parts of the body by content type (multipart/mixed is split, anything else is one part)."""
    ctype = msg.get("content-type") or ""
    if not ctype.lower().startswith("multipart/"):
        return {ctype.split(";")[0].strip().lower(): msg.body} if msg.body else {}
    m = re.search(r'boundary="?([^";]+)"?', ctype, re.I)
    if not m:
        return {}
    parts: dict[str, bytes] = {}
    for chunk in msg.body.split(b"--" + m.group(1).encode())[1:]:
        if chunk.startswith(b"--"):
            break
        chunk = chunk.lstrip(b"\r\n")
        phead, _, pbody = chunk.partition(b"\r\n\r\n")
        pt = re.search(rb"content-type:\s*([^\r\n;]+)", phead, re.I)
        if pt:
            parts[pt.group(1).decode().strip().lower()] = pbody.rstrip(b"\r\n")
    return parts


def ussd_string(xml: bytes) -> str | None:
    m = re.search(rb"<ussd-string>(.*?)</ussd-string>", xml, re.S)
    return m.group(1).decode("utf-8", "replace").strip() if m else None


def ussd_xml(text: str | None = None, error_code: int | None = None) -> bytes:
    out = '<?xml version="1.0" encoding="UTF-8"?>\n<ussd-data>\n <language>en</language>\n'
    if text is not None:
        out += f" <ussd-string>{escape(text[:USSD_MAX])}</ussd-string>\n"
    if error_code is not None:
        out += f" <error-code>{error_code}</error-code>\n"
    return (out + "</ussd-data>\n").encode()


def sdp_answer(offer: bytes | None, ip: str) -> bytes | None:
    """Answer every media line of the offer with port 0: USSD carries no media."""
    if not offer:
        return None
    media = [ln for ln in offer.decode("utf-8", "replace").splitlines() if ln.startswith("m=")]
    sess = str(int(time.time()))
    lines = ["v=0", f"o=ratel-ussd {sess} {sess} IN IP4 {ip}", "s=-", f"c=IN IP4 {ip}", "t=0 0"]
    for m in media:
        parts = m.split()
        parts[1] = "0"
        lines.append(" ".join(parts))
    return ("\r\n".join(lines) + "\r\n").encode()


# ---------------------------------------------------------------------------------------------
# The menu
# ---------------------------------------------------------------------------------------------

MAIN_MENU = (
    "Ratelplus\n1. My balance\n2. Buy airtime\n3. Buy data\n4. Recharge card"
    "\n5. Manage auto-renewal"
)
AMOUNTS = [100, 200, 500, 1000]  # naira, used only when the payments API is not configured


@dataclass
class Reply:
    text: str
    end: bool  # True: final answer (BYE), False: expect another choice (INFO)


class Menu:
    """What to answer. Pure logic plus calls to ratel-app; no SIP in here."""

    def __init__(self, pay: PayApi):
        self.pay = pay

    def start(self, s: Session, code: str) -> Reply:
        code = code.replace("%23", "#")
        m = re.fullmatch(r"\*123\*([0-9]{20})\*([0-9]{14})#", code)
        if m:  # *123*CARD*PIN#: recharge in one go
            return self.recharge(s, m.group(1), m.group(2))
        if code == "*123#":
            s.state = "main"
            return Reply(MAIN_MENU, False)
        return Reply("Unknown service code. Dial *123# for the Ratelplus menu.", True)

    def answer(self, s: Session, text: str) -> Reply:
        text = text.strip()
        if s.state == "main":
            if text == "1":
                s.choices = self.pay.balance_pages(s.msisdn, sms=False)
                s.state = "balance"
                s.page = 0
                return Reply(s.choices[0], len(s.choices) == 1)
            if text == "2":
                s.state = "airtime"
                s.choices = [str(a) for a in self.pay.airtime_amounts()]
                opts = "\n".join(f"{i}. N{a}" for i, a in enumerate(s.choices, 1))
                return Reply("Buy airtime\n" + opts, False)
            if text == "3":
                offers = self.pay.data_offers("ussd")
                if not offers:
                    return Reply(NO_OFFERS, True)
                s.state = "data"
                s.pages = ussd_pages(offers)
                s.page = 0
                return Reply(data_screen(s), False)
            if text == "5":
                s.selection = self.pay.renewal(s.msisdn)
                if not s.selection:
                    return Reply(RENEWAL_ERROR, True)
                s.state = "renewal"
                return Reply(
                    renewal_label(s.selection) + "\n1. Turn off\n2. Turn on\n0. Back", False
                )
            if text == "4":
                s.state = "card"
                return Reply("Enter the 20 digit card number, a star, then the 14 digit PIN", False)
            return Reply("Invalid choice. Dial *123# to start again.", True)
        if s.state == "balance":
            if text == "0":
                return self.start(s, "*123#")
            if text == "9" and s.page + 1 < len(s.choices):
                s.page += 1
            return Reply(s.choices[s.page], s.page == len(s.choices) - 1)
        if s.state in ("renewal", "enable") and s.selection:
            if text == "0":
                return self.start(s, "*123#")
            if s.state == "renewal" and text == "2" and s.selection["can_enable"]:
                s.state = "enable"
                return Reply(renewal_warning(s.selection) + "\n1. Confirm\n0. Back", False)
            enable = s.state == "enable"
            s.state = "done"
            if text != "1":
                return Reply("No change. Dial *123# to try again.", True)
            return Reply(self.pay.set_renewal(s.msisdn, s.selection, "ussd", enable), True)
        if s.state == "airtime":
            if text.isdigit() and 1 <= int(text) <= len(s.choices):
                return Reply(self.pay.payment_text(s.msisdn, int(s.choices[int(text) - 1])), True)
            return Reply("Invalid choice. Dial *123# to start again.", True)
        if s.state == "data":
            if text == "9" and s.page + 1 < len(s.pages):
                s.page += 1
                return Reply(data_screen(s), False)
            if text == "0":
                if s.page == 0:
                    s.state = "main"
                    return Reply(MAIN_MENU, False)
                s.page -= 1
                return Reply(data_screen(s), False)
            current = s.pages[s.page]
            if text in ("1", "2", "3") and int(text) <= len(current):
                s.selection = current[int(text) - 1]
                s.state = "confirm_data"
                options = "1. Confirm"
                if "plan_id" in s.selection:
                    options += " once (renewal OFF)\n2. Buy and auto-renew when data ends"
                return Reply(
                    f"Buy {offer_text(s.selection)} from airtime?\n{options}\n0. Cancel", False
                )
            return Reply("Invalid choice. Dial *123# to start again.", True)
        if s.state == "confirm_data" and s.selection is not None:
            s.state = "done"
            auto = text == "2" and "plan_id" in s.selection
            if text != "1" and not auto:
                return Reply("Purchase cancelled. No charge.", True)
            return Reply(
                self.pay.buy_data_text(s.msisdn, s.selection, "ussd", s.call_id, auto), True
            )
        if s.state == "card":
            m = re.fullmatch(r"([0-9]{20})\*([0-9]{14})", text.replace(" ", ""))
            if not m:
                return Reply("That is not a card number and PIN. Dial *123# to try again.", True)
            return self.recharge(s, m.group(1), m.group(2))
        return Reply("Session ended. Dial *123# to start again.", True)

    def recharge(self, s: Session, card: str, pin: str) -> Reply:
        return Reply(self.pay.recharge_text(s.msisdn, card, pin), True)


NO_OFFERS = "No data offers available right now. Please try again later."


def offer_name(offer: dict) -> str:
    # Plain characters for a one-part GSM text. The ID, terms and price are never shortened.
    name = " ".join(re.sub(r"[^A-Za-z0-9.() +_-]", " ", offer["name"]).split())
    return name if 0 < len(name) <= 24 else offer_code(offer)


def offer_code(offer: dict) -> str:
    if "plan_id" in offer:
        return f"PLAN {offer['plan_id']}"
    return f"BUNDLE {offer['bundle_number']}"


def offer_text(offer: dict) -> str:
    days = offer["validity_days"]
    duration = "1 day" if days == 1 else f"{days} days"
    price = PayApi.naira(offer["price_kobo"], whole=True)
    return f"{offer_name(offer)}, {sms_offer_size(offer['data_bytes'])}, {duration}, {price}"


def ussd_pages(offers: list[dict]) -> list[list[dict]]:
    pages: list[list[dict]] = [[]]
    length = 0
    for offer in offers:
        size = 4 + len(offer_text(offer))
        if len(pages[-1]) == 3 or length + size > USSD_MAX - 40:
            pages.append([])
            length = 0
        pages[-1].append(offer)
        length += size
    return pages


def data_screen(s: Session) -> str:
    lines = [f"Data ({s.page + 1}/{len(s.pages)})"]
    lines.extend(f"{i}. {offer_text(o)}" for i, o in enumerate(s.pages[s.page], 1))
    if s.page + 1 < len(s.pages):
        lines.append("9. More")
    lines.append("0. Back")
    return "\n".join(lines)


RENEWAL_ERROR = "Renewal unconfirmed. Text STATUS to 555 to check before trying again."


def renewal_label(plan: dict) -> str:
    price = PayApi.naira(plan["price_kobo"], whole=True)
    return f"{offer_name(plan)} {price}. Auto-renewal {'ON' if plan['enabled'] else 'OFF'}."


def renewal_warning(plan: dict) -> str:
    price = PayApi.naira(plan["price_kobo"], whole=True)
    return f"Auto-renew {offer_name(plan)} for {price} when data ends, even after top-up?"


class PayApi:
    """ratel-app's payments API (/v1/pay). Blocking urllib, called in a worker thread."""

    def __init__(self, base: str | None, key: str | None):
        self.base = (base or "").rstrip("/")
        self.key = key
        self.ctx = ssl.create_default_context()

    @property
    def ready(self) -> bool:
        # The key is optional: on the public paths (payments, voucher redeem) bss-app's nginx adds
        # the payments key itself and replaces any Authorization header, as it does for RatelPay.
        return bool(self.base)

    def _call(
        self,
        method: str,
        path: str,
        body: dict | None = None,
        extra: dict | None = None,
        timeout: float = 6,
    ):
        req = urllib.request.Request(self.base + path, method=method)  # noqa: S310  (RATEL_PAY_URL from the service's own settings, http or https)
        if self.key:
            req.add_header("Authorization", f"Bearer {self.key}")
        req.add_header("Accept", "application/json")
        for k, v in (extra or {}).items():
            req.add_header(k, v)
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, data=data, timeout=timeout, context=self.ctx) as r:  # noqa: S310  (RATEL_PAY_URL from the service's own settings, http or https)
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except ValueError:
                return e.code, {}
        except (urllib.error.URLError, TimeoutError, ValueError, OSError) as e:
            log.warning("pay api %s %s failed: %s", method, path, type(e).__name__)
            return 0, {}

    # --- prepaid calls and texts (ADR 0013) -----------------------------------------------------
    # Short timeouts: the P-CSCF waits for these answers with the call set-up held (2 s at most).

    def authorize_call(
        self, call_id: str, caller: str, dialled: str
    ) -> tuple[bool, int, str] | None:
        """(allowed, max seconds, 0 meaning no limit, reason); None when bss-app did not answer."""
        if not self.ready:
            return None
        status, body = self._call(
            "POST",
            "/v1/pay/calls/authorize",
            {"call_id": call_id, "caller": caller, "dialled": dialled},
            timeout=PREPAID_TIMEOUT,
        )
        allowed, seconds, reason = body.get("allowed"), body.get("max_seconds"), body.get("reason")
        if status != 200 or not isinstance(allowed, bool) or not isinstance(seconds, int):
            return None
        return allowed, max(seconds, 0), str(reason or "")

    def end_call(self, call_id: str, seconds: int) -> bool:
        if not self.ready:
            return False
        status, _ = self._call(
            "POST", "/v1/pay/calls/end", {"call_id": call_id, "seconds": seconds}, timeout=5
        )
        return status == 200

    def charge_sms(self, message_id: str, sender: str, recipient: str) -> tuple[bool, str] | None:
        """(send it, reason), or None when bss-app did not answer."""
        if not self.ready:
            return None
        status, body = self._call(
            "POST",
            "/v1/pay/sms/charge",
            {"message_id": message_id, "sender": sender, "recipient": recipient},
            timeout=PREPAID_TIMEOUT,
        )
        send, reason = body.get("send"), body.get("reason")
        if status != 200 or not isinstance(send, bool):
            return None
        return send, str(reason or "")

    @staticmethod
    def naira(kobo: int, whole: bool = False) -> str:
        if whole and kobo % 100 == 0:
            return f"N{kobo // 100:,}"
        return f"N{kobo / 100:,.2f}"

    @staticmethod
    def size(data_bytes: int) -> str:
        for scale, unit in ((10**12, "TB"), (10**9, "GB"), (10**6, "MB"), (1000, "KB")):
            if data_bytes >= scale:
                # Round down so a partially used bundle never looks full again.
                whole, fraction = divmod(data_bytes * 100 // scale, 100)
                return f"{whole}.{fraction:02}".rstrip("0").rstrip(".") + unit
        return f"{data_bytes}B"

    def airtime_amounts(self) -> list[int]:
        """The amounts (naira) an admin set for the menus, inside the card limits."""
        if self.ready:
            status, body = self._call("GET", "/v1/pay/airtime")
            presets = body.get("presets_kobo") if status == 200 else None
            if presets:
                return [p // 100 for p in presets]
        return list(AMOUNTS)

    def airtime_limits(self) -> tuple[int, int]:
        """(smallest, largest) card payment in naira."""
        if self.ready:
            status, body = self._call("GET", "/v1/pay/airtime")
            if status == 200 and "card_min_kobo" in body:
                return body["card_min_kobo"] // 100, body["card_max_kobo"] // 100
        return 100, 50_000

    def data_offers(self, channel: str) -> list[dict]:
        """Plans use their immutable IDs. The legacy BUNDLE numbers count bundles only."""
        if not self.ready:
            return []
        status, body = self._call("GET", f"/v1/pay/bundles?channel={channel}&include_plans=true")
        if status != 200:
            return []
        plans = sorted(body.get("plans", []), key=lambda p: (p["price_kobo"], p["plan_id"]))
        bundles = sorted(body.get("bundles", []), key=lambda b: (b["price_kobo"], b["bundle_id"]))
        return plans + [dict(b, bundle_number=i) for i, b in enumerate(bundles, 1)]

    def renewal(self, msisdn: str | None) -> dict | None:
        if not (self.ready and msisdn):
            return None
        status, body = self._call("GET", f"/v1/pay/lines/{msisdn}/balance?include_renewal=true")
        if status == 200 and isinstance(body, dict):
            return body.get("renewal")
        return None

    def set_renewal(self, msisdn: str | None, plan: dict, channel: str, enabled: bool) -> str:
        if not (self.ready and msisdn):
            return RENEWAL_ERROR
        payload = {k: plan[k] for k in ("plan_id", "price_kobo", "version")}
        payload.update(channel=channel, enabled=enabled)
        status, body = self._call(
            "POST", f"/v1/pay/lines/{msisdn}/balance", payload, {"Idempotency-Key": token(24)}
        )
        if status == 200 and isinstance(body, dict) and body.get("enabled") is enabled:
            tip = " Text STOP to 555 to turn off." if enabled else " Your current data stays valid."
            return renewal_label(body) + tip
        return RENEWAL_ERROR

    def buy_data_text(
        self, msisdn: str | None, offer: dict, channel: str, request_id: str, auto: bool = False
    ) -> str:
        if not (self.ready and msisdn and request_id):
            return NO_OFFERS
        payload: dict[str, int | str] = {"channel": channel}
        if "plan_id" in offer:
            payload.update(
                plan_id=offer["plan_id"], expected_price_kobo=offer["price_kobo"], auto_renew=auto
            )
        else:
            payload["bundle_id"] = offer["bundle_id"]
        key = hashlib.sha256(request_id.encode()).hexdigest()
        status, body = self._call(
            "POST",
            f"/v1/pay/lines/{msisdn}/purchases",
            payload,
            {"Idempotency-Key": f"{channel}-{key}"},
        )
        if status == 200:
            if body.get("replayed"):
                return "Already processed. No extra charge. Text BAL to 555 for your balance."
            until = ""
            if body.get("valid_to"):
                until = " until " + time.strftime("%d %b", time.gmtime(body["valid_to"] + 3600))
            balance = self.naira(body["balance_kobo"])
            text = f"{offer_name(offer)} is active{until}. Airtime left {balance}"
            if "plan_id" in offer:
                text += (
                    ". Auto-renewal ON. Text STOP to 555 to turn off."
                    if auto
                    else ". Auto-renewal OFF."
                )
            return text
        error = (body.get("error") or {}) if isinstance(body, dict) else {}
        if error.get("code") == "insufficient_funds":
            return (
                "Not enough airtime. Top up with a recharge card or text BUY and the amount to 555."
            )
        if status in (404, 409, 422):
            return "Purchase declined. Check your line and the latest offers before trying again."
        return "Purchase unconfirmed. Check BAL or your receipt before trying again."

    def balance_pages(self, msisdn: str | None, *, sms: bool) -> list[str]:
        if not (self.ready and msisdn):
            return ["Balance is not available yet. Please try again later."]
        status, body = self._call("GET", f"/v1/pay/lines/{msisdn}/balance?include_bundles=true")
        if status != 200 or "balance_kobo" not in body:
            return ["Balance is not available right now. Please try again later."]
        airtime = f"Airtime {self.naira(body['balance_kobo'])}"
        left = body.get("data_bytes_left") or 0
        if left <= 0:
            return [airtime + ". No data bundle"]
        # Older billing servers return only the latest expiry. Never apply it to the total.
        header = f"{airtime}. Total data {self.size(left)}"
        rows = []
        for bundle in body.get("bundles", []):
            name = " ".join(re.sub(r"[^A-Za-z0-9.() +_-]", " ", bundle["name"]).split())
            name = (name[:21] + "..." if len(name) > 24 else name) or "Data"
            size = self.size(bundle["data_bytes_left"])
            expiry = time.strftime("%d %b %H:%M WAT", time.gmtime(bundle["valid_to"] + 3600))
            rows.append(f"{name} {size} expires {expiry}")
        return balance_messages(header, rows, sms=sms)

    def payment_text(self, msisdn: str | None, naira: int) -> str:
        if not (self.ready and msisdn):
            return "Airtime purchase is not available yet. Please try again later."
        status, body = self._call(
            "POST",
            "/v1/pay/payments",
            {"msisdn": msisdn, "amount_kobo": naira * 100},
            {"Idempotency-Key": f"ussd-{msisdn}-{naira}-{int(time.time())}"},
        )
        url = body.get("checkout_url") if status == 200 else None
        if url:
            return f"Pay N{naira} at {url}"
        return "Airtime purchase is not available right now. Please try again later."

    def recharge_text(self, msisdn: str | None, card: str | None, pin: str) -> str:
        """`card` None: a 16 digit PIN typed alone (cards printed since 2026-11-29, ADR 0015)."""
        if not (self.ready and msisdn):
            return "Recharge is not available yet. Please try again later."
        request = {"msisdn": msisdn, "pin": pin} | ({} if card is None else {"card_number": card})
        status, body = self._call("POST", "/v1/pay/vouchers/redeem", request)
        if status == 200 and body.get("replayed"):
            # This number used the card before: nothing was added now (bss-app's replayed).
            return (
                "This card was already used on your number. Nothing more was added. "
                f"Balance {self.naira(body['balance_kobo'])}"
            )
        if status == 200:
            return (
                f"Recharge of {self.naira(body['amount_kobo'])} successful. "
                f"New balance {self.naira(body['balance_kobo'])}"
            )
        if status == 429:
            return "Too many attempts. Please try again later."
        if status == 422:
            return "That PIN does not look right. Check the digits on the card and send it again."
        if status == 400:
            return "This card cannot be used."
        if status == 503:
            return "Recharge is not available yet. Please try again later."
        return "Recharge is not available right now. Please try again later."


# ---------------------------------------------------------------------------------------------
# SMS short number 555: the same services by text message, for every phone
# ---------------------------------------------------------------------------------------------

SMS_SHORT = "555"
SMS_LIMIT = 160
# Leave a space between sentences even on phones that remove the line breaks.
SMS_GAP = " \r\n\r\n"
SMS_HELP = SMS_GAP.join(
    (
        "Ratelplus 555",
        "BAL - Balance",
        "BUY 500 - Top up",
        "PLANS - Buy data",
        "CARD PIN - Recharge",
        "Auto-renewal",
        "STATUS / STOP / RENEW ON",
    )
)
MSISDN_RE = re.compile(r"^234[0-9]{10}$")

# Prepaid control (ADR 0013). bss-app not answering in time: the call goes ahead, limited to 2 min.
PREPAID_TIMEOUT = 1.5  # seconds for bss-app to answer; the P-CSCF gives this service 2
CALL_FALLBACK_SECONDS = 120
# What a sender is told, from 555, when a text is not sent. Plain ASCII, one SMS each.
SMS_REFUSED_TEXT = {
    "refused_balance": (
        "Your text was not sent: your airtime is too low. Text BUY 500 to 555 to top up."
    ),
    "refused_off_net": (
        "Your text was not sent: texts to other networks are not available yet. "
        "Texts to Ratelplus numbers work."
    ),
}
ID_RE = re.compile(r"^[!-~]{1,128}$")  # a SIP Call-ID or SMSC message id: visible ASCII, no spaces


def national(number: str) -> str | None:
    """A Ratelplus-style number in 234 form from a URI or a dialled number, or None."""
    value = number.strip()
    for prefix in ("tel:", "sip:", "sips:"):
        if value.lower().startswith(prefix):
            value = value[len(prefix) :]
    value = value.split("@", 1)[0].split(";", 1)[0].lstrip("+")
    if re.fullmatch(r"0[0-9]{10}", value):
        return "234" + value[1:]
    return value if MSISDN_RE.match(value) else None


def sms_offer_size(data_bytes: int) -> str:
    """Show the exact allowance for sale, without rounding or scientific notation."""
    for scale, unit in ((10**12, "TB"), (10**9, "GB"), (10**6, "MB"), (1000, "KB")):
        if data_bytes >= scale:
            return f"{Decimal(data_bytes) / scale:f}{unit}"
    return f"{data_bytes}B"


def balance_messages(header: str, rows: list[str], *, sms: bool) -> list[str]:
    """Keep each allowance and its expiry together, including on phones without line breaks."""
    gap, limit = (SMS_GAP, SMS_LIMIT) if sms else ("\n", USSD_MAX)
    pages = []
    current = header
    for i, row in enumerate(rows):
        more = f"Send BAL {len(pages) + 2} for more" if sms else "9. More  0. Back"
        suffix = gap + more if i + 1 < len(rows) else ""
        if len(current + gap + row + suffix) > limit:
            pages.append(current + gap + more)
            current = row
        else:
            current += gap + row
    return [*pages, current]


def sms_bundle_menu(offers: list[dict], page: int) -> str:
    """A full offer and its code always travel in the same SMS."""
    if not offers:
        return NO_OFFERS
    heading = (
        "Reply with a plan code."
        if "plan_id" in offers[0]
        else "To buy data with airtime, reply with a code."
    )
    if "plan_id" in offers[0] and "bundle_id" in offers[-1]:
        heading = "PLAN asks first. BUNDLE buys now."
    pages = [heading]
    for n, offer in enumerate(offers, 1):
        if "plan_id" in offer:
            label = offer_text(offer)
            line = (
                label + "."
                if offer_name(offer) == offer_code(offer)
                else f"{offer_code(offer)} - {label}."
            )
        else:
            days = offer["validity_days"]
            duration = "1 day" if days == 1 else f"{days} days"
            price = PayApi.naira(offer["price_kobo"], whole=True)
            size = sms_offer_size(offer["data_bytes"])
            line = f"{offer_code(offer)} - {size} for {duration}, {price}."
        more = SMS_GAP + f"More? Send MORE {len(pages) + 1}." if n < len(offers) else ""
        if len(pages[-1] + SMS_GAP + line + more) > SMS_LIMIT:
            pages.append(heading)
        pages[-1] += SMS_GAP + line
    if not 1 <= page <= len(pages):
        return "No such page. Send BUNDLES for the current offers."
    reply = pages[page - 1]
    if page < len(pages):
        reply += SMS_GAP + f"More? Send MORE {page + 1}."
    return reply


@dataclass(frozen=True)
class PlanQuote:
    offer: dict
    code: str
    reference: str
    expires: float
    renewal_only: bool = False


class SmsCommands:
    """One short-lived quote per sending line. A lost quote can never trigger a debit."""

    def __init__(self, pay: PayApi):
        self.pay = pay
        self.quotes: dict[str, PlanQuote] = {}
        self.lock = threading.Lock()

    def quote(self, msisdn: str, plan_id: int) -> str:
        offers = self.pay.data_offers("sms")
        plan = next((o for o in offers if o.get("plan_id") == plan_id), None)
        if not plan:
            return "Plan unavailable. Reply PLANS for current offers."
        return self.new_quote(msisdn, plan)

    def new_quote(self, msisdn: str, plan: dict, renewal_only: bool = False) -> str:
        with self.lock:
            now = time.monotonic()
            # Quotes are insertion ordered. Expire old entries and bound idle storage.
            self.quotes.pop(msisdn, None)
            while self.quotes:
                first = next(iter(self.quotes))
                if len(self.quotes) < 10000 and self.quotes[first].expires > now:
                    break
                del self.quotes[first]
            code = f"{secrets.randbelow(1000000):06d}"
            self.quotes[msisdn] = PlanQuote(plan, code, token(24), now + 300, renewal_only)
        if renewal_only:
            return renewal_warning(plan) + SMS_GAP + f"Reply ON {code} in 5 min or NO to cancel."
        return (
            f"Buy {offer_text(plan)} from airtime?"
            + SMS_GAP
            + f"YES {code} once (renewal OFF)"
            + SMS_GAP
            + f"AUTO {code} auto-renew"
            + SMS_GAP
            + "5 min. NO cancels."
        )

    def confirm(self, msisdn: str, code: str, word: str) -> str:
        with self.lock:
            quote = self.quotes.get(msisdn)
            if (
                not quote
                or quote.expires <= time.monotonic()
                or quote.code != code
                or quote.renewal_only != (word == "ON")
            ):
                return "No matching confirmation. Check your receipt or reply PLANS to start again."
            # Consume before I/O so two confirmations cannot issue two purchases.
            del self.quotes[msisdn]
        if quote.renewal_only:
            return self.pay.set_renewal(msisdn, quote.offer, "sms", True)
        return self.pay.buy_data_text(msisdn, quote.offer, "sms", quote.reference, word == "AUTO")

    @staticmethod
    def keyword(text: str) -> str:
        """For the log: the command word only, never card numbers or PINs."""
        words = text.strip().split()
        return re.sub(r"[0-9]", "#", words[0].upper())[:12] if words else "(empty)"

    def answer(self, msisdn: str, text: str, request_id: str = "") -> str:
        t = " ".join(text.upper().split())
        word, _, rest = t.partition(" ")
        if t in ("", "MENU", "HELP", "HI", "HELLO", "START", "?", "0"):
            return SMS_HELP
        if t == "1" or word in ("BAL", "BALANCE"):
            if rest and not re.fullmatch(r"[1-9][0-9]{0,5}", rest):
                return "Text BAL to see your balance."
            page = int(rest or "1")
            pages = self.pay.balance_pages(msisdn, sms=True)
            if page > len(pages):
                return "No more bundles on this page. Text BAL for your current balance."
            return pages[page - 1]
        if t in ("PLANS", "PLAN", "BUNDLES", "BUNDLE", "DATA", "3"):
            return sms_bundle_menu(self.pay.data_offers("sms"), 1)
        if word == "MORE" and re.fullmatch(r"[0-9]{1,6}", rest):
            return sms_bundle_menu(self.pay.data_offers("sms"), int(rest))
        if word == "PLAN" and re.fullmatch(r"[0-9]{1,10}", rest):
            return self.quote(msisdn, int(rest))
        if word in ("YES", "AUTO", "ON"):
            return self.confirm(msisdn, rest, word)
        if t in ("STATUS", "STOP", "RENEW OFF", "RENEW ON"):
            if t in ("STOP", "RENEW OFF"):
                with self.lock:
                    self.quotes.pop(msisdn, None)
            plan = self.pay.renewal(msisdn)
            if not plan:
                return RENEWAL_ERROR
            if t == "STATUS":
                return renewal_label(plan) + SMS_GAP + "STOP to turn off. RENEW ON to turn on."
            if t == "RENEW ON":
                if not plan["can_enable"]:
                    return "Renewal unavailable for this line or plan. Text PLANS for options."
                return self.new_quote(msisdn, plan, True)
            return self.pay.set_renewal(msisdn, plan, "sms", False)
        if t in ("NO", "CANCEL"):
            with self.lock:
                pending = self.quotes.pop(msisdn, None)
            return "Plan request cancelled. No charge." if pending else "No pending plan request."
        if word in ("BUNDLE", "DATA") and re.fullmatch(r"[0-9]{1,10}", rest):
            offers = self.pay.data_offers("sms")
            item = next((o for o in offers if o.get("bundle_number") == int(rest)), None)
            if not item:
                return "No bundle with that number. Send PLANS for the list."
            return self.pay.buy_data_text(msisdn, item, "sms", request_id)
        if word in ("BUY", "AIRTIME", "TOPUP"):
            digits = re.sub(r"[^0-9]", "", rest)
            if not digits:
                return "Send BUY and the amount, for example BUY 500"
            naira = int(digits[:7])
            low, high = self.pay.airtime_limits()
            if not low <= naira <= high:
                return f"The amount must be between N{low:,} and N{high:,}."
            return self.pay.payment_text(msisdn, naira)
        bare_pin = re.fullmatch(r"[0-9][0-9 ]{14,22}[0-9]", t) and len(re.sub(r"\D", "", t)) == 16
        if (
            word in ("CARD", "RECHARGE", "LOAD")
            or bare_pin
            or re.fullmatch(r"\*?[0-9]{20}\*[0-9]{14}#?", t)
        ):
            digits = re.sub(r"[^0-9]", "", t)
            if len(digits) == 16:  # the PIN alone (ADR 0015), with or without the word CARD
                return self.pay.recharge_text(msisdn, None, digits)
            if len(digits) == 34:  # an older card: its number and its 14 digit PIN
                return self.pay.recharge_text(msisdn, digits[:20], digits[20:])
            return (
                "Send CARD followed by the 16-digit PIN on your recharge card."
                + SMS_GAP
                + "You can also send just the PIN."
            )
        return (
            "Sorry, that is not a 555 command."
            + SMS_GAP
            + "Reply MENU for all options or BAL to check your airtime and data."
        )


class SmsService:
    """HTTP endpoint the SMSC calls for every text sent to 555, and the way answers go back.

    In:  GET /sms?from=<234...>&hex=<message text, UTF-8, hex encoded>   (from the SMSC only)
    Out: GET <SMSC>/?msisdn=555&to=<234...>&hex=<answer, UTF-8, hex encoded> (the SMSC queues it)
    The request is answered at once and the command runs in the background, so the SMSC never waits
    on the payments API.
    """

    def __init__(
        self,
        commands: SmsCommands,
        smsc_url: str,
        allowed: set[str],
        call_allowed: set[str] | None = None,
    ):
        self.commands = commands
        self.pay = commands.pay
        self.smsc_url = smsc_url.rstrip("/")
        self.allowed = allowed  # the SMSC: /sms and /sms/charge
        self.call_allowed = call_allowed or set()  # the P-CSCF: /call/authorize and /call/end
        self.tasks: set[asyncio.Task] = set()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        peer = (writer.get_extra_info("peername") or ("?",))[0]
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 5)
            line = head.split(b"\r\n", 1)[0].decode("latin-1")
            method, _, rest = line.partition(" ")
            target = rest.rsplit(" ", 1)[0]
            path, _, query = target.partition("?")
            allowed = self.call_allowed if path.startswith("/call/") else self.allowed
            if peer not in allowed:
                log.warning("http: refused a request from %s", peer)
                return await self._reply(writer, 403, "forbidden")
            if method != "GET":
                return await self._reply(writer, 404, "not found")
            if path in ("/call/authorize", "/call/end", "/sms/charge"):
                q = dict(urllib.parse.parse_qsl(query, keep_blank_values=True))
                code, text = await self.prepaid(path, q)
                return await self._reply(writer, code, text)
            if path != "/sms":
                return await self._reply(writer, 404, "not found")
            params = dict(p.partition("=")[::2] for p in query.split("&") if p)
            msisdn = urllib.parse.unquote(params.get("from", ""))
            try:
                text = bytes.fromhex(params.get("hex", "")).decode("utf-8", "replace")
            except ValueError:
                return await self._reply(writer, 400, "bad hex")
            if not MSISDN_RE.match(msisdn):
                log.warning("sms: ignored a text from a number that is not a Ratelplus number")
                return await self._reply(writer, 400, "bad from")
            await self._reply(writer, 200, "ok")
            task = asyncio.get_running_loop().create_task(self.process(msisdn, text))
            self.tasks.add(task)
            task.add_done_callback(self.tasks.discard)
        except (
            TimeoutError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            ConnectionError,
        ):
            pass
        finally:
            writer.close()

    @staticmethod
    async def _reply(writer: asyncio.StreamWriter, code: int, text: str):
        reason = {
            200: "OK",
            400: "Bad Request",
            402: "Payment Required",
            403: "Forbidden",
            404: "Not Found",
        }[code]
        body = text.encode()
        writer.write(
            f"HTTP/1.1 {code} {reason}\r\nContent-Type: text/plain\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode()
            + body
        )
        await writer.drain()

    def _later(self, coro):
        task = asyncio.get_running_loop().create_task(coro)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def prepaid(self, path: str, q: dict[str, str]) -> tuple[int, str]:
        """The P-CSCF's and the SMSC's prepaid questions (ADR 0013), relayed to bss-app."""
        if path == "/call/authorize":
            call_id, caller, dialled = (
                q.get("call_id", ""),
                q.get("caller", ""),
                q.get("dialled", ""),
            )
            if (
                not ID_RE.match(call_id)
                or not 0 < len(caller) <= 128
                or not 0 < len(dialled) <= 128
            ):
                return 400, "bad request"
            answer = await asyncio.to_thread(self.pay.authorize_call, call_id, caller, dialled)
            who = last_four(national(caller))
            if answer is None:
                log.warning(
                    "call: bss-app did not answer for a call from %s; limited to %d s",
                    who,
                    CALL_FALLBACK_SECONDS,
                )
                return 200, str(CALL_FALLBACK_SECONDS)
            allowed, seconds, reason = answer
            log.info(
                "call: from %s %s (%s)",
                who,
                (f"limited to {seconds} s" if seconds else "no limit") if allowed else "REFUSED",
                reason,
            )
            return (200, str(seconds)) if allowed else (402, reason or "refused")
        if path == "/call/end":
            call_id, seconds = q.get("call_id", ""), q.get("seconds", "")
            if not ID_RE.match(call_id) or not seconds.isdigit() or int(seconds) > 86_400:
                return 400, "bad request"
            self._later(self.end_call(call_id, int(seconds)))
            return 200, "ok"
        # /sms/charge
        message_id, sender, to = q.get("id", ""), q.get("from", ""), q.get("to", "")
        if not ID_RE.match(message_id) or not 0 < len(sender) <= 128 or not 0 < len(to) <= 128:
            return 400, "bad request"
        answer = await asyncio.to_thread(self.pay.charge_sms, message_id, sender, to)
        who = national(sender)
        if answer is None:
            log.warning(
                "sms: bss-app did not answer for a text from %s; sent unchecked", last_four(who)
            )
            return 200, "unchecked"
        send, reason = answer
        log.info("sms: text from %s %s (%s)", last_four(who), "sent" if send else "REFUSED", reason)
        if send:
            return 200, reason or "send"
        if who and reason in SMS_REFUSED_TEXT:
            self._later(asyncio.to_thread(self.send, who, SMS_REFUSED_TEXT[reason]))
        return 402, reason or "refused"

    async def end_call(self, call_id: str, seconds: int):
        if not await asyncio.to_thread(self.pay.end_call, call_id, seconds):
            # Not lost: the call record settles the hold within a minute or two.
            log.warning("call: bss-app did not take a call end (%d s)", seconds)

    async def process(self, msisdn: str, text: str):
        log.info("sms: %s from %s", self.commands.keyword(text), last_four(msisdn))
        answer = await asyncio.to_thread(self.commands.answer, msisdn, text, token(12))
        if len(answer) > SMS_LIMIT:  # one SMS: the SMSC does not split long messages
            answer = answer[: SMS_LIMIT - 3] + "..."
        ok = await asyncio.to_thread(self.send, msisdn, answer)
        log.info(
            "sms: answer to %s %s",
            last_four(msisdn),
            "queued at the SMSC" if ok else "NOT delivered to the SMSC",
        )

    def send(self, msisdn: str, text: str) -> bool:
        # Hex, not URL encoding: the SMSC's URL decoder refuses control characters such as the
        # newlines in the menu. The SMSC decodes it with {s.decode.hexa} (apply-smsc-shortcode.py).
        url = f"{self.smsc_url}/?msisdn={SMS_SHORT}&to={msisdn}&hex={text.encode('utf-8').hex()}"
        req = urllib.request.Request(  # noqa: S310  (SMS_SMSC_URL from the service's own settings, http)
            url, headers={"Content-Length": "0"}
        )  # Kamailio wants it on TCP
        try:
            with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310  (SMS_SMSC_URL from the service's own settings, http)
                return r.status == 200
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            log.warning("sms: SMSC did not take the answer: %s", type(e).__name__)
            return False


# ---------------------------------------------------------------------------------------------
# Sessions (SIP dialogs) and transactions
# ---------------------------------------------------------------------------------------------


@dataclass
class Session:
    call_id: str
    peer: tuple[str, int]  # where the S-CSCF sent the INVITE from: next hop for our requests
    remote_target: str  # the phone's Contact URI
    route_set: list[str]  # Record-Route of the INVITE, in order
    local: str  # our From for requests (the INVITE's To plus our tag)
    remote: str  # our To for requests (the INVITE's From, with its tag)
    msisdn: str | None
    invite_ok: bytes = b""  # the 200 OK to the INVITE, resent until the ACK
    invite_branch: str = ""
    acked: bool = False
    cseq: int = 0
    state: str = "new"
    choices: list[str] = field(default_factory=list)  # what the numbers in the last menu stand for
    pages: list[list[dict]] = field(default_factory=list)
    page: int = 0
    selection: dict | None = None
    pending: Reply | None = None  # what to send once the ACK has arrived
    last_seen: float = field(default_factory=time.monotonic)
    closed: bool = False


class UssdService(asyncio.DatagramProtocol):
    def __init__(self, public_ip: str, port: int, menu: Menu):
        self.ip = public_ip
        self.port = port
        self.menu = menu
        self.sessions: dict[str, Session] = {}
        self.out_tx: dict[str, asyncio.Task] = {}  # our request branch -> retransmit task
        self.done_responses: dict[tuple[str, str], bytes] = {}  # (branch, method) -> response
        self.transport: asyncio.DatagramTransport | None = None

    # --- network ---------------------------------------------------------------------------

    def connection_made(self, transport):
        self.transport = transport
        log.info("listening on udp %s:%d", self.ip, self.port)

    def send(self, data: bytes, addr: tuple[str, int]):
        # The method or status only, even at DEBUG: the messages carry numbers, cards and PINs.
        log.debug("send to %s:%d: %s (%d bytes)", addr[0], addr[1], first_word(data), len(data))
        self.transport.sendto(data, addr)

    def datagram_received(self, data: bytes, addr):
        if not data.strip():
            return  # keepalive
        msg = parse(data)
        if msg is None:
            log.warning("unparsable datagram from %s", addr)
            return
        log.debug("recv from %s:%d: %s (%d bytes)", addr[0], addr[1], first_word(data), len(data))
        try:
            if msg.is_request:
                self.on_request(msg, addr)
            else:
                self.on_response(msg)
        except Exception:  # one bad message must never stop the service
            log.exception("error handling %s from %s", msg.first, addr)

    # --- responses we send --------------------------------------------------------------------

    def respond(
        self,
        req: Msg,
        addr,
        code: int,
        reason: str,
        to_tag: str | None = None,
        extra: list[tuple[str, str]] | None = None,
        body: bytes = b"",
    ) -> bytes:
        hdrs = [("Via", v) for v in req.all("via")]
        hdrs.append(("From", req.get("from") or ""))
        to = req.get("to") or ""
        if to_tag and ";tag=" not in to:
            to += f";tag={to_tag}"
        hdrs += [("To", to), ("Call-ID", req.call_id), ("CSeq", req.get("cseq") or "")]
        hdrs += extra or []
        data = build(f"SIP/2.0 {code} {reason}", hdrs, body)
        self.send(data, addr)
        return data

    # --- requests from the network -----------------------------------------------------------

    def on_request(self, req: Msg, addr):
        method = req.method
        cached = self.done_responses.get((req.branch, method))
        if cached is not None and method != "ACK":  # a retransmission: answer the same again
            self.send(cached, addr)
            return
        if method == "INVITE":
            self.on_invite(req, addr)
        elif method == "ACK":
            self.on_ack(req)
        elif method == "INFO":
            self.on_info(req, addr)
        elif method == "BYE":
            s = self.sessions.get(req.call_id)
            r = self.respond(req, addr, 200, "OK")
            self.done_responses[(req.branch, method)] = r
            if s:
                log.info("session %s ended by the phone", s.call_id)
                self.close(s)
        elif method == "CANCEL":
            r = self.respond(req, addr, 200, "OK")
            self.done_responses[(req.branch, method)] = r
        elif method == "OPTIONS":
            self.respond(
                req,
                addr,
                200,
                "OK",
                to_tag=token(),
                extra=[("Allow", ALLOW), ("Accept", USSD_TYPE)],
            )
        else:
            self.respond(
                req, addr, 405, "Method Not Allowed", to_tag=token(), extra=[("Allow", ALLOW)]
            )

    def on_invite(self, req: Msg, addr):
        if req.call_id in self.sessions:  # re-INVITE: not used by USSI
            self.respond(req, addr, 488, "Not Acceptable Here")
            return
        parts = body_parts(req)
        code = ussd_string(parts.get(USSD_TYPE, b"")) or req.ruri.split(":", 1)[-1].split(";")[0]
        code = code.split("@")[0].replace("%23", "#")
        caller = req.get("p-asserted-identity") or req.get("from") or ""
        msisdn = user_digits(caller) or user_digits(req.get("from") or "")
        tag = token()
        s = Session(
            call_id=req.call_id,
            peer=addr,
            remote_target=uri_of((req.all("contact") or [""])[0]),
            route_set=req.all("record-route"),
            local=(req.get("to") or "") + f";tag={tag}",
            remote=req.get("from") or "",
            msisdn=msisdn,
            invite_branch=req.branch,
        )
        self.sessions[s.call_id] = s
        log.info("session %s from %s: %s", s.call_id, last_four(msisdn), masked_code(code))

        answer = sdp_answer(parts.get("application/sdp"), self.ip)
        extra = [("Record-Route", rr) for rr in s.route_set]
        extra += [
            ("Contact", f"<sip:ussd@{self.ip}:{self.port}>"),
            ("Recv-Info", "g.3gpp.ussd"),
            ("Allow", ALLOW),
            ("Accept", f"{USSD_TYPE}, application/sdp, multipart/mixed"),
        ]
        if answer:
            extra.append(("Content-Type", "application/sdp"))
        s.invite_ok = self.respond(
            req, addr, 200, "OK", to_tag=tag, extra=extra, body=answer or b""
        )
        self.done_responses[(req.branch, "INVITE")] = s.invite_ok
        asyncio.get_running_loop().create_task(self.resend_ok(s, addr))
        asyncio.get_running_loop().create_task(self.first_answer(s, code))

    async def first_answer(self, s: Session, code: str):
        reply = await asyncio.to_thread(self.menu.start, s, code)
        if s.acked:
            self.deliver(s, reply)
        else:
            s.pending = reply

    async def resend_ok(self, s: Session, addr):
        delay, waited = T1, 0.0
        while not s.acked and not s.closed and waited < TIMEOUT:
            await asyncio.sleep(delay)
            waited += delay
            if s.acked or s.closed:
                return
            self.send(s.invite_ok, addr)
            delay = min(delay * 2, T2)
        if not s.acked and not s.closed:
            log.warning("session %s: no ACK, giving up", s.call_id)
            self.close(s)

    def on_ack(self, req: Msg):
        s = self.sessions.get(req.call_id)
        if not s or s.acked:
            return
        s.acked = True
        s.last_seen = time.monotonic()
        if s.pending:
            reply, s.pending = s.pending, None
            self.deliver(s, reply)

    def on_info(self, req: Msg, addr):
        s = self.sessions.get(req.call_id)
        if not s:
            self.respond(req, addr, 481, "Call/Transaction Does Not Exist")
            return
        r = self.respond(req, addr, 200, "OK")
        self.done_responses[(req.branch, "INFO")] = r
        s.last_seen = time.monotonic()
        parts = body_parts(req)
        xml = parts.get(USSD_TYPE, b"")
        if re.search(rb"<error-code>", xml):
            log.info("session %s: phone sent an error, closing", s.call_id)
            self.send_request(s, "BYE")
            return
        text = ussd_string(xml)
        if text is None:
            return
        # Only the length: an answer can be a card number and PIN, an amount or a phone number.
        log.info("session %s: user answered (%d characters)", s.call_id, len(text))
        asyncio.get_running_loop().create_task(self.next_answer(s, text))

    async def next_answer(self, s: Session, text: str):
        reply = await asyncio.to_thread(self.menu.answer, s, text)
        self.deliver(s, reply)

    def deliver(self, s: Session, reply: Reply):
        if s.closed:
            return
        # Not the text: it can hold the customer's balance or bundles.
        log.info(
            "session %s: %s, %d characters",
            s.call_id,
            "BYE" if reply.end else "INFO",
            len(reply.text),
        )
        self.send_request(s, "BYE" if reply.end else "INFO", ussd_xml(reply.text))

    # --- requests we send -------------------------------------------------------------------

    def send_request(self, s: Session, method: str, body: bytes = b""):
        s.cseq += 1
        branch = "z9hG4bK" + token(16)
        hdrs = [("Via", f"SIP/2.0/UDP {self.ip}:{self.port};branch={branch};rport")]
        hdrs += [("Route", r) for r in s.route_set]
        hdrs += [
            ("Max-Forwards", "70"),
            ("From", s.local),
            ("To", s.remote),
            ("Call-ID", s.call_id),
            ("CSeq", f"{s.cseq} {method}"),
            ("Contact", f"<sip:ussd@{self.ip}:{self.port}>"),
        ]
        if body:
            hdrs += [("Info-Package", "g.3gpp.ussd")] if method == "INFO" else []
            hdrs += [("Content-Type", USSD_TYPE), ("Content-Disposition", "Info-Package")]
        data = build(f"{method} {s.remote_target} SIP/2.0", hdrs, body)
        self.out_tx[branch] = asyncio.get_running_loop().create_task(
            self.resend_request(s, branch, data, method)
        )
        self.send(data, s.peer)
        if method == "BYE":
            s.state = "ending"

    async def resend_request(self, s: Session, branch: str, data: bytes, method: str):
        delay, waited = T1, 0.0
        while waited < TIMEOUT:
            await asyncio.sleep(delay)
            waited += delay
            if branch not in self.out_tx:
                return
            self.send(data, s.peer)
            delay = min(delay * 2, T2)
        self.out_tx.pop(branch, None)
        log.warning("session %s: no answer to our %s, closing", s.call_id, method)
        self.close(s)

    def on_response(self, resp: Msg):
        branch = resp.branch
        if resp.status < 200:
            return
        task = self.out_tx.pop(branch, None)
        if task:
            task.cancel()
        s = self.sessions.get(resp.call_id)
        if not s:
            return
        s.last_seen = time.monotonic()
        method = resp.cseq_method
        if method == "BYE":
            log.info("session %s closed (%d)", s.call_id, resp.status)
            self.close(s)
        elif method == "INFO" and resp.status >= 300:
            log.info("session %s: phone refused INFO (%d), closing", s.call_id, resp.status)
            self.send_request(s, "BYE")

    def close(self, s: Session):
        s.closed = True
        self.sessions.pop(s.call_id, None)

    async def housekeeping(self):
        while True:
            await asyncio.sleep(10)
            now = time.monotonic()
            for s in list(self.sessions.values()):
                if now - s.last_seen > SESSION_IDLE:
                    log.info("session %s idle, closing", s.call_id)
                    if s.acked:
                        self.send_request(s, "BYE", ussd_xml("Session timed out."))
                    self.close(s)
            if len(self.done_responses) > 2000:  # keep the retransmission cache small
                for k in list(self.done_responses)[:1000]:
                    self.done_responses.pop(k, None)


async def main():
    logging.basicConfig(
        level=os.environ.get("USSD_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(message)s",
    )
    public_ip = os.environ["USSD_PUBLIC_IP"]
    port = int(os.environ.get("USSD_PORT", "5060"))
    key = None
    key_file = os.environ.get("RATEL_PAY_KEY_FILE")
    if key_file and os.path.exists(key_file):
        key = open(key_file).read().strip() or None
    pay = PayApi(os.environ.get("RATEL_PAY_URL"), key)
    log.info(
        "payments API: %s",
        "configured" if pay.ready else "not configured (menu answers 'not available yet')",
    )
    service = UssdService(public_ip, port, Menu(pay))
    loop = asyncio.get_running_loop()
    # Inside the ussd container: the S-CSCF reaches it over the Docker network.
    bind = os.environ.get("USSD_BIND_IP", "0.0.0.0")  # noqa: S104
    await loop.create_datagram_endpoint(lambda: service, local_addr=(bind, port))
    sms_port = os.environ.get("SMS_PORT")
    if sms_port:
        sms = SmsService(
            SmsCommands(pay),
            os.environ.get("SMS_SMSC_URL", "http://172.22.0.33:7090"),
            set(os.environ.get("SMS_ALLOWED", "172.22.0.33").split(",")),
            set(os.environ.get("CALL_ALLOWED", "172.22.0.21").split(",")),
        )
        await asyncio.start_server(sms.handle, bind, int(sms_port))
        log.info("sms: short number %s listening on tcp %s:%s", SMS_SHORT, bind, sms_port)
    await service.housekeeping()


def send_sms_cli(args: list[str]) -> int:
    """One SMS from 555 to args[0], the text read from standard input. 0 when the SMSC took it."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if len(args) != 1 or not re.fullmatch(r"234[0-9]{10}", args[0]):
        log.error("send-sms: give one number in 234 form")
        return 2
    text = sys.stdin.read().strip()
    if not text or len(text) > SMS_LIMIT:
        log.error("send-sms: the text must be 1 to 160 characters (one SMS)")
        return 2
    sms = SmsService(
        SmsCommands(PayApi(None, None)),
        os.environ.get("SMS_SMSC_URL", "http://172.22.0.33:7090"),
        set(),
    )
    ok = sms.send(args[0], text)
    log.info(
        "send-sms: to %s %s",
        last_four(args[0]),
        "queued at the SMSC" if ok else "NOT taken by the SMSC",
    )
    return 0 if ok else 1


if __name__ == "__main__":
    if sys.argv[1:2] == ["--send-sms"]:
        sys.exit(send_sms_cli(sys.argv[2:]))
    asyncio.run(main())
