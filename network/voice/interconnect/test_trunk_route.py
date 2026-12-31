#!/usr/bin/env python3
"""Runs the trunk gateway (stack/trunk) in a real Kamailio with a real rtpengine, and plays the
S-CSCF, the I-CSCF and the carrier on loopback addresses.

    sudo python3 -I test_trunk_route.py

Needs `kamailio` (tm, sl, rr, uac, rtpengine, textops, textopsx, siputils, sanity, sdpops, pv,
xlog, maxfwd, ctl, kex, corex, tmx) and `rtpengine` with AMR encoding (`rtpengine --codecs` says
"AMR: fully supported"; on Debian or Ubuntu: rtpengine-daemon and libavcodec-extra). Without them it
says so and exits 0, like the other hand-run tests here. Uses 127.0.0.2 (public side), 127.0.0.3
(IMS side), 127.0.0.19 (I-CSCF), 127.0.0.20 (S-CSCF), 127.0.0.50 and .51 (carrier), .99 (stranger).

Checks the rules of ADR 0018: what leaves for the carrier (+234 numbers, P-Asserted-Identity,
G.711 only), what reaches the IMS (tel:<msisdn>, AMR only), who is refused and how.
"""

# ruff: noqa: T201, S603, S607  (a test script run by hand: it prints its report and starts daemons)

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
INIT = HERE.parent / "stack" / "trunk" / "trunk_init.sh"
CFG = HERE.parent / "stack" / "trunk" / "kamailio_trunk.cfg"
# What the real S-CSCF's INVITE carries from inside the IMS (the first real call, 2026-12-05). It
# made the INVITE to the carrier larger than one packet; the carrier never answered the fragments.
IMS_HISTORY = (
    "Via: SIP/2.0/UDP 172.22.0.21:6100;branch=z9hG4bKpcscf1a2b3c4d5e6f\r\n"
    "Via: SIP/2.0/UDP 10.46.0.56:5060;received=10.46.0.56;rport=5060;branch=z9hG4bKphone1\r\n"
    "Record-Route: <sip:mt@172.22.0.20:6060;lr=on;ftag=aaa;did=1b2.c3d1>\r\n"
    "Record-Route: <sip:mo@172.22.0.21:6100;lr=on;ftag=aaa;rm=8;did=1b2.c3d2>\r\n"
    "Record-Route: <sip:mo@172.22.0.21:5060;transport=udp;r2=on;lr=on;ftag=aaa;did=1b2.c3d3>\r\n"
    "Supported: 100rel,timer,histinfo\r\n"
    'Accept-Contact: *;+g.3gpp.icsi-ref="urn%3Aurn-7%3A3gpp-service.ims.icsi.mmtel"\r\n'
    "P-Access-Network-Info: 3GPP-E-UTRAN-TDD; utran-cell-id-3gpp=6210000000001\r\n"
    "P-Charging-Vector: icid-value=abcdef0123456789;orig-ioi=ims.mnc002.mcc621.3gppnetwork.org\r\n"
    "User-Agent: Phone/1.0 VoLTE IMS client with a long user agent string, as handsets send\r\n"
    "Session-Expires: 1800\r\nMin-SE: 90"
)
PHONE_CONTACT = (
    '<sip:2342064730433@10.46.0.56:5060>;+sip.instance="<urn:gsma:imei:35000000-000000-0>";'
    '+g.3gpp.icsi-ref="urn%3Aurn-7%3A3gpp-service.ims.icsi.mmtel";+g.3gpp.mid-call;'
    "+g.3gpp.srvcc-alerting;+g.3gpp.ps2cs-srvcc-orig-pre-alerting;video"
)
PUB, IMS, ICSCF, SCSCF, CARRIER, CARRIER_B, STRANGER = (
    "127.0.0.2",
    "127.0.0.3",
    "127.0.0.19",
    "127.0.0.20",
    "127.0.0.50",
    "127.0.0.51",
    "127.0.0.99",
)
NG = "127.0.0.1:22240"
ALLOWED, OTHER = "2342064730433", "2342064730455"

PHONE_SDP = (
    "v=0\r\no=phone 1 1 IN IP4 172.22.0.16\r\ns=-\r\nc=IN IP4 172.22.0.16\r\nt=0 0\r\n"
    "m=audio 49170 RTP/AVP 104 102 105 100\r\n"
    "a=rtpmap:104 AMR-WB/16000/1\r\na=fmtp:104 mode-change-capability=2;max-red=0\r\n"
    "a=rtpmap:102 AMR/8000/1\r\na=fmtp:102 mode-change-capability=2;max-red=0\r\n"
    "a=rtpmap:105 telephone-event/16000\r\na=fmtp:105 0-15\r\n"
    "a=rtpmap:100 telephone-event/8000\r\na=fmtp:100 0-15\r\na=ptime:20\r\na=sendrecv\r\n"
)
CARRIER_SDP = (
    "v=0\r\no=carrier 1 1 IN IP4 127.0.0.50\r\ns=-\r\nc=IN IP4 127.0.0.50\r\nt=0 0\r\n"
    "m=audio 29976 RTP/AVP 8 101\r\na=rtpmap:8 PCMA/8000\r\na=rtpmap:101 telephone-event/8000\r\n"
    "a=fmtp:101 0-15\r\na=ptime:20\r\na=sendrecv\r\n"
)


class UA:
    def __init__(self, ip: str, port: int) -> None:
        self.ip, self.port = ip, port
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind((ip, port))
        self.sock.settimeout(3)

    def send(self, text: str, dest: tuple[str, int]) -> None:
        self.sock.sendto(text.encode(), dest)

    def recv(self, timeout: float = 3) -> dict | None:
        self.sock.settimeout(timeout)
        try:
            data, addr = self.sock.recvfrom(65535)
        except TimeoutError:
            return None
        return parse(data.decode(errors="replace"), addr)


def parse(text: str, addr: tuple[str, int]) -> dict:
    head, _, body = text.partition("\r\n\r\n")
    lines = head.split("\r\n")
    hdrs: dict[str, list[str]] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            hdrs.setdefault(k.strip().lower(), []).append(v.strip())
    return {"first": lines[0], "h": hdrs, "body": body, "addr": addr, "raw": text}


def h1(msg: dict, name: str) -> str:
    return msg["h"].get(name.lower(), [""])[0]


def reply_to(
    req: dict,
    code: int,
    reason: str,
    ua: UA,
    totag: str,
    body: str = "",
    contact: str = "",
    own_rr: bool = False,
    extra: str = "",
) -> str:
    """own_rr: the UA also record-routes, as the real S-CSCF does behind the I-CSCF.
    extra: more header lines, such as the carrier's Reason."""
    keep = ["via", "record-route", "from", "call-id", "cseq"]
    out = [f"SIP/2.0 {code} {reason}"]
    if own_rr:
        out.append(f"Record-Route: <sip:{ua.ip}:{ua.port};lr>")
    for k in keep:
        for v in req["h"].get(k, []):
            out.append(f"{k.title()}: {v}")
    to = h1(req, "to")
    out.append(f"To: {to}" + ("" if "tag=" in to else f";tag={totag}"))
    out.append(f"Contact: <{contact or f'sip:{ua.ip}:{ua.port}'}>")
    out += [x for x in extra.split("\r\n") if x]
    if body:
        out.append("Content-Type: application/sdp")
    out.append(f"Content-Length: {len(body)}")
    text = "\r\n".join(out) + "\r\n\r\n" + body
    ua.send(text, req["addr"])
    return text


def invite(
    ua: UA,
    dest: tuple[str, int],
    ruri: str,
    frm: str,
    pai: str | None,
    body: str,
    extra: str = "",
    contact: str | None = None,
) -> tuple[str, str, str]:
    cid, br, tag = uuid.uuid4().hex, "z9hG4bK" + uuid.uuid4().hex[:12], uuid.uuid4().hex[:8]
    lines = [
        f"INVITE {ruri} SIP/2.0",
        f"Via: SIP/2.0/UDP {ua.ip}:{ua.port};branch={br}",
        "Max-Forwards: 70",
        f"From: <{frm}>;tag={tag}",
        f"To: <{ruri}>",
        f"Call-ID: {cid}",
        "CSeq: 1 INVITE",
        f"Contact: {contact}" if contact else f"Contact: <sip:{ua.ip}:{ua.port}>",
    ]
    if pai:
        lines.append(f"P-Asserted-Identity: <{pai}>")
    lines += [x for x in extra.split("\r\n") if x]
    lines += ["Content-Type: application/sdp", f"Content-Length: {len(body)}"]
    ua.send("\r\n".join(lines) + "\r\n\r\n" + body, dest)
    return cid, br, tag


def in_dialog(
    ua: UA, method: str, cseq: int, final: dict, cid: str, ftag: str, frm: str, uac: bool
) -> None:
    """ACK or BYE inside a dialog, using the Record-Route set of the final response."""
    rr = [r for v in final["h"].get("record-route", []) for r in v.split(",")]
    route = list(reversed(rr)) if uac else rr
    # The hops in front of the S-CSCF (phone, P-CSCF) are not simulated: start at the first route
    # that is not one of theirs.
    while route and any(h in route[0] for h in ("172.22.0.21", "172.22.0.20")):
        route = route[1:]
    contact = re.search(r"<([^>]+)>", h1(final, "contact")).group(1)
    first = re.search(r"sip:([\d.]+):?(\d+)?", route[0])
    dest = (first.group(1), int(first.group(2) or 5060))
    lines = [
        f"{method} {contact} SIP/2.0",
        f"Via: SIP/2.0/UDP {ua.ip}:{ua.port};branch=z9hG4bK{uuid.uuid4().hex[:12]}",
        "Max-Forwards: 70",
        f"From: <{frm}>;tag={ftag}" if uac else f"From: {h1(final, 'to')}",
        f"To: {h1(final, 'to')}" if uac else f"To: {h1(final, 'from')}",
        f"Call-ID: {cid}",
        f"CSeq: {cseq} {method}",
        *[f"Route: {r.strip()}" for r in route],
        "Content-Length: 0",
    ]
    ua.send("\r\n".join(lines) + "\r\n\r\n", dest)


def vias(msg: dict) -> int:
    """Via entries, whether sent as separate headers or comma-separated in one."""
    return sum(len(v.split(",")) for v in msg["h"].get("via", []))


def codecs(sdp: str) -> list[str]:
    return [m.group(1) for m in re.finditer(r"a=rtpmap:\d+ ([^\r\n/]+)", sdp)]


def conn(sdp: str) -> str:
    m = re.search(r"c=IN IP4 ([\d.]+)", sdp)
    return m.group(1) if m else ""


FAILS: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILS.append(name)


def wait_for(ua: UA, pred, timeout: float = 4) -> dict | None:
    end = time.time() + timeout
    while time.time() < end:
        m = ua.recv(max(0.1, end - time.time()))
        if m and pred(m):
            return m
    return None


class Policy(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        assert self.path == "/v1/pay/calls/interconnect"
        who = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"allow" if who == {"caller": ALLOWED} else b"deny")


def main() -> int:
    kamailio, rtpengine = shutil.which("kamailio"), shutil.which("rtpengine")
    if not kamailio or not rtpengine:
        print("SKIP: kamailio or rtpengine not installed")
        return 0
    codec_list = subprocess.run([rtpengine, "--codecs"], capture_output=True, text=True).stdout
    if not re.search(r"AMR-WB: fully supported", codec_list):
        print("SKIP: this rtpengine cannot encode AMR-WB (install libavcodec-extra)")
        return 0

    tmp = Path(tempfile.mkdtemp())
    rtp = subprocess.Popen(
        [
            rtpengine,
            "--foreground",
            "--log-stderr",
            "--table=-1",
            "--log-level=4",
            f"--interface=core/{IMS}",
            f"--interface=trunk/{PUB}",
            f"--listen-ng={NG}",
            "--port-min=40000",
            "--port-max=40100",
            f"--pidfile={tmp}/rtp.pid",
        ],
        stdout=subprocess.DEVNULL,
        stderr=open(tmp / "rtpengine.log", "w"),
    )
    policy = HTTPServer(("127.0.0.1", 0), Policy)
    threading.Thread(target=policy.serve_forever, daemon=True).start()
    env = dict(
        os.environ,
        DOCKER_HOST_IP=PUB,
        TRUNK_IMS_IP=IMS,
        SCSCF_IP=SCSCF,
        ICSCF_IP=ICSCF,
        TRUNK_CARRIER_SIP_A=CARRIER,
        TRUNK_CARRIER_SIP_B=CARRIER_B,
        TRUNK_CARRIER_NAME_A="ALPHA",
        TRUNK_CARRIER_NAME_B="BRAVO",
        TRUNK_POLICY_URL=f"http://127.0.0.1:{policy.server_port}/v1/pay/calls/interconnect",
        RTPENGINE_TRUNK_NG=NG,
        TRUNK_CFG_SRC=str(CFG),
        TRUNK_CFG_DIR=str(tmp),
        TRUNK_DB_DIR=str(tmp / "dbtext"),
    )
    kam = subprocess.Popen(
        ["sh", str(INIT)], env=env, stdout=open(tmp / "kamailio.log", "w"), stderr=subprocess.STDOUT
    )
    time.sleep(2.5)
    try:
        if kam.poll() is not None:
            print((tmp / "kamailio.log").read_text()[-3000:])
            check("kamailio starts with the trunk config", False, "exited")
            return 1
        check("kamailio starts with the trunk config", True)
        scscf, icscf = UA(SCSCF, 6060), UA(ICSCF, 4060)
        carrier, stranger = UA(CARRIER, 5060), UA(STRANGER, 5060)
        carrier_b = UA(CARRIER_B, 5060)

        def route_of(m: dict | None) -> str:
            """The call-record route header on a message, every value of it."""
            return ",".join(m["h"].get("x-ratel-route", [])) if m else "(no message)"

        # --- the S-CSCF's gateway probe ---------------------------------------------------------
        scscf.send(
            f"OPTIONS sip:{IMS}:5070 SIP/2.0\r\nVia: SIP/2.0/UDP {SCSCF}:6060;branch=z9hG4bKo1\r\n"
            "Max-Forwards: 70\r\nFrom: <sip:dispatcher@localhost>;tag=o1\r\n"
            f"To: <sip:{IMS}:5070>\r\n"
            f"Call-ID: opt1\r\nCSeq: 1 OPTIONS\r\nContent-Length: 0\r\n\r\n",
            (IMS, 5070),
        )
        r = scscf.recv()
        check(
            "OPTIONS from the S-CSCF gets 200", bool(r and " 200 " in r["first"]), r and r["first"]
        )

        # --- outbound call, allowed caller ------------------------------------------------------
        frm = f"sip:{ALLOWED}@ims.mnc002.mcc621.3gppnetwork.org"
        cid, _, ftag = invite(
            scscf,
            (IMS, 5070),
            f"sip:2348064110208@{IMS}:5070",
            frm,
            frm,
            PHONE_SDP,
            IMS_HISTORY,
            PHONE_CONTACT,
        )
        req = wait_for(carrier, lambda m: m["first"].startswith("INVITE"))
        check("outbound INVITE reaches the carrier", req is not None)
        if req:
            size = len(req["raw"].encode())
            check(
                "the INVITE to the carrier fits one packet (under 1300 bytes)",
                size < 1300,
                f"{size} bytes",
            )
            check("the carrier sees one Via", vias(req) == 1, str(req["h"].get("via")))
            check(
                "no IMS address reaches the carrier",
                "172.22." not in req["raw"] and "10.46." not in req["raw"],
                re.findall(r"(?:172\.22|10\.46)\.[\d.]+", req["raw"])[:3],
            )
            check(
                "the carrier's Contact is the trunk",
                f"@{PUB}" in h1(req, "contact") or f"sip:{PUB}" in h1(req, "contact"),
                h1(req, "contact"),
            )
            check(
                "request URI is +234 with user=phone",
                req["first"].startswith(f"INVITE sip:+2348064110208@{CARRIER}:5060;user=phone"),
                req["first"],
            )
            check(
                "P-Asserted-Identity carries the caller in +234",
                f"sip:+{ALLOWED}@{PUB}" in h1(req, "p-asserted-identity"),
                h1(req, "p-asserted-identity"),
            )
            check(
                "From carries the caller in +234",
                f"+{ALLOWED}@{PUB}" in h1(req, "from"),
                h1(req, "from"),
            )
            check(
                "IMS headers removed",
                not req["h"].get("p-access-network-info") and not req["h"].get("p-charging-vector"),
            )
            check(
                "SDP to the carrier offers G.711 A-law and tones only",
                set(codecs(req["body"])) <= {"PCMA", "telephone-event"}
                and "PCMA" in codecs(req["body"]),
                str(codecs(req["body"])),
            )
            check(
                "SDP to the carrier points at the public side",
                conn(req["body"]) == PUB,
                conn(req["body"]),
            )
            check("request came from the public side", req["addr"][0] == PUB, str(req["addr"]))
            reply_to(req, 100, "Trying", carrier, "c1")
            reply_to(req, 183, "Session Progress", carrier, "c1", CARRIER_SDP)
            r183 = wait_for(scscf, lambda m: " 183 " in m["first"])
            check("183 with SDP reaches the S-CSCF", bool(r183 and r183["body"]))
            check(
                "a provisional answer names the carrier for the call record",
                route_of(r183) == "ALPHA",
                route_of(r183),
            )
            if r183:
                check(
                    "the S-CSCF gets its own Vias and Record-Routes back",
                    vias(r183) == 3
                    and "172.22.0.21:6100" in " ".join(r183["h"].get("record-route", [])),
                    f"via={r183['h'].get('via')} rr={r183['h'].get('record-route')}",
                )
            if r183:
                check(
                    "SDP to the IMS is AMR-WB (the phone's first choice)",
                    codecs(r183["body"])[:1] == ["AMR-WB"],
                    str(codecs(r183["body"])),
                )
                check(
                    "SDP to the IMS points at the IMS side",
                    conn(r183["body"]) == IMS,
                    conn(r183["body"]),
                )
            reply_to(
                req, 200, "OK", carrier, "c1", CARRIER_SDP, f"sip:+2348064110208@{CARRIER}:5060"
            )
            ok = wait_for(scscf, lambda m: " 200 " in m["first"] and "INVITE" in h1(m, "cseq"))
            check("200 OK reaches the S-CSCF", ok is not None)
            check(
                "the 200 names the carrier and its code", route_of(ok) == "ALPHA=200", route_of(ok)
            )
            if ok:
                in_dialog(scscf, "ACK", 1, ok, cid, ftag, frm, uac=True)
                ack = wait_for(carrier, lambda m: m["first"].startswith("ACK"))
                check("ACK reaches the carrier", ack is not None)
                in_dialog(scscf, "BYE", 2, ok, cid, ftag, frm, uac=True)
                bye = wait_for(carrier, lambda m: m["first"].startswith("BYE"))
                check("BYE reaches the carrier", bye is not None)
                if bye:
                    check(
                        "BYE's From is restored for the carrier",
                        f"+{ALLOWED}@{PUB}" in h1(bye, "from"),
                        h1(bye, "from"),
                    )
                    reply_to(bye, 200, "OK", carrier, "c1")
                    r = wait_for(scscf, lambda m: " 200 " in m["first"] and "BYE" in h1(m, "cseq"))
                    check("200 OK to BYE reaches the S-CSCF", r is not None)

        # --- outbound without P-Asserted-Identity, carrier busy ----------------------------------
        nat_ruri = f"sip:08064110208@{IMS}:5070"
        cid2, br2, ftag2 = invite(scscf, (IMS, 5070), nat_ruri, frm, None, PHONE_SDP)
        req = wait_for(carrier, lambda m: m["first"].startswith("INVITE"))
        check(
            "a national number without PAI still leaves as +234 with the caller in PAI",
            bool(
                req
                and req["first"].startswith("INVITE sip:+2348064110208@")
                and f"+{ALLOWED}@" in h1(req, "p-asserted-identity")
            ),
            (req and h1(req, "p-asserted-identity")) or "no INVITE",
        )

        def ack_failure(r: dict, cid_: str, br_: str, ftag_: str) -> None:
            """The S-CSCF acknowledges a failure hop by hop, on the INVITE's branch."""
            scscf.send(
                f"ACK {nat_ruri} SIP/2.0\r\nVia: SIP/2.0/UDP {SCSCF}:6060;branch={br_}\r\n"
                f"Max-Forwards: 70\r\nFrom: <{frm}>;tag={ftag_}\r\nTo: {h1(r, 'to')}\r\n"
                f"Call-ID: {cid_}\r\nCSeq: 1 ACK\r\nContent-Length: 0\r\n\r\n",
                (IMS, 5070),
            )

        def trunk_log() -> str:
            return (tmp / "kamailio.log").read_text()

        ours = f"off-net call from ...{ALLOWED[-4:]}"
        if req:
            reply_to(req, 486, "Busy Here", carrier, "c2")
            r = wait_for(scscf, lambda m: " 486 " in m["first"])
            check("the carrier's 486 reaches the S-CSCF", r is not None)
            check("the 486 names the carrier and its code", route_of(r) == "ALPHA=486", route_of(r))
            if r:
                ack_failure(r, cid2, br2, ftag2)
            carrier.recv(0.5)  # the proxy's own ACK for the 486
            time.sleep(0.5)
            check(
                "the trunk logs that the carrier answered 486",
                f"trunk: ended, {ours}: far side answered 486 Busy Here\n" in trunk_log(),
                trunk_log()[-600:],
            )

        # --- how a failed call ended is in the log: refused with a reason, or never answered ------
        cid3, br3, ftag3 = invite(scscf, (IMS, 5070), nat_ruri, frm, None, PHONE_SDP)
        req = wait_for(carrier, lambda m: m["first"].startswith("INVITE"))
        if req:
            reply_to(
                req,
                503,
                "Service Unavailable",
                carrier,
                "c3",
                extra='Reason: Q.850;cause=34;text="No circuit available"',
            )
            # A proxy never passes a 503 on (RFC 3261, 16.7): Kamailio sends 500 with the carrier's
            # words. This is the "500 Service Unavailable" in the S-CSCF's call records.
            r = wait_for(scscf, lambda m: m["first"].startswith("SIP/2.0 500 Service Unavailable"))
            check("the carrier's 503 reaches the S-CSCF as 500 Service Unavailable", r is not None)
            check(
                "that 500 keeps the carrier's real code for the call record",
                route_of(r) == "ALPHA=503",
                route_of(r),
            )
            if r:
                ack_failure(r, cid3, br3, ftag3)
            carrier.recv(0.5)
            time.sleep(0.5)
        check(
            "the trunk logs the carrier's 503 with the carrier's Reason",
            f"trunk: ended, {ours}: far side answered 503 Service Unavailable "
            '(Q.850;cause=34;text="No circuit available")\n' in trunk_log(),
            trunk_log()[-600:],
        )

        # The carrier gets the call and says nothing (the outage of 2026-12-29). The trunk gives up
        # after its 10 second timer; the log must say it was silence, not a refusal.
        cid4, br4, ftag4 = invite(scscf, (IMS, 5070), nat_ruri, frm, None, PHONE_SDP)
        req = wait_for(carrier, lambda m: m["first"].startswith("INVITE"))
        check("the INVITE for the silent-carrier case reaches the carrier", req is not None)
        r = wait_for(scscf, lambda m: " 408 " in m["first"], timeout=14)
        check("a silent carrier ends as 408 at the S-CSCF", r is not None)
        check(
            "that 408 names the carrier that never answered",
            route_of(r) == "ALPHA=408",
            route_of(r),
        )
        if r:
            ack_failure(r, cid4, br4, ftag4)
        while carrier.recv(0.3):  # the retransmitted INVITEs the carrier never answered
            pass
        time.sleep(0.5)
        check(
            "the trunk logs that the carrier never replied",
            f"trunk: ended, {ours}: no reply at all from the far side\n" in trunk_log(),
            trunk_log()[-600:],
        )
        check(
            "the called number is not in the trunk's log",
            "8064110208" not in trunk_log(),
        )

        # --- refusals -------------------------------------------------------------------------
        def refused(ruri: str, caller: str, label: str, code: str = "403") -> None:
            f = f"sip:{caller}@ims.mnc002.mcc621.3gppnetwork.org"
            invite(scscf, (IMS, 5070), ruri, f, f, PHONE_SDP)
            r = wait_for(
                scscf,
                lambda m: (
                    m["first"].startswith("SIP/2.0") and not m["first"].startswith("SIP/2.0 100")
                ),
            )
            leaked = carrier.recv(0.5)
            check(
                label,
                bool(r and f" {code} " in r["first"]) and leaked is None,
                (r and r["first"]) or "no answer",
            )

        refused(f"sip:2348064110208@{IMS}:5070", OTHER, "caller not on the allowlist gets 403")
        refused(f"sip:+14155550100@{IMS}:5070", ALLOWED, "international destination gets 403")
        refused(f"sip:2342064730455@{IMS}:5070", ALLOWED, "our own block never leaves (403)")
        refused(
            f"sip:2348064110208@{IMS}:5070", "2348031234567", "a caller outside our block gets 403"
        )
        scscf.send(
            f"MESSAGE sip:2348064110208@{IMS}:5070 SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP {SCSCF}:6060;branch=z9hG4bKm1\r\n"
            f"Max-Forwards: 70\r\nFrom: <{frm}>;tag=m1\r\n"
            f"To: <sip:2348064110208@{IMS}>\r\nCall-ID: msg1\r\n"
            f"CSeq: 1 MESSAGE\r\nContent-Length: 2\r\n\r\nhi",
            (IMS, 5070),
        )
        r = scscf.recv()
        check(
            "a text (MESSAGE) gets 405, never the carrier",
            bool(r and " 405 " in r["first"]) and carrier.recv(0.5) is None,
            r and r["first"],
        )

        # --- strangers --------------------------------------------------------------------------
        invite(
            stranger,
            (PUB, 5060),
            f"sip:+2342064730433@{PUB}",
            "sip:+2348031234567@x",
            None,
            CARRIER_SDP,
        )
        check(
            "an INVITE from an unknown address gets no answer at all",
            stranger.recv(1.5) is None and icscf.recv(0.5) is None,
        )

        # --- inbound call -----------------------------------------------------------------------
        cfrm = f"sip:08064110208@{CARRIER}"
        cid, _, ftag = invite(
            carrier,
            (PUB, 5060),
            f"sip:+2342064730433@{PUB};user=phone",
            cfrm,
            None,
            CARRIER_SDP,
            extra="X-Ratel-Route: FORGED=200",
        )
        req = wait_for(icscf, lambda m: m["first"].startswith("INVITE"))
        check("inbound INVITE reaches the I-CSCF", req is not None)
        check(
            "an inbound call names the carrier it came from, and only in our words",
            route_of(req) == "ALPHA",
            route_of(req),
        )
        if req:
            check(
                "request URI is tel:<msisdn> without plus",
                req["first"].startswith("INVITE tel:2342064730433 "),
                req["first"],
            )
            check(
                "caller shown as +234 in P-Asserted-Identity",
                "tel:+2348064110208" in h1(req, "p-asserted-identity"),
                h1(req, "p-asserted-identity"),
            )
            cl = codecs(req["body"])
            check(
                "SDP to the IMS offers AMR-WB and AMR, no G.711",
                "AMR-WB" in cl and "AMR" in cl and "PCMA" not in cl and "PCMU" not in cl,
                str(cl),
            )
            check(
                "SDP to the IMS points at the IMS side", conn(req["body"]) == IMS, conn(req["body"])
            )
            reply_to(req, 180, "Ringing", icscf, "i1", own_rr=True, extra="X-Ratel-Route: LEAK")
            r = wait_for(carrier, lambda m: " 180 " in m["first"])
            check("180 reaches the carrier", r is not None)
            check("no route header goes out to the carrier", route_of(r) == "", route_of(r))
            phone_answer = PHONE_SDP.replace("104 102 105 100", "104 105").replace(
                "a=rtpmap:102 AMR/8000/1\r\na=fmtp:102 mode-change-capability=2;max-red=0\r\n", ""
            )
            phone_answer = re.sub(r"a=rtpmap:100 [^\r]*\r\na=fmtp:100 0-15\r\n", "", phone_answer)
            reply_to(
                req,
                200,
                "OK",
                icscf,
                "i1",
                phone_answer,
                "sip:2342064730433@10.46.0.9:5060",
                own_rr=True,
            )
            ok = wait_for(carrier, lambda m: " 200 " in m["first"] and "INVITE" in h1(m, "cseq"))
            check("200 OK reaches the carrier", ok is not None)
            if ok:
                cl = codecs(ok["body"])
                check("answer to the carrier is G.711 A-law", cl[:1] == ["PCMA"], str(cl))
                check(
                    "answer to the carrier points at the public side",
                    conn(ok["body"]) == PUB,
                    conn(ok["body"]),
                )
                in_dialog(carrier, "ACK", 1, ok, cid, ftag, cfrm, uac=True)
                check(
                    "ACK reaches the IMS",
                    wait_for(icscf, lambda m: m["first"].startswith("ACK")) is not None,
                )

        # --- inbound call in ICN's own format (2026-12-11): +0 national, ten-digit caller -------
        icn_cid, _, _ = invite(
            carrier,
            (PUB, 5060),
            f"sip:+02064730433@{PUB};user=phone",
            f"sip:8064110208@{CARRIER}",
            None,
            CARRIER_SDP,
        )
        req = wait_for(
            icscf, lambda m: m["first"].startswith("INVITE") and h1(m, "call-id") == icn_cid
        )
        check("inbound INVITE in ICN's format reaches the I-CSCF", req is not None)
        if req:
            check(
                "+0 national number becomes tel:<msisdn>",
                req["first"].startswith("INVITE tel:2342064730433 "),
                req["first"],
            )
            check(
                "ten-digit caller shown as +234 in P-Asserted-Identity",
                "tel:+2348064110208" in h1(req, "p-asserted-identity"),
                h1(req, "p-asserted-identity"),
            )
            # The IMS turns the call away (the line is not registered): the same log line, inbound.
            reply_to(req, 480, "Temporarily Unavailable", icscf, "i9")
            r = wait_for(carrier, lambda m: " 480 " in m["first"])
            check("the IMS's 480 reaches the carrier", r is not None)
            time.sleep(0.5)
            check(
                "the trunk logs how an inbound call ended",
                f"trunk: ended, call from the carrier to ...{ALLOWED[-4:]}: "
                "far side answered 480 Temporarily Unavailable\n" in trunk_log(),
                trunk_log()[-600:],
            )

        # --- inbound from the second carrier address: the record must say which one --------------
        invite(
            carrier_b,
            (PUB, 5060),
            f"sip:+2342064730433@{PUB};user=phone",
            f"sip:08064110208@{CARRIER_B}",
            None,
            CARRIER_SDP,
        )
        req = wait_for(icscf, lambda m: m["first"].startswith("INVITE"))
        check("a call from the second carrier reaches the I-CSCF", req is not None)
        check("it is named as the second carrier", route_of(req) == "BRAVO", route_of(req))
        if req:
            reply_to(req, 480, "Temporarily Unavailable", icscf, "i10")
            check(
                "its 480 goes back to the second carrier",
                wait_for(carrier_b, lambda m: " 480 " in m["first"]) is not None,
            )
    finally:
        policy.shutdown()
        policy.server_close()
        kam.terminate()
        rtp.terminate()
        kam.wait(5)
        rtp.wait(5)
        subprocess.run(["pkill", "-f", f"{tmp}/kamailio_trunk.cfg"], check=False)
    print(f"\n{'ALL PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    if FAILS:
        print("logs:", tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
