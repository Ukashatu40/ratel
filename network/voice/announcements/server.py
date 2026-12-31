"""Private SIP announcement endpoint for failed calls. No path can answer an INVITE."""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import os
import re
import secrets
import socket
import sys

from media import Relay, lengths

CODES = {
    "unreachable": {480},
    "busy": {486, 600},
    "no_answer": {408, 480, 486},
    "invalid": {404, 484},
    "network": {404, 408, 480, 484, 486, 500, 502, 503, 504},
    "airtime": {402},
}
REASONS = {
    402: "Payment Required",
    404: "Not Found",
    408: "Request Timeout",
    480: "Temporarily Unavailable",
    484: "Address Incomplete",
    486: "Busy Here",
    500: "Server Internal Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
    504: "Server Time-out",
    600: "Busy Everywhere",
}
BIND = ("127.0.0.1", 5097)
# The production service lives on the private IMS bridge. Never bind on the host.
IMS_BIND = ("172.22.0.43", 5097)
IMS_PEER = ("172.22.0.20", 6060)
IMS_ANCHOR = "172.22.0.16"
IMS_PORTS = range(49000, 50001)
TRUSTED = ("127.0.0.20", 6060)
MEDIA_IP = "127.0.0.21"
MAX_DIALOGS = 64


def parse(packet):
    if len(packet) > 16384 or b"\x00" in packet:
        raise ValueError
    head, body = packet.decode().split("\r\n\r\n", 1)
    start, *lines = head.split("\r\n")
    method, uri, version = start.split()
    if version != "SIP/2.0" or method not in ("INVITE", "CANCEL", "ACK"):
        raise ValueError
    headers = {}
    for line in lines:
        k, v = line.split(":", 1)
        headers.setdefault(k.strip().lower(), []).append(v.strip())
    for k in ("to", "from", "call-id", "cseq", "content-length"):
        if len(headers[k]) != 1:
            raise ValueError
    if int(headers["content-length"][0]) != len(body.encode()):
        raise ValueError
    seq, m = headers["cseq"][0].split()
    if m != method or not seq.isdigit():
        raise ValueError
    branch = re.search(r"(?:^|;)branch=([^;, ]+)", headers["via"][0])
    if not branch:
        raise ValueError
    return (headers["call-id"][0], seq, branch[1]), method, uri, headers, body


def response(h, tag, status, phrase, sdp="", local=BIND):
    lines = [f"SIP/2.0 {status} {phrase}"]
    for k in ("via", "record-route", "from", "call-id", "cseq"):
        for v in h.get(k, []):
            lines.append(f"{k}: {v}")
    to = h["to"][0]
    lines.append("To: " + to + ("" if ";tag=" in to else ";tag=" + tag))
    if sdp:
        lines.extend(
            [f"Contact: <sip:notice@{local[0]}:{local[1]}>", "Content-Type: application/sdp"]
        )
        if "supported" in ",".join(h.get("p-early-media", [])).lower():
            lines.append("P-Early-Media: sendonly")
    lines.append(f"Content-Length: {len(sdp.encode())}")
    return ("\r\n".join(lines) + "\r\n\r\n" + sdp).encode()


def safe_offer(h, body, *, anchor=MEDIA_IP):
    # Trust only a single anchored RTP/AVP audio endpoint from the IMS relay.
    # Rebuild the offer. Ignore untrusted ICE candidates and alternate addresses.
    if h.get("content-type", [""])[0].lower() != "application/sdp":
        return None
    lines = body.splitlines()
    conns = [line for line in lines if line.startswith("c=")]
    if not conns or len(conns) > 2 or set(conns) != {"c=IN IP4 " + anchor}:
        return None
    media = [line for line in lines if line.startswith("m=")]
    if len(media) != 1:
        return None
    m = re.fullmatch(r"m=audio (\d+) RTP/AVP ([0-9 ]+)", media[0])
    if not m or not 1024 <= int(m[1]) <= 65534:
        return None
    if anchor == IMS_ANCHOR and int(m[1]) not in IMS_PORTS:
        return None
    if any(x in lines for x in ("a=inactive", "a=sendonly")):
        return None
    for pt in m[2].split():
        if not 96 <= int(pt) <= 127:
            continue
        for codec in ("AMR-WB/16000", "AMR/8000"):
            if not any(
                x.upper() in (f"A=RTPMAP:{pt} {codec}", f"A=RTPMAP:{pt} {codec}/1") for x in lines
            ):
                continue
            fmt = [x for x in lines if x.startswith(f"a=fmtp:{pt} ")]
            if len(fmt) != 1:
                continue
            options = [v.strip().lower() for v in fmt[0].split(" ", 1)[1].split(";")]
            if "octet-align=1" not in options or any(
                x.startswith(("mode-set=", "crc=1", "robust-sorting=1", "interleaving="))
                for x in options
            ):
                continue
            return session(
                anchor, int(m[1]), pt, codec, "sendrecv", f"a=fmtp:{pt} octet-align=1\r\n"
            )
    return None


def session(ip, port, pt, codec, direction, fmt=""):
    return (
        f"v=0\r\no=- 1 1 IN IP4 {ip}\r\ns=-\r\nc=IN IP4 {ip}\r\nt=0 0\r\n"
        f"m=audio {port} RTP/AVP {pt}\r\na=rtpmap:{pt} {codec}\r\n"
        f"{fmt}a={direction}\r\na=ptime:20\r\n"
    )


class Announcer(asyncio.DatagramProtocol):
    def __init__(self, relay, *, enabled=False, source=TRUSTED, anchor=MEDIA_IP):
        # Fixed deployment configuration only. Signalling and media never learn
        # their trusted peer from an INVITE or a forwarded header.
        self.live = source == IMS_PEER and anchor == IMS_ANCHOR
        self.local = IMS_BIND if self.live else BIND
        if not self.live and (source != TRUSTED or anchor != MEDIA_IP):
            raise ValueError("Unknown SIP peer or media anchor")
        allowed = ipaddress.IPv4Address(anchor)
        if (
            not allowed.is_private
            or allowed.is_multicast
            or allowed.is_unspecified
            or allowed.is_link_local
        ):
            raise ValueError("An explicit private relay address is required")
        self.anchor = str(allowed)
        self.source = source
        self.relay = relay
        self.enabled = enabled
        self.seconds = lengths()
        self.active = {}
        self.done = {}

    def connection_made(self, transport):
        self.transport = transport

    def send(self, packet):
        self.transport.sendto(packet, self.source)

    def finish(self, key, final):
        self.active.pop(key, None)
        self.done[key] = final
        self.send(final)
        asyncio.get_running_loop().call_later(32, self.done.pop, key, None)

    def datagram_received(self, packet, addr):
        if addr != self.source:
            return
        try:
            key, method, uri, h, body = parse(packet)
        except (ValueError, IndexError, KeyError):
            return
        if method == "ACK":
            return
        if method == "CANCEL":
            if key in self.active:
                entry = self.active[key]
                entry["task"].cancel()
                self.send(response(h, entry["tag"], 200, "OK"))
                self.finish(
                    key, response(entry["headers"], entry["tag"], 487, "Request Terminated")
                )
            else:
                self.send(response(h, secrets.token_hex(8), 481, "Call Does Not Exist"))
            return
        if key in self.done:
            self.send(self.done[key])
            return
        if key in self.active:
            self.send(self.active[key]["latest"])
            return
        tag = secrets.token_hex(8)
        local = re.escape(f"{self.local[0]}:{self.local[1]}")
        match = re.fullmatch(r"sip:([a-z_]+)-(\d{3})@" + local, uri)
        if (
            not match
            or int(match[2]) not in CODES.get(match[1], set())
            or (self.live and match[1] == "airtime")
        ):
            self.send(response(h, tag, 403, "Forbidden"))
            return
        code = int(match[2])
        final = response(h, tag, code, REASONS[code])
        if not self.enabled or len(self.active) >= MAX_DIALOGS or len(self.done) >= 4096:
            self.send(final)
            return
        try:
            offer = safe_offer(h, body, anchor=self.anchor)
        except (ValueError, IndexError):
            offer = None
        if not offer:
            self.send(final)
            return
        entry = {"tag": tag, "headers": h, "latest": response(h, tag, 100, "Trying")}
        self.active[key] = entry
        self.send(entry["latest"])
        entry["task"] = asyncio.create_task(self.announce(key, entry, offer, match[1], final))

    async def announce(self, key, entry, offer, name, final):
        # Never reuse a subscriber Call-ID or a trunk session, even on retry.
        cid = "announcement-" + secrets.token_hex(16)
        tag = entry["tag"]
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
                sink.bind(("127.0.0.1", 0))
                await self.relay.command(
                    "offer",
                    cid,
                    tag,
                    sdp=offer,
                    direction=["core", "trunk"],
                    flags=["trust-address"],
                    replace=["origin", "session-connection"],
                    codec={"mask": ["all"], "transcode": ["PCMA"]},
                )
                ans = await self.relay.command(
                    "answer",
                    cid,
                    tag,
                    **{
                        "to-tag": "prompt",
                        "sdp": session(
                            "127.0.0.1", sink.getsockname()[1], "8", "PCMA/8000", "sendonly"
                        ),
                        "flags": ["trust-address"],
                        "replace": ["origin", "session-connection"],
                    },
                )
                sdp = ans["sdp"]
                if "AMR" not in sdp.upper() or "a=sendonly" not in sdp or "m=audio 0 " in sdp:
                    raise ValueError("no speech codec")
                entry["latest"] = response(
                    entry["headers"], tag, 183, "Session Progress", sdp, self.local
                )
                self.send(entry["latest"])
                # Allow setup time before the leading silence in each WAV.
                await asyncio.sleep(0.25)
                await self.relay.play(cid, tag, name)
                await asyncio.sleep(self.seconds[name] + 0.12)
        except (OSError, TimeoutError, RuntimeError, IndexError, KeyError, ValueError) as exc:
            logging.warning("announcement unavailable %s", type(exc).__name__)
        finally:
            if self.active.get(key) is entry:
                self.finish(key, final)
            with contextlib.suppress(
                OSError, TimeoutError, RuntimeError, IndexError, KeyError, ValueError
            ):
                await self.relay.command("delete", cid, tag, **{"delete delay": 0})


async def main():
    if os.getuid() == 0 or "CALL_CHARGING_FROM" in os.environ:
        raise SystemExit("Run unprivileged without billing settings")
    if sys.argv[1:] == ["--isolated-trial"] and os.listdir("/sys/class/net") == ["lo"]:
        local, source, anchor = BIND, TRUSTED, MEDIA_IP
    elif sys.argv[1:] == ["--ims"] and os.environ.get("RATEL_VOICE_MODE") == "failure-only":
        local, source, anchor = IMS_BIND, IMS_PEER, IMS_ANCHOR
    else:
        raise SystemExit("Explicit announcement profile required")
    loop = asyncio.get_running_loop()
    tr, _ = await loop.create_datagram_endpoint(
        lambda: Announcer(Relay(), enabled=True, source=source, anchor=anchor), local_addr=local
    )
    try:
        logging.info("private announcement endpoint ready")
        await asyncio.Future()
    finally:
        tr.close()


if __name__ == "__main__":
    asyncio.run(main())
