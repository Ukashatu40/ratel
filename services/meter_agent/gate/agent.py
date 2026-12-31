"""The data gate loop on core-up (ADR 0016): keep nft's `blocked` set equal to bss-app's list.

Modes (METER_AGENT_GATE_MODE):
- `off`: nobody is blocked (the set is kept empty). The default, so installing changes nothing.
- `report`: nobody is blocked; each pass logs how many addresses enforcement would block.
- `enforce`: the addresses of the lines bss-app lists are blocked.

A failure never changes what is applied: if bss-app or RatelLink cannot be read, the last set stays.
Every pass writes both sets, even when nothing changed, so a table reloaded or flushed by hand is
put right within one pass. Only a change is logged at INFO.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol

from common.logging import log_event

from .client import DataBlocks
from .rules import GateConfigError, Resolved, nft_script, parse_addresses, resolve

log = logging.getLogger("ratel.meter.gate")

GateMode = Literal["off", "report", "enforce"]


class BlockSource(Protocol):
    def fetch(self) -> DataBlocks | None: ...


class AddressBook(Protocol):
    def refresh(self) -> bool: ...

    def addresses(self) -> Mapping[str, str]:
        """address -> IMSI, from the last successful refresh."""
        ...


class Applier(Protocol):
    def apply(self, script: str) -> None: ...


@dataclass(frozen=True)
class GateConfig:
    mode: GateMode
    allowed: tuple[str, ...]
    family: str = "inet"
    table: str = "ratel_gate"
    blocked_set: str = "blocked"
    allowed_set: str = "allowed"
    free_portal: bool = False

    def __post_init__(self) -> None:
        if self.free_portal and (
            len(self.allowed) != 1 or parse_addresses(self.allowed[0]) != self.allowed
        ):
            raise GateConfigError("Zero rating requires one dedicated IPv4 address")


class GateAgent:
    def __init__(
        self, blocks: BlockSource, book: AddressBook, applier: Applier, config: GateConfig
    ) -> None:
        self._blocks = blocks
        self._book = book
        self._applier = applier
        self._config = config
        self._applied: tuple[tuple[str, ...], tuple[str, ...]] | None = None

    @property
    def applied(self) -> tuple[str, ...] | None:
        """The blocked addresses now in nft, or None before the first successful pass."""
        return None if self._applied is None else self._applied[0]

    def run_once(self) -> None:
        target = self._target()
        if target is None:
            return  # could not tell: keep what is applied
        desired = (target, self._config.allowed)
        c = self._config
        script = nft_script(c.family, c.table, c.blocked_set, c.allowed_set, *desired)
        if c.free_portal:
            # Reconcile exemption and allowed destination together. No global mark or NAT.
            script += (
                "\nflush set inet ratel_meter free_portal\n"
                f"add element inet ratel_meter free_portal {{ {c.allowed[0]} }}\n"
            )
        self._applier.apply(script)  # raises on failure; the loop logs it and tries next pass
        changed = desired != self._applied
        self._applied = desired
        log_event(
            log,
            logging.INFO if changed else logging.DEBUG,
            "meter.gate.applied" if changed else "meter.gate.unchanged",
            mode=c.mode,
            blocked=len(target),
            allowed=len(c.allowed),
        )

    def _target(self) -> tuple[str, ...] | None:
        """The addresses to block now, or None to keep what is applied."""
        mode = self._config.mode
        if mode == "off":
            return ()
        resolved = self._resolve()
        if mode == "report":
            # Never blocks, whatever happened above, so switching from enforce to report unblocks.
            return ()
        if resolved is None:
            return None
        if resolved.unresolved:
            log_event(log, logging.INFO, "meter.gate.unresolved", count=resolved.unresolved)
        return resolved.addresses

    def _resolve(self) -> Resolved | None:
        blocks = self._blocks.fetch()
        if blocks is None:
            log_event(log, logging.WARNING, "meter.gate.kept", reason="blocks_unavailable")
            return None
        fresh = self._book.refresh()
        book = self._book.addresses()
        if not fresh and not book and blocks.imsis:
            log_event(log, logging.WARNING, "meter.gate.kept", reason="assignments_unavailable")
            return None
        resolved = resolve(blocks.imsis, book)
        if self._config.mode == "report":
            log_event(
                log,
                logging.INFO,
                "meter.gate.report",
                would_block=len(resolved.addresses),
                lines=len(blocks.imsis),
                unresolved=resolved.unresolved,
                version=blocks.version,
            )
        return resolved
