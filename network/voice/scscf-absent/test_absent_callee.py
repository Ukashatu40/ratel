#!/usr/bin/env python3
"""Runs route[CALLEE_ABSENT] from the real S-CSCF config in a small Kamailio, on a call that was
parked and then continued, the way the S-CSCF parks a call while it asks the HSS.

    python3 -I test_absent_callee.py

Needs `kamailio` with tm, tmx, sl, pv, textops, xlog, async, kex and corex. Without it this says
so and exits 0, like the other hand-run tests here. Uses 127.0.0.1:5099.

It also shows the two old endings beside the fix: a continued route that ends without an answer
(the live fault of 2026-12-31) and the upstream t_newtran() answer.
"""

# ruff: noqa: T201, S603  (a test script run by hand: it prints its report and starts a daemon)

from __future__ import annotations

import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

CFG = Path(__file__).resolve().parent.parent / "stack" / "scscf" / "kamailio_scscf.cfg"
ADDR = ("127.0.0.1", 5099)
FAILS: list[str] = []

HEAD = """
debug=1
log_stderror=yes
children=2
listen=udp:127.0.0.1:5099
loadmodule "kex.so"
loadmodule "corex.so"
loadmodule "tm.so"
loadmodule "tmx.so"
loadmodule "sl.so"
loadmodule "pv.so"
loadmodule "textops.so"
loadmodule "xlog.so"
loadmodule "async.so"
modparam("async", "workers", 2)
request_route {
	if (is_method("ACK")) { exit; }
	if ($rU == "silent") { async_route("SILENT", "1"); exit; }
	if ($rU == "upstream") { async_route("UPSTREAM", "1"); exit; }
	if ($rU == "absent") { async_route("CALLEE_ABSENT", "1"); exit; }
	sl_send_reply("404", "no such case");
}
route[SILENT] { exit; }
route[UPSTREAM] {
	if (!t_newtran()) { sl_reply_error(); exit; }
	t_reply("404", "Not Found - destination user not found on this S-CSCF");
	exit;
}
"""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILS.append(name)


def the_route() -> str:
    m = re.search(r"^route\[CALLEE_ABSENT\]\n\{\n.*?\n\}\n", CFG.read_text(), re.S | re.M)
    if not m:
        raise SystemExit("route[CALLEE_ABSENT] not found in " + str(CFG))
    return m[0]


def call(user: str) -> list[str]:
    """One INVITE; every different final answer, with its Reason."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        s.settimeout(0.4)
        port = s.getsockname()[1]
        s.sendto(
            (
                f"INVITE sip:{user}@127.0.0.1:5099 SIP/2.0\r\n"
                f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK{uuid.uuid4().hex[:12]}\r\n"
                "Max-Forwards: 70\r\nFrom: <sip:test@invalid>;tag=1\r\n"
                f"To: <sip:{user}@invalid>\r\nCall-ID: {uuid.uuid4().hex}\r\nCSeq: 1 INVITE\r\n"
                f"Contact: <sip:127.0.0.1:{port}>\r\nContent-Length: 0\r\n\r\n"
            ).encode(),
            ADDR,
        )
        seen: list[str] = []
        end = time.time() + 4
        while time.time() < end:
            try:
                text = s.recv(65535).decode()
            except TimeoutError:
                continue
            first = text.split("\r\n")[0]
            if first.startswith("SIP/2.0 1"):
                continue
            reason = re.findall(r"(?im)^Reason: *(.+?)\r?$", text)
            line = first + (" | Reason: " + reason[0] if reason else "")
            if line not in seen:
                seen.append(line)
        return seen


def main() -> int:
    kamailio = shutil.which("kamailio")
    if not kamailio:
        print("SKIP: kamailio not installed")
        return 0
    tmp = Path(tempfile.mkdtemp())
    cfg = tmp / "absent.cfg"
    cfg.write_text(HEAD + the_route())
    kam = subprocess.Popen(
        [kamailio, "-DD", "-E", "-f", str(cfg)],
        stdout=open(tmp / "kamailio.log", "w"),
        stderr=subprocess.STDOUT,
    )
    time.sleep(2)
    try:
        if kam.poll() is not None:
            print((tmp / "kamailio.log").read_text()[-2000:])
            check("kamailio starts with the route from the real config", False, "exited")
            return 1
        check("kamailio starts with the route from the real config", True)

        got = call("silent")
        check(
            "old, live fault: a continued route with no answer ends as the general 500 (1/TM)",
            got == ["SIP/2.0 500 I'm terribly sorry, server error occurred (1/TM)"],
            str(got),
        )
        got = call("upstream")
        check(
            "old, upstream answer: t_newtran() fails on a parked call, 500 and never the 404",
            bool(got) and all(" 500 " in x for x in got),
            str(got),
        )
        got = call("absent")
        check(
            "new: one answer, 480 with Q.850 cause 20",
            got
            == [
                "SIP/2.0 480 Temporarily Unavailable"
                ' | Reason: Q.850;cause=20;text="Subscriber absent"'
            ],
            str(got),
        )
    finally:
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
