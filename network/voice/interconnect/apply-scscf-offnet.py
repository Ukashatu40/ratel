#!/usr/bin/env python3
"""Put the off-net rule (ADR 0018) into the S-CSCF config on the voice VM.

    python3 -I apply-scscf-offnet.py ~/docker_open5gs/scscf/kamailio_scscf.cfg

Inserts the rule in route[FINAL_ORIG] just before "# Check for PSTN destinations:", after the USSD
block if there is one, or replaces an earlier version of it. Running it again changes nothing.
It edits the file only; check it with the container's Kamailio and restart the S-CSCF afterwards
(network/voice/interconnect/README.md, phase B).

Why the rule sits there and looks like this (found on the voice VM, 2026-12-05):
- the stock route[PSTN_handling] sends a +number to the gateway only when ENUM fails, and the IMS
  DNS has a catch-all ENUM record, so every +number went to the I-CSCF as one of ours;
- phones send tel: URIs, which have no host for the gateway; the dispatcher then answered
  "478 Unresolvable destination". The rule makes it a sip: URI first.
"""

# ruff: noqa: T201  (a script run by hand on the voice VM: it reports what it did)

from __future__ import annotations

import sys
from pathlib import Path

ANCHOR = "\t# Check for PSTN destinations:\n"
MARK = "\t# Ratelplus (ADR 0018):"
RULE = (
    "\t# Ratelplus (ADR 0018): a call to another Nigerian network goes to the trunk gateway. The\n"
    "\t# national form was already rewritten to 234XXXXXXXXXX before route(orig). "
    "Our own IMS block\n"
    "\t# stays in the IMS. It runs before PSTN_handling because the IMS DNS has a catch-all ENUM\n"
    "\t# record that would send every +number to the I-CSCF as one of ours. Calls only.\n"
    '\tif (is_method("INVITE") && $rU =~ "^[+]?234[0-9]{10}$" '
    '&& !($rU =~ "^[+]?234206473[0-9]{4}$")) {\n'
    "\t\t# Phones send tel: URIs, which have no host for the gateway: make it a sip: URI first.\n"
    '\t\t$ru = "sip:" + $rU + "@" + $fd + ";user=phone";\n'
    "\t\troute(PSTN);\n"
    "\t}\n"
)


def apply(text: str) -> tuple[str, str]:
    """Returns the new text and what was done: inserted, replaced or unchanged."""
    start = text.index("route[FINAL_ORIG]")
    anchor = text.index(ANCHOR, start)
    head, tail = text[:anchor], text[anchor:]
    if MARK in head[start:]:
        old_at = head.index(MARK, start)
        if head[old_at:] == RULE:
            return text, "unchanged"
        return head[:old_at] + RULE + tail, "replaced"
    return head + RULE + tail, "inserted"


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    path = Path(sys.argv[1])
    text = path.read_text()
    try:
        new, what = apply(text)
    except ValueError:
        print("route[FINAL_ORIG] or its PSTN check not found; nothing changed", file=sys.stderr)
        return 1
    if new != text:
        path.write_text(new)
    print(f"off-net rule {what}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
