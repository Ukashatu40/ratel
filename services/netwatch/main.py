"""Collect this VM's report and post it to bss-app (ADR 0014). Run by ratel-netwatch.timer.

    python3 -m netwatch.main             # collect and post
    python3 -m netwatch.main --dry-run   # collect and print, post nothing

Settings come from the environment (the unit loads /etc/ratel-netwatch.env, root only, 0600):
    NETWATCH_ROLE            core-cp, core-up or voice
    NETWATCH_URL             https://<bss-app>/v1/network/reports
    NETWATCH_KEY             this VM's key (the same one is in bss-app's NETWORK_COLLECTOR_KEYS)
    NETWATCH_CA_FILE         certificates to trust for bss-app (its self-signed one); optional
    NETWATCH_SERVICES        units to watch, space separated (a default per role)
    NETWATCH_ROUTES          routes this VM must have: name=network,gateway;... (none by default)
    NETWATCH_MME_METRICS, NETWATCH_SMF_METRICS, NETWATCH_PCSCF_CONTAINER   where to read

Exit 0: posted (or printed). 1: bss-app refused the report (the log says why). 2: could not post.
Nothing printed or logged holds the key.
"""

from __future__ import annotations

import argparse
import json
import os
import ssl
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence

from netwatch.collect import gather


def _run(cmd: Sequence[str]) -> str:
    done = subprocess.run(  # noqa: S603  (fixed commands from collect.py, no shell)
        list(cmd), capture_output=True, text=True, timeout=15, check=False
    )
    # systemctl is-active exits non-zero when any unit is not active (3) or not found (4), and still
    # prints one state per unit: what it printed counts. Nothing printed and a failure: unreadable.
    if not done.stdout.strip() and done.returncode != 0:
        raise RuntimeError(f"{cmd[0]} exited {done.returncode}")
    return done.stdout


def _fetch(url: str) -> str:
    with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310  (local metrics URLs from settings)
        return str(r.read(1_000_000).decode("utf-8", "replace"))


def _post(url: str, key: str, body: dict[str, object], ca_file: str | None) -> tuple[int, str]:
    context = ssl.create_default_context(cafile=ca_file) if url.startswith("https") else None
    request = urllib.request.Request(  # noqa: S310  (NETWATCH_URL from this VM's settings)
        url,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=10, context=context) as r:  # noqa: S310
            return r.status, r.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(2000).decode("utf-8", "replace")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ratel-netwatch")
    parser.add_argument("--dry-run", action="store_true", help="print the report, post nothing")
    args = parser.parse_args(argv)
    conf = {k: v for k, v in os.environ.items() if k.startswith("NETWATCH_")}
    try:
        report = gather(conf.get("NETWATCH_ROLE", ""), conf, _run, _fetch, int(time.time()))
    except ValueError as exc:
        print(f"ratel-netwatch: {exc}", file=sys.stderr)  # noqa: T201
        return 2
    if args.dry_run:
        print(json.dumps(report, indent=2, sort_keys=True))  # noqa: T201
        return 0
    url, key = conf.get("NETWATCH_URL", ""), conf.get("NETWATCH_KEY", "")
    if not url or not key:
        print("ratel-netwatch: NETWATCH_URL and NETWATCH_KEY must be set", file=sys.stderr)  # noqa: T201
        return 2
    try:
        status, answer = _post(url, key, report, conf.get("NETWATCH_CA_FILE") or None)
    except (OSError, ssl.SSLError) as exc:
        print(f"ratel-netwatch: could not post: {type(exc).__name__}", file=sys.stderr)  # noqa: T201
        return 2
    if status != 200:
        print(f"ratel-netwatch: bss-app answered {status}: {answer[:300]}", file=sys.stderr)  # noqa: T201
        return 1 if 400 <= status < 500 else 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
