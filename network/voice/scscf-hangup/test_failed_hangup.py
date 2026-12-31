#!/usr/bin/env python3
"""Runs the S-CSCF's call-record flags from the real config in a small Kamailio and reads which
hang-ups are written.

    python3 -I test_failed_hangup.py

A BYE is passed on to a far side that accepts it, refuses it (481) or never answers. The same is
run with the new flag taken out, to show what was lost before 2026-12-31.

Needs `kamailio` with tm, tmx, sl, pv, textops, xlog, siputils, acc, kex and corex. Without it this
says so and exits 0, like the other hand-run tests here. Uses 127.0.0.1:5096 and 5095.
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
ME, FAR = ("127.0.0.1", 5096), ("127.0.0.1", 5095)
FAILS: list[str] = []

# acc writes to the log here instead of MySQL: the same flags decide what is written.
HEAD = """#!KAMAILIO
DEFINES
debug=2
log_stderror=yes
children=2
listen=udp:127.0.0.1:5096
loadmodule "kex.so"
loadmodule "corex.so"
loadmodule "tm.so"
loadmodule "tmx.so"
loadmodule "sl.so"
loadmodule "pv.so"
loadmodule "textops.so"
loadmodule "xlog.so"
loadmodule "siputils.so"
loadmodule "acc.so"
modparam("tm", "fr_timer", 2000)
modparam("acc", "log_flag", FLT_ACC)
modparam("acc", "log_missed_flag", FLT_ACCMISSED)
FAILED_PARAM
modparam("acc", "log_level", 1)
modparam("acc", "log_extra", "who=$fU;start_ts=$avp(acc_start)")
request_route {
	if (is_method("ACK")) { if (t_check_trans()) { t_relay(); } exit; }
FLAGS
	$du = "sip:127.0.0.1:5095";
	t_relay();
}
"""


def check(name: str, ok: bool, detail: str = "") -> None:
    print(("PASS " if ok else "FAIL ") + name + ("" if ok else f"  ({detail})"))
    if not ok:
        FAILS.append(name)


def real(pattern: str) -> str:
    m = re.search(pattern, CFG.read_text(), re.S | re.M)
    if not m:
        raise SystemExit(f"not found in {CFG}: {pattern}")
    return m[0]


def config(*, fixed: bool) -> str:
    flags = real(r'^    if \(is_method\("INVITE\|BYE"\)\) \{\n.*?\n    \}\n')
    failed = real(r'^    if \(is_method\("BYE"\)\) \{\n.*?\n    \}\n')
    param = real(r'^modparam\("acc", "failed_transaction_flag", \w+\)$')
    return (
        HEAD.replace(
            "DEFINES", "\n".join(re.findall(r"^#!define FLT_ACC.*$", CFG.read_text(), re.M))
        )
        .replace("FAILED_PARAM", param if fixed else "")
        .replace("FLAGS", flags + (failed if fixed else ""))
    )


class FarSide:
    """The other phone or the carrier: answers with `code`, or not at all when it is None."""

    def __init__(self) -> None:
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(FAR)
        self.sock.settimeout(0.3)
        self.code: int | None = 200
        self.stop = False
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self) -> None:
        while not self.stop:
            try:
                data, addr = self.sock.recvfrom(65535)
            except TimeoutError:
                continue
            text = data.decode()
            if self.code is None or text.startswith(("ACK", "SIP/2.0")):
                continue
            kept = [
                x
                for x in text.split("\r\n")
                if x.lower().startswith(("via:", "from:", "to:", "call-id:", "cseq:"))
            ]
            answer = [f"SIP/2.0 {self.code} Answer", *kept, "Content-Length: 0", "", ""]
            self.sock.sendto("\r\n".join(answer).encode(), addr)


def send(far: FarSide, method: str, who: str, code: int | None) -> str:
    """One request; the final answer's code as the sender saw it."""
    far.code = code
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        s.settimeout(0.5)
        port = s.getsockname()[1]
        s.sendto(
            (
                f"{method} sip:far@127.0.0.1:5096 SIP/2.0\r\n"
                f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK{uuid.uuid4().hex[:12]}\r\n"
                f"Max-Forwards: 70\r\nFrom: <sip:{who}@invalid>;tag=1\r\n"
                f"To: <sip:far@invalid>;tag=2\r\nCall-ID: {uuid.uuid4().hex}\r\n"
                f"CSeq: 2 {method}\r\nContact: <sip:127.0.0.1:{port}>\r\n"
                "Content-Length: 0\r\n\r\n"
            ).encode(),
            ME,
        )
        end = time.time() + 5
        while time.time() < end:
            try:
                first = s.recv(65535).decode().split("\r\n")[0]
            except TimeoutError:
                continue
            if not first.startswith("SIP/2.0 1"):
                return first.split()[1]
    return "none"


def run(kamailio: str, far: FarSide, *, fixed: bool) -> None:
    tmp = Path(tempfile.mkdtemp())
    (tmp / "hangup.cfg").write_text(config(fixed=fixed))
    log = tmp / "kamailio.log"
    kam = subprocess.Popen(
        [kamailio, "-DD", "-E", "-f", str(tmp / "hangup.cfg")],
        stdout=open(log, "w"),
        stderr=subprocess.STDOUT,
    )
    name = "new" if fixed else "old"
    try:
        time.sleep(2)
        if kam.poll() is not None:
            print(log.read_text()[-2000:])
            check(f"{name}: kamailio starts with the flags from the real config", False, "exited")
            return

        def rows(who: str) -> list[tuple[str, str]]:
            """(kind, code) of each row: "ACC" is the `acc` table, "MISSED" is `missed_calls`."""
            time.sleep(0.4)
            found = re.findall(
                rf"ACC: (.*?):.*?code=(\d+);.*?who={who};start_ts=\d+", log.read_text()
            )
            return [("MISSED" if "missed" in kind else "ACC", code) for kind, code in found]

        send(far, "BYE", "accepted", 200)
        check(f"{name}: an accepted hang-up is written once", rows("accepted") == [("ACC", "200")],
              str(rows("accepted")))  # fmt: skip
        for who, code, want in (("refused", 481, "481"), ("silent", None, "408")):
            seen = send(far, "BYE", who, code)
            expected = [("ACC", want)] if fixed else []
            check(
                f"{name}: a hang-up {who} by the far side is "
                + (f"written with {want}" if fixed else "lost (the fault)"),
                rows(who) == expected,
                f"rows {rows(who)}, the sender saw {seen}",
            )
        send(far, "INVITE", "busy", 486)
        check(f"{name}: a failed call is still written once, as a missed call",
              rows("busy") == [("MISSED", "486")], str(rows("busy")))  # fmt: skip
    finally:
        kam.terminate()
        kam.wait(5)
    if FAILS:
        print("logs:", tmp)
    else:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    kamailio = shutil.which("kamailio")
    if not kamailio:
        print("SKIP: kamailio not installed")
        return 0
    far = FarSide()
    try:
        run(kamailio, far, fixed=False)
        run(kamailio, far, fixed=True)
    finally:
        far.stop = True
    print(f"\n{'ALL PASSED' if not FAILS else str(len(FAILS)) + ' FAILED'}")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
