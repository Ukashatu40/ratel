"""Isolated SGsAP MME/handset simulator for the patched MSC. All identities are fixtures."""

import asyncio
import os
import re
import socket
import sqlite3
import sys
from pathlib import Path

import legacy_smpp as wire
from legacy_555 import Connection, SelfCare

TEST_ID = "999700000000001"
TEST_LINE = "2348000000001"


def bcd(digits):
    if len(digits) % 2:
        digits += "f"
    return bytes.fromhex("".join(digits[i + 1] + digits[i] for i in range(0, len(digits), 2)))


def lv(data):
    return bytes([len(data)]) + data


def tlv(tag, data):
    return bytes([tag]) + lv(data)


def unpack(data, n):
    word = int.from_bytes(data, "little")
    return wire.decode(bytes((word >> (7 * i)) & 127 for i in range(n)), 0)


def pack(data):
    return sum(c << (7 * i) for i, c in enumerate(data)).to_bytes(
        (7 * len(data) + 7) // 8, "little"
    )


def read_sms(rp):
    assert rp[0] == 1
    tp = rp[5 + rp[2] :]
    assert tp[1] == 3 and tp[3:5] == bcd("555")
    return unpack(tp[15:], tp[14])


class Handset:
    def __init__(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM, 132)
        self.socket.settimeout(5)
        self.socket.connect(("127.0.0.1", 29118))
        self.identity = tlv(1, bcd("9" + TEST_ID))
        domain = "mmec01.mmegi0001.mme.epc.mnc070.mcc999.3gppnetwork.org"
        self.mme = tlv(9, b"".join(lv(part.encode()) for part in domain.split(".")))

    def send(self, kind, ies=b""):
        self.socket.sendall(bytes([kind]) + self.identity + ies)

    def receive(self):
        buf = self.socket.recv(2048)
        assert buf, "MSC closed SGs"
        kind = buf[0]
        values = {}
        pos = 1
        while pos < len(buf):
            n = buf[pos + 1]
            values[buf[pos]] = buf[pos + 2 : pos + 2 + n]
            pos += 2 + n
        if kind in (1, 7, 10):
            assert values[1] == self.identity[2:]
        return kind, values

    def attach(self):
        self.send(9, self.mme + tlv(10, b"\1") + tlv(4, bytes.fromhex("99f9070001")))
        kind, ies = self.receive()
        assert kind == 10, ("location update", kind, list(ies))
        if 14 in ies:
            self.send(12)

    def uplink(self, cp):
        self.send(8, tlv(22, cp))

    def message(self, text, seq, to="555", expect_reply=True, expect_error=False):
        data = wire.encode(text)
        packed = pack(data)
        tp = bytes([1, seq, len(to), 0x81]) + bcd(to) + bytes([0, 0, len(data)]) + packed
        rp = bytes([0, seq, 0]) + lv(b"\x81" + bcd("123")) + lv(tp)
        self.uplink(b"\x09\x01" + lv(rp))
        ack = 0
        response = None
        for _ in range(15):
            kind, ies = self.receive()
            if kind == 1:
                self.send(6, tlv(32, b"\x02"))
            elif kind == 7:
                cp = ies[22]
                if cp[1] == 4:
                    if response is not None:
                        break
                    continue
                assert cp[1] == 1, ("CP error", cp[1])
                ident = bytes([cp[0] ^ 128])
                self.uplink(ident + b"\x04")
                rp = cp[3:]
                if rp[0] == 3:
                    assert not expect_error, "MSC acknowledged an unhandled request"
                    ack += 1
                    if not expect_reply:
                        return
                elif rp[0] == 1:
                    response = read_sms(rp)
                    self.uplink(ident + b"\x01\x02\x02" + rp[1:2])
                elif rp[0] == 5 and expect_error:
                    assert not ack and response is None
                    return
                else:
                    raise AssertionError(("RP failure", rp[0], rp[3] if len(rp) > 3 else 0))
            elif kind == 27:
                if response is not None:
                    break
            else:
                raise AssertionError(("unexpected SGs", kind))
        assert ack == 1 and response is not None
        return response


class Fixture:
    def __init__(self):
        self.requests = 0

    def _call(self, method, path, **kwargs):
        assert method == "GET" and path == "/v1/lines/" + TEST_ID
        self.requests += 1
        return 200, {"status": "active", "msisdn": TEST_LINE}

    def balance_pages(self, number, sms):
        assert number == TEST_LINE and sms
        return ["Airtime N500. No data bundle"]


async def restart_check(ue, pay, confirmation):
    """Start the actual entry point using disposable, private credentials."""
    env = {k: os.environ[k] for k in ("PATH", "PYTHONPATH", "SSL_CERT_FILE", "HOME")}
    env.update(RATEL_LINK_URL=pay.link.base, RATEL_PAY_URL=pay.base)
    credentials = Path("temporary-credentials")
    credentials.mkdir(mode=0o700)
    (credentials / "bridge").write_text(pay.key)
    (credentials / "smpp").write_text(os.environ["SMPP_PASSWORD"])
    env["CREDENTIALS_DIRECTORY"] = str(credentials.resolve())
    pay.provisioned = False
    with Path("bridge.log").open("xb") as log:
        child = await asyncio.create_subprocess_exec(
            sys.executable, "-B", "-u", "-m", "legacy_555", env=env, stdout=log, stderr=log
        )
        try:
            for _ in range(50):
                if b"bound to local MSC" in Path("bridge.log").read_bytes():
                    break
                await asyncio.sleep(0.1)
            else:
                raise AssertionError("isolated bridge startup failed")
            for text, seq, expected in [
                ("BAL", 15, "300.00"),
                ("BUNDLE 1", 12, "YES "),
                (confirmation, 7, "No matching"),
                (pay.pin, 4, "already used"),
            ]:
                await asyncio.sleep(0.45)
                answer = await asyncio.to_thread(ue.message, text, seq)
                assert expected in answer
            pay.check(30_000, [50_000, 100_000, -100_000, -10_000, -10_000], 4_000_000_000)
            print("Standalone restart, fresh BAL and financial replay checks passed")  # noqa: T201
        finally:
            if child.returncode is None:
                child.terminate()
            await child.wait()


async def trial():
    assert Path("/sys/class/net/lo").exists()
    fixture = Fixture()
    pay = fixture
    if os.environ.get("DATABASE_URL"):
        from billing import Billing

        pay = Billing()
    service = SelfCare(fixture if pay is fixture else pay.link, pay)
    reader, writer = await asyncio.open_connection("127.0.0.1", 2775)
    conn = Connection(reader, writer, service)
    process = asyncio.create_task(conn.run(os.environ["SMPP_PASSWORD"]))
    try:
        await asyncio.sleep(0.2)
        if process.done():
            process.result()
        print("MSC bound")  # noqa: T201
        ue = Handset()
        try:
            await asyncio.to_thread(ue.attach)
            print("SGs location update accepted")  # noqa: T201
            await asyncio.sleep(0.3)
            response = await asyncio.to_thread(ue.message, "bAl", 1)
            assert response.startswith("Airtime N500") and "No data bundle" in response
            print("Real OsmoMSC SGs uplink, 555 SMPP and SGs reply passed")  # noqa: T201
            await asyncio.sleep(0.3)
            await asyncio.to_thread(ue.message, "test", 2, "5551", False)
            assert (fixture.requests if pay is fixture else len(pay.lookups)) == 1
            with sqlite3.connect("file:sms.db?mode=ro", uri=True) as db:
                assert db.execute("SELECT count(*) FROM SMS WHERE dest_addr='555'").fetchone() == (
                    0,
                )
                assert db.execute("SELECT count(*) FROM SMS WHERE dest_addr='5551'").fetchone() == (
                    1,
                )
            print("Exact 555 bypassed storage and 5551 stayed on normal path")  # noqa: T201
            if pay is not fixture:

                async def send(text, seq):
                    await asyncio.sleep(0.45)
                    return await asyncio.to_thread(ue.message, text, seq)

                answer = await send("cArD " + pay.pin, 3)
                assert "successful" in answer and "1,500" in answer
                assert "already used" in await send(pay.pin, 4)
                pay.check(150_000, [50_000, 100_000], 0)
                assert "1,500" in await send("BAL", 1)
                print("Voucher credited once and same voucher replay refused")  # noqa: T201
                assert "PLAN 2" in await send("pLaNs", 5)
                quote = await send("PLAN 2", 6)
                match = re.search(r"YES ([0-9]{6})", quote)
                assert match and "1,000" in quote
                pay.check(150_000, [50_000, 100_000], 0)
                confirmation = match[0]
                receipt = await send(confirmation, 7)
                assert "active" in receipt and "OFF" in receipt
                assert "No matching" in await send(confirmation, 8)
                pay.check(50_000, [50_000, 100_000, -100_000], 3_000_000_000)
                balance = await send("BAL", 9)
                assert "500.00" in balance and "Ratel Lite" in balance and "expires" in balance
                print("Expired line recovered, confirmed 3 GB once, final N500, renewal off")  # noqa: T201
                quote = await send("PLAN 2", 10)
                assert "Not enough" in await send(re.search(r"YES [0-9]{6}", quote)[0], 11)
                pay.check(50_000, [50_000, 100_000, -100_000], 3_000_000_000)
                print("Insufficient airtime declined without changing data or balance")  # noqa: T201
                menu = await send("PLANS", 5)
                assert "buys now" not in menu and "confirm" in menu.lower()
                quote = await send("BUNDLE 1", 12)
                first = re.search(r"YES [0-9]{8}", quote)[0]
                assert "N100" in quote and first in await send("DATA 1", 12)
                pay.check(50_000, [50_000, 100_000, -100_000], 3_000_000_000)
                assert "active" in await send(first, 13)
                assert "No matching" in await send(first, 13)
                pay.check(40_000, [50_000, 100_000, -100_000, -10_000], 3_500_000_000)
                second = re.search(r"YES [0-9]{8}", await send("BUNDLE 1", 12))[0]
                assert first != second and "No matching" in await send(first, 13)
                pay.check(40_000, [50_000, 100_000, -100_000, -10_000], 3_500_000_000)
                assert "active" in await send(second, 13)
                assert "No matching" in await send(second, 13)
                pay.check(30_000, [50_000, 100_000, -100_000, -10_000, -10_000], 4_000_000_000)
                print("Reused SMS references: two purchases, two debits, retries charged zero")  # noqa: T201
                await asyncio.sleep(0.5)
                pay.provisioned = True
                before = len(pay.lookups), conn.sequence
                await asyncio.to_thread(ue.message, "BUNDLE 1", 14, expect_reply=False)
                await asyncio.sleep(0.5)
                assert not conn.outstanding and (len(pay.lookups), conn.sequence) == (
                    before[0] + 1,
                    before[1],
                )
                pay.check(30_000, [50_000, 100_000, -100_000, -10_000, -10_000], 4_000_000_000)
                print("Signal-only stock received no reply and no debit")  # noqa: T201
            await asyncio.sleep(0.5)
            writer.close()
            await writer.wait_closed()
            await asyncio.wait_for(asyncio.gather(process, return_exceptions=True), 2)
            await asyncio.sleep(0.3)
            request = "CARD " + pay.pin if pay is not fixture else "BAL"
            await asyncio.to_thread(ue.message, request, 13, expect_error=True)
            with sqlite3.connect("file:sms.db?mode=ro", uri=True) as db:
                assert db.execute("SELECT count(*) FROM SMS WHERE dest_addr='555'").fetchone() == (
                    0,
                )
            print("Unavailable bridge rejected 555 and left no queued command")  # noqa: T201
            if pay is not fixture:
                await restart_check(ue, pay, second)
                for name in ("msc.log", "sms.db", "pg.log", "bridge.log"):
                    raw = Path(name).read_bytes().lower()
                    for item in (
                        pay.pin.encode(),
                        pack(wire.encode(pay.pin)),
                        pack(wire.encode("cArD " + pay.pin)),
                        pack(wire.encode(request)),
                    ):
                        assert item not in raw
                        assert item.hex().encode() not in raw and item.hex(" ").encode() not in raw
                print("No 555 command stored, no trial PIN in MSC or PostgreSQL logs")  # noqa: T201
        finally:
            ue.socket.close()
            if pay is not fixture:
                pay.close()
    finally:
        process.cancel()
        await asyncio.gather(process, return_exceptions=True)
        writer.close()
        await writer.wait_closed()


if __name__ == "__main__":
    asyncio.run(trial())
