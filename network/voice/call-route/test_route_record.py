#!/usr/bin/env python3
"""Runs the S-CSCF's call-route routes from the real config in a small Kamailio and reads what
would be written to the call's row.

    python3 -I test_route_record.py

An off-net call goes through the real `route[PSTN]`, its failure routes and the answer route it
arms, with the voice prompts compiled out: the path most handset calls take. (Until 2026-12-31
this test armed an answer route of its own, and so missed that the real one armed none.)

Needs `kamailio` with tm, tmx, sl, rr, pv, textops, xlog, siputils, acc, dispatcher, kex and
corex. Without it this says so and exits 0, like the other hand-run tests here. Uses
127.0.0.1:5098 and 5097.

The trunk gateway's side (what it puts in X-Ratel-Route) is covered by
../interconnect/test_trunk_route.py. Not run here: the application-server case of the
originating test, which needs the IMS modules.
"""

# ruff: noqa: T201, S603  (a test script run by hand: it prints its report and starts a daemon)

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

CFG = Path(__file__).resolve().parent.parent / "stack" / "scscf" / "kamailio_scscf.cfg"
ME, FAR = ("127.0.0.1", 5098), ("127.0.0.1", 5097)
FAILS: list[str] = []

HEAD = """#!KAMAILIO
debug=2
log_stderror=yes
children=2
listen=udp:127.0.0.1:5098
loadmodule "kex.so"
loadmodule "corex.so"
loadmodule "tm.so"
loadmodule "tmx.so"
loadmodule "sl.so"
loadmodule "rr.so"
loadmodule "pv.so"
loadmodule "textops.so"
loadmodule "xlog.so"
loadmodule "siputils.so"
loadmodule "acc.so"
loadmodule "dispatcher.so"
modparam("dispatcher", "list_file", "DISPATCHER_LIST")
modparam("dispatcher", "flags", 2)
modparam("acc", "log_flag", 1)
modparam("acc", "log_missed_flag", 2)
modparam("acc", "log_level", 1)
modparam("acc", "log_extra", "who=$fU;route=$avp(ratel_route)")
request_route {
	if (is_method("ACK")) { if (t_check_trans()) { t_relay(); } exit; }
	if (!is_method("INVITE")) { sl_send_reply("405", "no"); exit; }
	loose_route();
	setflag(1); setflag(2);
	route(RATEL_ROUTE_IN);
	# A call handed to the trunk gateway: the real route[PSTN], which relays and exits.
	if ($rU == "offnet") { route(PSTN); }
	$du = "sip:127.0.0.1:5097";
	t_on_reply("orig_reply");
	t_relay();
}
onreply_route[orig_reply] {
	route(RATEL_ROUTE_SEEN);
}
"""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILS.append(name)


def real_route(name: str, kind: str = "route") -> str:
    m = re.search(rf"^{kind}\[{name}\]\s*\{{\n.*?\n\}}\n", CFG.read_text(), re.S | re.M)
    if not m:
        raise SystemExit(f"{kind}[{name}] not found in {CFG}")
    return m[0].replace(' || isc_from_as("orig")', "")


class FarSide:
    """Whatever the call is passed on to: the trunk gateway, or the called phone's side."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(FAR)
        self.sock.settimeout(0.3)
        self.answers: list[tuple[int, str, str]] = []
        self.invite_route: list[str] | None = None
        self.stop = False
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while not self.stop:
            try:
                data, addr = self.sock.recvfrom(65535)
            except TimeoutError:
                continue
            text = data.decode()
            if not text.startswith("INVITE"):
                continue
            self.invite_route = re.findall(r"(?im)^X-Ratel-Route: *(.+?)\r?$", text)

            def keep(prefix: str, text: str = text) -> str:
                return "\r\n".join(x for x in text.split("\r\n") if x.lower().startswith(prefix))

            for code, reason, route in self.answers:
                self.sock.sendto(
                    (
                        f"SIP/2.0 {code} {reason}\r\n{keep('via:')}\r\n{keep('from:')}\r\n"
                        f"{keep('to:')};tag=far\r\n{keep('call-id:')}\r\n{keep('cseq:')}\r\n"
                        + (f"X-Ratel-Route: {route}\r\n" if route else "")
                        + "Contact: <sip:127.0.0.1:5097>\r\nContent-Length: 0\r\n\r\n"
                    ).encode(),
                    addr,
                )
                time.sleep(0.15)


def call(far: FarSide, who: str, user: str, answers: list, extra: str = "") -> list[str]:
    """One call; the route header values the caller saw, over every answer."""
    far.answers, far.invite_route = answers, None
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        s.settimeout(0.4)
        port = s.getsockname()[1]
        s.sendto(
            (
                f"INVITE sip:{user}@127.0.0.1:5098 SIP/2.0\r\n"
                f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK{uuid.uuid4().hex[:12]}\r\n"
                f"Max-Forwards: 70\r\nFrom: <sip:{who}@invalid>;tag=1\r\n"
                f"To: <sip:{user}@invalid>\r\nCall-ID: {uuid.uuid4().hex}\r\nCSeq: 1 INVITE\r\n"
                f"{extra}Contact: <sip:127.0.0.1:{port}>\r\nContent-Length: 0\r\n\r\n"
            ).encode(),
            ME,
        )
        seen: list[str] = []
        end = time.time() + 3
        while time.time() < end:
            try:
                text = s.recv(65535).decode()
            except TimeoutError:
                continue
            seen += re.findall(r"(?im)^X-Ratel-Route: *(.+?)\r?$", text)
            if not text.startswith(("SIP/2.0 1",)):
                break
        return seen


def main() -> int:
    kamailio = shutil.which("kamailio")
    if not kamailio:
        print("SKIP: kamailio not installed")
        return 0
    check(
        "the S-CSCF writes the route into the call's row",
        ";route=$avp(ratel_route)" in CFG.read_text(),
    )
    tmp = Path(tempfile.mkdtemp())
    cfg = tmp / "route.cfg"
    gateways = tmp / "dispatcher.list"
    gateways.write_text(f"1 sip:{FAR[0]}:{FAR[1]}\n")
    cfg.write_text(
        HEAD.replace("DISPATCHER_LIST", str(gateways))
        + real_route("RATEL_ROUTE_IN")
        + real_route("RATEL_ROUTE_SEEN")
        + real_route("PSTN")
        + real_route("TRF_failure", "failure_route")
        + real_route("PSTN_failure", "failure_route")
        + real_route("RATEL_GATEWAY_REPLY", "onreply_route")
    )
    log = tmp / "kamailio.log"
    kam = subprocess.Popen(
        [kamailio, "-DD", "-E", "-f", str(cfg)], stdout=open(log, "w"), stderr=subprocess.STDOUT
    )
    time.sleep(2)
    far = FarSide()
    orig = "Route: <sip:orig@127.0.0.1:5098;lr>\r\n"
    try:
        if kam.poll() is not None:
            print(log.read_text()[-2000:])
            check("kamailio starts with the routes from the real config", False, "exited")
            return 1
        check("kamailio starts with the routes from the real config", True)

        def row(who: str) -> str:
            time.sleep(0.4)
            found = re.findall(rf"ACC: .*?;who={who};route=(\S*)", log.read_text())
            return found[-1] if found else "(no row)"

        seen = call(
            far, "answered", "offnet", [(180, "Ringing", "ALPHA"), (200, "OK", "ALPHA=200")], orig
        )
        check(
            "outgoing, answered: the row has the carrier and its code",
            row("answered") == "ALPHA=200",
            row("answered"),
        )
        check("outgoing, answered: the phone never sees the header", seen == [], str(seen))

        seen = call(far, "refused", "offnet", [(500, "Service Unavailable", "ALPHA=503")], orig)
        check(
            "outgoing, refused: the row keeps the carrier's real code",
            row("refused") == "ALPHA=503",
            row("refused"),
        )
        check("outgoing, refused: the phone never sees the header", seen == [], str(seen))

        seen = call(far, "onnet", "phone", [(200, "OK", "FORGED=200")], orig)
        check("on-net: a called phone cannot name a route", row("onnet") == "", row("onnet"))
        check("on-net: the forged header goes no further", seen == [], str(seen))

        call(
            far,
            "forger",
            "offnet",
            [(486, "Busy Here", "")],
            orig + "X-Ratel-Route: FORGED=200\r\n",
        )
        check("a calling phone cannot name a route", row("forger") == "", row("forger"))
        check("its header is not passed on", far.invite_route == [], str(far.invite_route))

        call(
            far,
            "incoming",
            "phone",
            [(480, "Temporarily Unavailable", "")],
            "X-Ratel-Route: BRAVO\r\n",
        )
        check(
            "incoming: the row has the carrier the trunk named",
            row("incoming") == "BRAVO",
            row("incoming"),
        )
        check(
            "incoming: the header is not passed on to the phone's side",
            far.invite_route == [],
            str(far.invite_route),
        )
    finally:
        far.stop = True
        kam.terminate()
        kam.wait(5)
    print(f"\n{'ALL PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    if FAILS:
        print("logs:", tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
