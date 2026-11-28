#!/usr/bin/env python3
"""Add the network page's reports path to a live nginx config (ADR 0014).

    sudo python3 add-network-reports-path.py ratel-app.conf.example \
        /etc/nginx/conf.d/ratel-app.conf --core-cp ADDRESS

Copies the template's `location = /v1/network/reports` block into the live file, right after the
`location = /v1/calls` block (the other paths the VMs post to). The voice VM's address comes from
the live `location = /v1/calls` and core-up's from the live `location /v1/usage` (each block's
first allow line); core-cp's is given, as no live block names it yet. A live file that has the
block already gets it replaced by the template's, keeping the addresses given. It refuses a file it
does not recognise. Make a copy of the live file
first, then run `nginx -t` before reloading.
"""

from __future__ import annotations

import argparse
import ipaddress
import re
import sys
from pathlib import Path

BLOCK = re.compile(
    r"    # The network page's reports.*?\n    location = /v1/network/reports \{.*?\n    \}\n",
    re.S,
)
CALLS = re.compile(r"    location = /v1/calls \{.*?\n    \}\n\n", re.S)


def _first_allow(live: str, opening: str, what: str) -> str:
    found = re.search(re.escape(opening) + r" \{(.*?)\n    \}\n", live, re.S)
    allows = re.findall(r"allow ([^;]+);", found.group(1)) if found else []
    if not allows or "<" in allows[0]:
        raise ValueError(f"no {what} address in the live `{opening.strip()}`")
    return allows[0]


def patch(live: str, template: str, core_cp: str) -> str:
    ipaddress.ip_address(core_cp)  # ValueError for a typo
    block = BLOCK.search(template)
    if block is None:
        raise ValueError("the template has no network reports block")
    filled = (
        block.group(0)
        .replace("<address-of-core-cp>", core_cp)
        .replace("<address-of-core-up>", _first_allow(live, "    location /v1/usage", "core-up"))
        .replace(
            "<address-of-voice-vm>", _first_allow(live, "    location = /v1/calls", "voice VM")
        )
    )
    current = BLOCK.search(live)
    if current is not None:
        return live.replace(current.group(0), filled, 1)
    if "/v1/network/reports" in live:
        raise ValueError("the live file has a network reports block this does not recognise")
    calls = CALLS.search(live)
    if calls is None:
        raise ValueError("the live file has no `location = /v1/calls` block to put it after")
    return live[: calls.end()] + filled + "\n" + live[calls.end() :]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("template", type=Path)
    parser.add_argument("live", type=Path)
    parser.add_argument("--core-cp", required=True, help="core-cp's address, as bss-app sees it")
    args = parser.parse_args(argv)
    live = args.live.read_text()
    try:
        out = patch(live, args.template.read_text(), args.core_cp)
    except ValueError as exc:
        print(f"nothing changed: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    if out == live:
        print("the network reports block is there already; nothing changed")  # noqa: T201
        return 0
    args.live.write_text(out)
    done = "updated" if BLOCK.search(live) else "added"
    print(  # noqa: T201
        f"{done} the network reports block in {args.live}; "
        "now run: nginx -t && systemctl reload nginx"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
