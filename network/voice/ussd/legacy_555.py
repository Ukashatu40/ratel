"""Opt-in 555 transport. Separate process and queue, no IMS sockets, no SMS database scans."""

import asyncio
import base64
import hashlib
import http.client
import json
import logging
import os
import re
import secrets
import threading
import time
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

import legacy_smpp as wire
from ussd_as import PayApi, PlanQuote, SmsCommands, offer_text

log = logging.getLogger("legacy555")
FALLBACK = "Request unconfirmed. Text BAL to 555 before trying again."


class LegacyCommands(SmsCommands):
    """Use a single-use quote for every SGs data order, independent of TP-MR."""

    def bundle(self, number, ordinal):
        offers = self.pay.data_offers("sms")
        item = next((o for o in offers if o.get("bundle_number") == ordinal), None)
        if not item or "bundle_id" not in item:
            return "No bundle with that number. Send PLANS for the list."
        now = time.monotonic()
        with self.lock:
            # The same request while pending resends its code. Once consumed,
            # another order (even with the same handset reference) gets a new one.
            quote = self.quotes.get(number)
            if not quote or quote.expires <= now or quote.offer != item:
                self.quotes.pop(number, None)
                while self.quotes:
                    first = next(iter(self.quotes))
                    if len(self.quotes) < 10000 and self.quotes[first].expires > now:
                        break
                    del self.quotes[first]
                code = f"{secrets.randbelow(100_000_000):08d}"
                quote = PlanQuote(item, code, secrets.token_hex(24), now + 300)
                self.quotes[number] = quote
            remaining = max(1, int(quote.expires - now))
        return (
            f"Buy {offer_text(item)} from airtime? \r\n\r\n"
            f"YES {quote.code} to buy once within {remaining}s. NO cancels."
        )

    def confirm(self, msisdn, code, word):
        with self.lock:
            quote = self.quotes.get(msisdn)
            if quote and "bundle_id" in quote.offer:
                if word != "YES" or quote.code != code or quote.expires <= time.monotonic():
                    return "No matching confirmation. Check BAL or reply PLANS to start again."
                del self.quotes[msisdn]
            else:
                quote = None
        if quote is None:
            return super().confirm(msisdn, code, word)
        # Recheck terms and availability by ID, never buy a new item at an old ordinal.
        offers = self.pay.data_offers("sms")
        if quote.offer not in offers:
            return "Offer changed or unavailable. No charge. Reply PLANS for the latest offers."
        return self.pay.buy_data_text(msisdn, quote.offer, "sms", quote.reference)

    def answer(self, msisdn, text, request_id=""):
        command = " ".join(text.upper().split())
        match = re.fullmatch(r"(?:BUNDLE|DATA) ([0-9]{1,10})", command)
        if match:
            return self.bundle(msisdn, int(match[1]))
        # No immediate debit reference is ever passed to the IMS handler.
        result = super().answer(msisdn, command)
        return result.replace(
            "PLAN asks first. BUNDLE buys now.", "Confirm each order by SMS."
        ).replace(
            "To buy data with airtime, reply with a code.", "Reply with a code, then confirm."
        )


class SelfCare:
    """Resolve the network identity afresh. Never accept a phone number from message text."""

    def __init__(self, link: PayApi, pay: PayApi):
        self.link = link
        self.commands = LegacyCommands(pay)
        self.seen = OrderedDict()
        self.salt = secrets.token_bytes(32)
        # A cancelled asyncio.to_thread job can outlive its SMPP connection.
        self.lock = threading.Lock()

    def resolve(self, imsi):
        if not re.fullmatch(r"[0-9]{15}", imsi):
            return None
        status, info = self.link._call("GET", f"/v1/lines/{imsi}", timeout=3)
        if status != 200 or not isinstance(info, dict) or info.get("status") != "active":
            return None
        msisdn = info.get("msisdn")
        if not isinstance(msisdn, str) or not re.fullmatch(r"234[0-9]{10}", msisdn):
            return None
        return msisdn

    def handle(self, msg):
        try:
            msisdn = self.resolve(msg.imsi)
        except Exception:
            log.warning("line lookup unavailable")
            return None
        if not msisdn:
            # Signal-only stock must not get a downlink, even an error message.
            return None
        now = time.monotonic()
        command = " ".join(msg.text.upper().split())
        # Handsets can reuse TP-MR, including immediately after a purchase.
        # A read must always reflect the current ledger and catalogue.
        # Keep the replay cache out of the quote lifecycle, including NO and STOP.
        if command.partition(" ")[0] not in {
            "CARD",
            "RECHARGE",
            "LOAD",
            "BUY",
            "AIRTIME",
            "TOPUP",
        } and not re.fullmatch(r"[0-9*# ]{16,}", command):
            return self.commands.answer(msisdn, msg.text)
        # No PIN or message body in cache keys, logs or external transaction IDs.
        digest = hashlib.blake2s(command.encode(), key=self.salt).digest()
        key = (msg.imsi, msisdn, msg.reference, digest)
        while self.seen and next(iter(self.seen.values()))[0] <= now:
            self.seen.popitem(last=False)
        if key in self.seen:
            return self.seen[key][1]
        response = self.commands.answer(msisdn, msg.text)
        if len(self.seen) >= 4096:
            self.seen.popitem(last=False)
        self.seen[key] = (now + 120, response)
        return response

    def answer(self, msg):
        try:
            with self.lock:
                result = self.handle(msg)
            if result is not None:
                wire.encode(result)
            return result
        except Exception:
            # Do not include the exception. It can contain a URL, a voucher or a response.
            log.warning("self-care request unconfirmed")
            return FALLBACK


class Connection:
    """One receiver services SMPP control frames even while the billing thread is busy."""

    def __init__(self, reader, writer, service):
        self.reader, self.writer, self.service = reader, writer, service
        self.work = asyncio.Queue(maxsize=16)
        self.outstanding = set()
        self.sequence = 0
        self.waiting = {}

    async def send(self, cmd, seq, body=b"", status=0):
        self.writer.write(wire.packet(cmd, seq, body, status))
        await asyncio.wait_for(self.writer.drain(), 3)

    async def request(self, cmd, body=b"", timeout=10):
        self.sequence = self.sequence % 0x7FFFFFFF + 1
        key = (cmd | wire.RESPONSE, self.sequence)
        future = asyncio.get_running_loop().create_future()
        self.waiting[key] = future
        try:
            await self.send(cmd, key[1], body)
            return await asyncio.wait_for(future, timeout)
        finally:
            self.waiting.pop(key, None)

    async def receive(self):
        while True:
            cmd, status, seq, body = await wire.read_packet(self.reader)
            if cmd & wire.RESPONSE:
                waiter = self.waiting.get((cmd, seq))
                if waiter and not waiter.done():
                    waiter.set_result(status)
            elif cmd == wire.PING:
                await self.send(cmd | wire.RESPONSE, seq)
            elif cmd == wire.UNBIND:
                await self.send(cmd | wire.RESPONSE, seq)
                return
            elif cmd == wire.DELIVER:
                try:
                    msg = wire.parse(body)
                    if status or len(self.outstanding) >= 16 or msg.imsi in self.outstanding:
                        raise ValueError("not accepted")
                except ValueError:
                    await self.send(cmd | wire.RESPONSE, seq, b"\0", 8)
                    continue
                await self.send(cmd | wire.RESPONSE, seq, b"\0")
                self.outstanding.add(msg.imsi)
                self.work.put_nowait((msg, time.monotonic()))
                del msg, body
            elif cmd != wire.ALERT:
                await self.send(wire.RESPONSE, seq, status=3)

    async def send_answer(self, imsi, text):
        try:
            body = wire.reply(imsi, text)
            status = await self.request(wire.SUBMIT, body, timeout=45)
            if status:
                log.warning("MSC declined reply, no automatic financial retry")
            else:
                log.info("MSC confirmed reply")
        except (TimeoutError, OSError):
            log.warning("No delivery confirmation. Do not repeat a sale.")
        finally:
            self.outstanding.discard(imsi)

    async def worker(self):
        # A handset that goes offline during a reply must not stop the next line.
        async with asyncio.TaskGroup() as deliveries:
            while True:
                msg, received = await self.work.get()
                text = None
                if time.monotonic() - received < 20:
                    text = await asyncio.to_thread(self.service.answer, msg)
                if text is None:
                    self.outstanding.discard(msg.imsi)
                else:
                    deliveries.create_task(self.send_answer(msg.imsi, text))
                del msg, text

    async def heartbeat(self):
        while True:
            await asyncio.sleep(25)
            if await self.request(wire.PING):
                raise ConnectionError("heartbeat")

    async def run(self, password):
        self.sequence = 1
        await self.send(wire.BIND, 1, wire.bind("ratel555", password))
        cmd, status, seq, _ = await asyncio.wait_for(wire.read_packet(self.reader), 5)
        if (cmd, status, seq) != (wire.BIND | wire.RESPONSE, 0, 1):
            raise ConnectionError("bind refused")
        log.info("bound to local MSC")
        tasks = [asyncio.create_task(fn()) for fn in (self.receive, self.worker, self.heartbeat)]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                job.result()
        finally:
            for job in tasks:
                job.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


class PrivateApi(PayApi):
    """HTTPS directly to a configured origin. Never follow redirects or log URLs."""

    def _call(self, method, path, body=None, extra=None, timeout=6):
        origin = urlsplit(self.base)
        con = http.client.HTTPSConnection(
            origin.hostname, origin.port, timeout=timeout, context=self.ctx
        )
        try:
            auth = "Bearer " + self.key
            if origin.path == "/_legacy555":
                # Only the billing proxy holds the upstream application keys.
                auth = "Basic " + base64.b64encode(("legacy555:" + self.key).encode()).decode()
                path = origin.path + path
            headers = {
                "Authorization": auth,
                "Content-Type": "application/json",
                **(extra or {}),
            }
            data = None if body is None else json.dumps(body).encode()
            con.request(method, path, data, headers)
            response = con.getresponse()
            raw = response.read(256 * 1024 + 1)
            if len(raw) > 256 * 1024 or 300 <= response.status < 400:
                return 0, {}
            if response.status >= 400 and response.getheader("Content-Type", "").startswith(
                "text/html"
            ):
                return response.status, {}
            return response.status, json.loads(raw or b"{}")
        except (OSError, http.client.HTTPException, ValueError):
            log.warning("upstream request unavailable")
            return 0, {}
        finally:
            con.close()


def credential(name):
    if "CREDENTIALS_DIRECTORY" in os.environ:
        leaf = "smpp" if name == "SMPP_PASSWORD" else "bridge"
        path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / leaf
    else:
        path = Path(os.environ[name + "_FILE"])
    return path.read_text().strip()


def api(name):
    base = os.environ[name + "_URL"]
    key = credential(name + "_KEY")
    url = urlsplit(base)
    if (
        not key
        or url.scheme != "https"
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or url.path not in ("", "/", "/_legacy555")
    ):
        raise ValueError("expected a private HTTPS service origin and credential")
    return PrivateApi(base, key)


async def run():
    service = SelfCare(api("RATEL_LINK"), api("RATEL_PAY"))
    password = credential("SMPP_PASSWORD")
    wire.bind("ratel555", password)
    while True:
        try:
            reader, writer = await asyncio.wait_for(asyncio.open_connection("127.0.0.1", 2775), 5)
            try:
                await Connection(reader, writer, service).run(password)
            finally:
                writer.close()
                await writer.wait_closed()
        except (ValueError, OSError, EOFError):
            log.warning("MSC session unavailable")
        await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
