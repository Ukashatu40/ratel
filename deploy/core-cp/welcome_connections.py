"""Report only completed, identified home LTE attaches. Python 3.10+, no service dependencies."""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

URL = "https://desk.ratelplus.net.ng/v1/network/reports"
UNIT = "open5gs-mmed.service"
ANSI = re.compile(r"\x1b\[[0-9;]*m")
ATTACH = re.compile(r"\[emm\] INFO:\s*\[(62100[0-9]{10})\] Attach complete(?:\s+\(|$)")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


def connections(lines: list[bytes]) -> list[dict[str, str | int]]:
    result: list[dict[str, str | int]] = []
    for line in lines:
        obj = json.loads(line)
        if (obj.get("_SYSTEMD_UNIT"), obj.get("_COMM"), obj.get("_TRANSPORT")) != (
            UNIT,
            "open5gs-mmed",
            "stdout",
        ):
            continue
        msg = obj["MESSAGE"]
        if isinstance(msg, list):
            msg = bytes(msg).decode()
        match = ATTACH.search(ANSI.sub("", msg))
        if match:
            result.append({"imsi": match[1], "at_us": int(obj["__REALTIME_TIMESTAMP"])})
    return result


def collect(start: int, end: int) -> list[dict[str, str | int]]:
    # Overlap the last interval. Lost replies and duplicate events are idempotent in billing.
    task = subprocess.run(  # noqa: S603 - fixed journalctl path and numeric bounds
        [
            "/usr/bin/journalctl",
            "--no-pager",
            "-q",
            "-o",
            "json",
            "-u",
            UNIT,
            "--since",
            f"@{start}",
            "--until",
            f"@{end}",
            "--grep",
            "Attach complete",
        ],
        capture_output=True,
        timeout=30,
    )
    if task.returncode not in (0, 1) or task.stderr or (task.returncode and task.stdout):
        raise RuntimeError("Unable to read registration events")
    if not task.stdout:
        check = subprocess.run(  # noqa: S603 - fixed journalctl path and numeric bounds
            [
                "/usr/bin/journalctl",
                "-q",
                "--no-pager",
                "-n",
                "1",
                "-u",
                UNIT,
                "-o",
                "json",
                "--output-fields=_SYSTEMD_UNIT",
            ],
            capture_output=True,
            timeout=5,
        )
        if check.returncode or not check.stdout:
            raise RuntimeError("No registration journal access")
    return connections(task.stdout.splitlines())


def submit(key: str, batch: list[dict[str, str | int]]) -> None:
    req = Request(
        URL,
        json.dumps({"connections": batch}).encode(),
        method="PUT",
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=8) as response:
        if response.status != 200 or json.load(response)["received"] != len(batch):
            raise RuntimeError("Missing acknowledgement")


def run(root: Path) -> None:
    if root.stat().st_uid != os.getuid() or root.stat().st_mode & 0o077:
        raise RuntimeError("Private directory required")
    with (root / "lock").open("a") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        checkpoint = root / "through"
        start = int(checkpoint.read_text())
        key = (root / "key").read_text().strip()
        end = min(int(time.time()) - 2, start + 3600)
        if end <= start:
            return
        events = collect(start - 300, end)
        # Send even an empty batch to detect an authentication or proxy outage.
        for pos in range(0, max(1, len(events)), 64):
            submit(key, events[pos : pos + 64])
        tmp = root / "through.new"
        tmp.write_text(str(end))
        tmp.replace(checkpoint)
        sys.stdout.write(f"acknowledged={len(events)} through={end}\n")


if __name__ == "__main__":
    os.umask(0o077)
    try:
        run(Path(__file__).resolve().parent)
    except Exception as exc:
        code = exc.code if isinstance(exc, HTTPError) else 0
        sys.stderr.write(f"Registration sync failed ({type(exc).__name__}, HTTP {code})\n")
        sys.exit(1)
