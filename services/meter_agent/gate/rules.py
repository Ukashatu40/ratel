"""Pure rules for the data gate on core-up (ADR 0016): which addresses, and the nft commands.

No I/O. Every address that reaches an nft command is parsed as IPv4 here first, so nothing from a
response or a setting can add anything but an address to the script.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
_IMSI = re.compile(r"^[0-9]{15}$")
FAMILIES = ("inet", "ip")


class GateConfigError(ValueError):
    """A gate setting is not valid (a name, a family or an address)."""


def check_name(label: str, value: str) -> str:
    if not _NAME.match(value):
        raise GateConfigError(f"nft {label} name must be letters, digits and underscores")
    return value


def check_family(value: str) -> str:
    if value not in FAMILIES:
        raise GateConfigError(f"nft family must be one of {FAMILIES}")
    return value


def is_imsi(value: object) -> bool:
    return isinstance(value, str) and _IMSI.match(value) is not None


def parse_addresses(text: str) -> tuple[str, ...]:
    """A comma separated list of IPv4 addresses (the RatelPay host), sorted, each once."""
    found: set[str] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            found.add(str(ipaddress.IPv4Address(part)))
        except ValueError as exc:
            raise GateConfigError("an allowed address is not an IPv4 address") from exc
    return tuple(sorted(found, key=ipaddress.IPv4Address))


@dataclass(frozen=True)
class Resolved:
    addresses: tuple[str, ...]  # sorted IPv4, each once
    unresolved: int  # IMSIs with no address in the assignments


def resolve(imsis: Iterable[str], assignments: Mapping[str, str]) -> Resolved:
    """Turn blocked IMSIs into their addresses. `assignments` maps address -> IMSI."""
    wanted = set(imsis)
    addresses: set[str] = set()
    found: set[str] = set()
    for address, imsi in assignments.items():
        if imsi not in wanted:
            continue
        try:
            addresses.add(str(ipaddress.IPv4Address(address)))
        except ValueError:
            continue  # not an IPv4 address: never written to the firewall
        found.add(imsi)
    ordered = tuple(sorted(addresses, key=ipaddress.IPv4Address))
    return Resolved(ordered, len(wanted - found))


def nft_script(
    family: str,
    table: str,
    blocked_set: str,
    allowed_set: str,
    blocked: Iterable[str],
    allowed: Iterable[str],
) -> str:
    """One `nft -f` transaction that replaces both sets. nft applies it all or nothing."""
    check_family(family)
    for label, name in (
        ("table", table),
        ("blocked set", blocked_set),
        ("allowed set", allowed_set),
    ):
        check_name(label, name)
    lines: list[str] = []
    for name, members in ((blocked_set, blocked), (allowed_set, allowed)):
        valid = sorted({str(ipaddress.IPv4Address(a)) for a in members}, key=ipaddress.IPv4Address)
        lines.append(f"flush set {family} {table} {name}")
        if valid:
            lines.append(f"add element {family} {table} {name} {{ {', '.join(valid)} }}")
    return "\n".join(lines) + "\n"
