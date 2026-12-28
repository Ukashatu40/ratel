"""Synthetic tests on server two. The synthetic UA checks its own received RTP."""

import asyncio
import audioop
import json
import math
import os
import select
import socket
import struct
import sys
import threading
import time
import uuid
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from decoder import Decoder
from sip import UA, h1, in_dialog, invite, reply_to

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from media import FILES, MinuteWarnings, Relay
from server import BIND, Announcer, session

UE = "127.0.0.21"
PROXY = ("127.0.0.20", 6060)
HOME = "2342064739521"
AWAY = "2348000000099"
IDS = "2342064739501"
IDENT = f"sip:{IDS}@ims.example.test"


class Policy(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        assert self.path == "/v1/pay/calls/interconnect"
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        assert data == {"caller": IDS}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"allow")


def report(*parts):
    sys.stdout.write(" ".join(map(str, parts)) + "\n")


def recv(ua, cid):
    deadline = time.monotonic() + 9
    while time.monotonic() < deadline:
        m = ua.recv(max(0.05, deadline - time.monotonic()))
        if not m:
            break
        if h1(m, "call-id") == cid and not m["first"].startswith("SIP/2.0 100"):
            return m
    raise AssertionError("SIP timeout")


def dial(number, codec="AMR-WB", extra=""):
    rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    rx.bind((UE, 0))
    rx.setblocking(False)
    pt = "104" if codec == "AMR-WB" else "102"
    enc = codec + ("/16000" if pt == "104" else "/8000")
    body = session(UE, rx.getsockname()[1], pt, enc, "sendrecv", f"a=fmtp:{pt} octet-align=1\r\n")
    uri = f"sip:{number}@127.0.0.20:6060"
    cid, branch, tag = invite(phone, PROXY, uri, IDENT, IDENT, body, extra)

    def signal(method, to):
        phone.send(
            "\r\n".join(
                [
                    f"{method} {uri} SIP/2.0",
                    f"Via: SIP/2.0/UDP {UE}:6061;branch={branch}",
                    "Max-Forwards: 70",
                    f"From: <{IDENT}>;tag={tag}",
                    f"To: {to}",
                    f"Call-ID: {cid}",
                    f"CSeq: 1 {method}",
                    "Content-Length: 0",
                    "",
                    "",
                ]
            ),
            PROXY,
        )

    return rx, cid, signal, uri, tag


def failed(
    number, code, cause=None, clip=None, codec="AMR-WB", extra="", cancel=False, prior=False
):
    rx, cid, signal, uri, _ = dial(number, codec, extra)
    with rx:
        if number not in ("2342064739901", "2342064739902"):
            dest = carrier if number == AWAY else handset
            req = recv(dest, cid)
            assert req["first"].startswith("INVITE ")
            if prior:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as source:
                    source.bind((dest.ip, 0))
                    body = session(dest.ip, source.getsockname()[1], "8", "PCMA/8000", "sendonly")
                    reply_to(req, 183, "Session Progress", dest, "peer", body)
                    early = recv(phone, cid)
                    assert early["first"].startswith("SIP/2.0 183") and early["body"]
                    connected_media(rx, source, req, codec, early=True)
            reason = "Failed" + (f'\r\nReason: Q.850;cause={cause};text="lab"' if cause else "")
            reply_to(req, code, reason, dest, "peer")
        m = recv(phone, cid)
        if clip:
            assert m["first"].startswith("SIP/2.0 183"), (clip, m["first"])
            assert f"{codec}/" in m["body"] and "a=sendonly" in m["body"], m["body"]
            decoder = Decoder(codec)
            data = []
            deadline = time.monotonic() + 8
            rx.settimeout(0.18)
            phone.sock.setblocking(False)
            while time.monotonic() < deadline:
                try:
                    pkt, addr = rx.recvfrom(2048)
                    assert addr[0] == "127.0.0.5", addr
                    data.append(decoder.read(pkt))
                except TimeoutError:
                    pass
                if cancel and len(data) == 38:
                    signal("CANCEL", f"<{uri}>")
                    code = 487
                    first = recv(phone, cid)
                    second = recv(phone, cid)
                    assert any(
                        "200" in q["first"] and "CANCEL" in h1(q, "cseq") for q in (first, second)
                    )
                    m = next(q for q in (first, second) if "INVITE" in h1(q, "cseq"))
                    break
                if select.select([phone.sock], [], [], 0)[0]:
                    m = recv(phone, cid)
                    break
            else:
                m = recv(phone, cid)
            decoder.close()
            if cancel:
                time.sleep(0.12)
                rx.setblocking(False)
                n = 0
                try:
                    while rx.recv(2048):
                        n += 1
                except BlockingIOError:
                    pass
                assert n <= 5, n
                report("PASS cancellation stopped playback, no answer, residual frames", n)
            else:
                analyse(clip, codec, data, decoder)
        else:
            rx.settimeout(0.04)
            try:
                rx.recv(2048)
            except TimeoutError:
                pass
            else:
                raise AssertionError("unexpected local media")
        # Kamailio's default tm mapping changes 503 to 500 for all paths.
        expected = 500 if code == 503 else code
        assert m["first"].startswith(f"SIP/2.0 {expected} "), (number, code, m["first"])
        assert h1(m, "cseq").endswith("INVITE")
        signal("ACK", h1(m, "to"))
        report(
            "PASS", ("off-net" if number == AWAY else "local"), code, clip or "pass-through", codec
        )


def analyse(clip, codec, frames, decoder):
    with wave.open(str(FILES / (clip + ".wav"))) as f:
        expected = f.readframes(f.getnframes())
    ref = [audioop.rms(expected[i : i + 640], 2) for i in range(0, len(expected), 640)]
    actual = [audioop.rms(x, 2) for x in frames]

    def score(a, b):
        return sum(x * y for x, y in zip(a, b, strict=False)) / math.sqrt(
            max(1, sum(x * x for x in a) * sum(y * y for y in b))
        )

    sim = max(score(ref[max(-lag, 0) :], actual[max(lag, 0) :]) for lag in range(-4, 5))
    report(
        "received",
        clip,
        len(actual),
        "/",
        len(ref),
        "frames, speech similarity",
        round(sim, 3),
        "RTP gaps",
        decoder.lost,
    )
    assert len(actual) >= len(ref) - 4 and sim > 0.78 and decoder.lost <= 1
    if clip == "unreachable" and codec == "AMR-WB":
        with wave.open("/tmp/decoded.wav", "wb") as f:  # noqa: S108 - isolated container tmpfs
            f.setparams((1, 2, decoder.rate, 0, "NONE", ""))
            f.writeframes(b"".join(frames))


def check_sms():
    cid = uuid.uuid4().hex
    data = "synthetic SMS only"
    phone.send(
        "\r\n".join(
            [
                f"MESSAGE sip:{HOME}@ims.example.test SIP/2.0",
                f"Via: SIP/2.0/UDP {UE}:6061;branch=z9hG4bK{cid[:9]}",
                "Max-Forwards: 70",
                f"From: <{IDENT}>;tag=synthetic",
                f"To: <sip:{HOME}@ims.example.test>",
                f"Call-ID: {cid}",
                "CSeq: 1 MESSAGE",
                "Content-Type: text/plain",
                f"Content-Length: {len(data)}",
                "",
                data,
            ]
        ),
        PROXY,
    )
    m = recv(handset, cid)
    assert m["body"] == data and m["first"].startswith("MESSAGE ")
    reply_to(m, 202, "Accepted", handset, "msg")
    assert recv(phone, cid)["first"].startswith("SIP/2.0 202")
    report("PASS synthetic SIP MESSAGE unchanged")


def connect(codec):
    rx, cid, _, _, tag = dial(AWAY, codec)
    tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    tx.bind((carrier.ip, 0))
    req = recv(carrier, cid)
    assert "PCMA/8000" in req["body"]
    answer = session(carrier.ip, tx.getsockname()[1], "8", "PCMA/8000", "sendrecv")
    reply_to(req, 200, "OK", carrier, "live", answer)
    ok = recv(phone, cid)
    assert ok["first"].startswith("SIP/2.0 200") and codec + "/" in ok["body"]
    in_dialog(phone, "ACK", 1, ok, cid, tag, IDENT, True)
    assert recv(carrier, cid)["first"].startswith("ACK ")
    return rx, tx, cid, tag, ok, req


def finish(rx, tx, cid, tag, ok, req):
    in_dialog(phone, "BYE", 2, ok, cid, tag, IDENT, True)
    bye = recv(carrier, cid)
    assert bye["first"].startswith("BYE ")
    reply_to(bye, 200, "OK", carrier, "live")
    assert recv(phone, cid)["first"].startswith("SIP/2.0 200")
    rx.close()
    tx.close()
    report("PASS successful call used original trunk, ACK and BYE completed")


def receive_warning(rx, tx, codec):
    d = Decoder(codec)
    frames = []
    rx.settimeout(0.30)
    while len(frames) < 160:
        try:
            pkt, addr = rx.recvfrom(2048)
        except TimeoutError:
            break
        assert addr[0] == "127.0.0.3"
        frames.append(d.read(pkt))
    d.close()
    analyse("minute", codec, frames, d)
    assert not select.select([tx], [], [], 0.03)[0], "warning leaked to callee"
    report("PASS one warning reached caller only, no callee packets")


def connected_media(rx, tx, req, codec, early=False):
    import re

    port = int(re.search(r"m=audio (\d+)", req["body"])[1])
    target = ("127.0.0.2", port)
    dec = Decoder(codec)
    frames = []
    # Normal synthetic PCMA speech path remains usable after answer.
    for i in range(20):
        tone = struct.pack(
            "<160h", *[round(6000 * math.sin(math.tau * 500 * x / 8000)) for x in range(160)]
        )
        tx.sendto(
            struct.pack("!BBHII", 128, 8, i, i * 160, 4921) + audioop.lin2alaw(tone, 2), target
        )
        time.sleep(0.02)
    rx.settimeout(0.09)
    while True:
        try:
            pkt, _ = rx.recvfrom(2048)
        except TimeoutError:
            break
        frames.append(dec.read(pkt))
    dec.close()
    assert len(frames) >= 16 and max(audioop.rms(f, 2) for f in frames) > 1000
    report(
        "PASS carrier early audio forwarded" if early else "PASS ordinary answered audio forwarded",
        len(frames),
        "frames",
    )


async def warnings_and_answer():
    check = MinuteWarnings(Relay(2224))
    check.answered("disabled", "caller", 60, paid_limit=True)
    assert not check.pending
    check.enabled = True
    check.answered("unlimited", "caller", 0, paid_limit=True)
    check.answered("safety", "caller", 120)
    assert not check.pending
    check.answered("short", "caller", 61, paid_limit=True)
    check.end("short")
    assert not check.pending
    report("PASS disabled, unlimited, infrastructure timeout, early release excluded")
    for codec in ("AMR-WB", "AMR"):
        call = await asyncio.to_thread(connect, codec)
        rx, tx, cid, tag, _, req = call
        assert not select.select([rx], [], [], 0.07)[0]
        if codec == "AMR":
            await asyncio.to_thread(connected_media, rx, tx, req, codec)
        else:
            start = time.monotonic()
            check.answered(cid, tag, 61, paid_limit=True)
            check.answered(cid, tag, 61, paid_limit=True)
            await asyncio.sleep(0.55)
            assert not select.select([rx, tx], [], [], 0.04)[0]
            await asyncio.wait_for(check.pending[cid], 1.3)
            assert 0.9 <= time.monotonic() - start < 1.85
            await asyncio.to_thread(receive_warning, rx, tx, codec)
            check.end(cid)
        await asyncio.to_thread(finish, *call)


def trials():
    failed(HOME, 486, 17, "busy", "AMR")
    failed(HOME, 480, 20, "unreachable", cancel=True)
    failed(AWAY, 480, 20, prior=True)
    report("PASS no duplicate prompt after carrier early SDP")
    failed("2342064739901", 402, clip="airtime")
    failed("2342064739902", 402)
    report("PASS airtime prompt requires explicit simulated limit mode")
    failed("2342064739900", 480, 20)
    failed("112", 480, 20)
    failed("112", 503)
    failed("2342064739900", 503)
    failed(HOME, 503, clip="network")
    failed("199", 480, 20)
    report("PASS emergency numbers bypass, baseline 503 mapping unchanged")
    failed(HOME, 480, 20, extra="Require: 100rel")
    failed(HOME, 603)
    failed(HOME, 480, 20, extra="Require: Precondition")
    report("PASS required 100rel, preconditions and decline bypass")
    failed(HOME, 402, extra="X-Announcement: airtime")
    failed(HOME, 487)
    report("PASS external 402 and cancelled call bypass")
    failed(HOME, 500, clip="network")
    failed(HOME, 480, clip="network", extra="Reason: Q.850;cause=20")
    failed(HOME, 486, clip="network")
    failed(HOME, 480, 20, "unreachable", "AMR")
    failed(HOME, 408, clip="network")
    failed(HOME, 484, 28, "invalid")
    failed(AWAY, 486, 17, "busy")
    failed(HOME, 480, 19, "no_answer", "AMR")
    failed(AWAY, 404, 1, "invalid", "AMR")
    failed(AWAY, 480, 19, "no_answer")
    failed(AWAY, 480, 20, "unreachable")


async def main():
    global phone, carrier, handset
    assert __debug__ and os.getuid() != 0
    assert (
        os.listdir("/sys/class/net") == ["lo"]
        and not Path("/proc/net/route").read_text().splitlines()[1:]
    )
    assert "CALL_CHARGING_FROM" not in os.environ
    report("PASS loopback only, no routes, no real billing")
    server = HTTPServer(("127.0.0.1", 8090), Policy)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    phone = UA(UE, 6061)
    carrier = UA("127.0.0.50", 5060)
    handset = UA("127.0.0.60", 5060)
    tr, app = await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: Announcer(Relay(), enabled=True), local_addr=BIND
    )
    try:
        await asyncio.to_thread(check_sms)
        await warnings_and_answer()
        await asyncio.to_thread(trials)
        assert not app.active
        app.enabled = False
        await asyncio.to_thread(failed, HOME, 480, 20)
        report("PASS disabled private service returns original failure")
        tr.close()
        await asyncio.sleep(0.1)
        start = time.monotonic()
        await asyncio.to_thread(failed, HOME, 486, 17)
        assert time.monotonic() - start < 2
        report("PASS absent announcement service returned original 486 in under two seconds")
    finally:
        tr.close()
        for ua in (phone, carrier, handset):
            ua.sock.close()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    asyncio.run(main())
