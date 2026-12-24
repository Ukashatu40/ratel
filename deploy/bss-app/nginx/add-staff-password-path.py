#!/usr/bin/env python3
"""Give `/v1/auth/password` the sign-in path's rate limit (ADR 0020), in the live nginx file.

    sudo python3 add-staff-password-path.py <live file>

The live file is /etc/nginx/conf.d/ratel-app.conf. The new block is a copy of the live file's own
`location = /v1/auth/login` block with the path changed, so it lets in exactly the addresses that
sign-in does (everyone, where the Desk is public) at the same rate. Nothing else changes. Without
it the path still works, through `location /v1/`, but with no limit.

It refuses a file it does not recognise and does nothing if the block is there. Make a copy of the
live file first, then run `nginx -t` before reloading.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

LOGIN = re.compile(r"\n    location = /v1/auth/login \{\n.*?\n    \}\n", re.S)
PASSWORD = "location = /v1/auth/password {"  # noqa: S105 - a path


def add(live: str) -> str:
    if PASSWORD in live:
        return live
    found = LOGIN.findall(live)
    if len(found) != 1 or "limit_req zone=ratel_login" not in found[0]:
        raise ValueError("the file has no single rate-limited sign-in block: edit it by hand")
    return live.replace(
        found[0], found[0] + found[0].replace("/v1/auth/login", "/v1/auth/password")
    )


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        sys.stderr.write("usage: add-staff-password-path.py <live file>\n")
        return 1
    path = Path(argv[0])
    live = path.read_text()
    try:
        out = add(live)
    except ValueError as exc:
        sys.stderr.write(f"refused: {exc}\n")
        return 1
    if out == live:
        sys.stdout.write("nothing to change: the path is there already\n")
        return 0
    tmp = path.with_name(path.name + ".new")
    tmp.write_text(out)
    tmp.chmod(path.stat().st_mode & 0o777)
    os.replace(tmp, path)
    sys.stdout.write("done: now run `sudo nginx -t` and, if it is ok, reload nginx\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
