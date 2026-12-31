"""The data gate loop (ADR 0016): what it applies in each mode, and what a failure changes."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field

import pytest

from services.meter_agent.gate import DataBlocks, GateAgent, GateApplyError, GateConfig

A, B = "621000000000001", "621000000000002"
BOOK = {"10.45.0.1": A, "10.45.0.2": B}
PAY = ("192.0.2.3",)


@dataclass
class Blocks:
    lists: list[DataBlocks | None]
    asked: int = 0

    def fetch(self) -> DataBlocks | None:
        self.asked += 1
        return self.lists[min(self.asked - 1, len(self.lists) - 1)]


@dataclass
class Book:
    book: dict[str, str] = field(default_factory=lambda: dict(BOOK))
    fresh: bool = True

    def refresh(self) -> bool:
        return self.fresh

    def addresses(self) -> Mapping[str, str]:
        return self.book


@dataclass
class Nft:
    scripts: list[str] = field(default_factory=list)
    fail: bool = False

    def apply(self, script: str) -> None:
        if self.fail:
            raise GateApplyError("nft exited with status 1")
        self.scripts.append(script)


def _agent(
    mode: str, blocks: Blocks, book: Book | None = None, nft: Nft | None = None
) -> tuple[GateAgent, Nft]:
    nft = nft or Nft()
    return GateAgent(blocks, book or Book(), nft, GateConfig(mode, PAY)), nft  # type: ignore[arg-type]


def test_enforce_blocks_the_listed_lines_addresses() -> None:
    agent, nft = _agent("enforce", Blocks([DataBlocks("v1", (A,))]))
    agent.run_once()
    assert agent.applied == ("10.45.0.1",)
    assert "add element inet ratel_gate blocked { 10.45.0.1 }" in nft.scripts[0]
    assert "add element inet ratel_gate allowed { 192.0.2.3 }" in nft.scripts[0]


def test_the_list_is_written_every_pass_so_a_reloaded_table_is_put_right(
    caplog: pytest.LogCaptureFixture,
) -> None:
    agent, nft = _agent("enforce", Blocks([DataBlocks("v1", (A,))]))
    caplog.set_level("INFO", logger="ratel.meter.gate")
    agent.run_once()
    agent.run_once()
    assert len(nft.scripts) == 2
    assert nft.scripts[0] == nft.scripts[1]
    assert caplog.text.count("meter.gate.applied") == 1  # only the change is logged at INFO


def test_a_top_up_unblocks_on_the_next_pass() -> None:
    agent, nft = _agent("enforce", Blocks([DataBlocks("v1", (A, B)), DataBlocks("v2", (B,))]))
    agent.run_once()
    agent.run_once()
    assert agent.applied == ("10.45.0.2",)
    assert "{ 10.45.0.2 }" in nft.scripts[-1]


@pytest.mark.parametrize("mode", ["off", "report"])
def test_off_and_report_never_block(mode: str) -> None:
    agent, nft = _agent(mode, Blocks([DataBlocks("v1", (A, B))]))
    agent.run_once()
    assert agent.applied == ()
    assert "add element inet ratel_gate blocked" not in nft.scripts[0]


def test_report_empties_the_set_even_when_bss_app_cannot_be_read() -> None:
    # Switching from enforce to report must unblock everyone, whatever else is down.
    agent, _ = _agent("report", Blocks([None]))
    agent.run_once()
    assert agent.applied == ()


def test_bss_app_unreachable_keeps_what_is_applied() -> None:
    agent, nft = _agent("enforce", Blocks([DataBlocks("v1", (A,)), None]))
    agent.run_once()
    agent.run_once()
    assert agent.applied == ("10.45.0.1",)
    assert len(nft.scripts) == 1  # nothing written when it could not tell


def test_before_the_first_list_nothing_is_written() -> None:
    agent, nft = _agent("enforce", Blocks([None]))
    agent.run_once()
    assert agent.applied is None
    assert nft.scripts == []


def test_ratel_link_never_read_keeps_what_is_applied() -> None:
    agent, nft = _agent("enforce", Blocks([DataBlocks("v1", (A,))]), Book(book={}, fresh=False))
    agent.run_once()
    assert agent.applied is None
    assert nft.scripts == []


def test_a_stale_address_book_is_still_used() -> None:
    agent, _ = _agent("enforce", Blocks([DataBlocks("v1", (A,))]), Book(fresh=False))
    agent.run_once()
    assert agent.applied == ("10.45.0.1",)


def test_an_empty_list_unblocks_everyone() -> None:
    agent, _ = _agent("enforce", Blocks([DataBlocks("v1", (A,)), DataBlocks("v2", ())]))
    agent.run_once()
    agent.run_once()
    assert agent.applied == ()


def test_nft_refusing_raises_and_changes_nothing_recorded() -> None:
    nft = Nft(fail=True)
    agent, _ = _agent("enforce", Blocks([DataBlocks("v1", (A,))]), nft=nft)
    with pytest.raises(GateApplyError):
        agent.run_once()
    assert agent.applied is None
    nft.fail = False
    agent.run_once()  # tried again on the next pass
    assert agent.applied == ("10.45.0.1",)


def test_free_portal_only_zero_rates_one_dedicated_address() -> None:
    from services.meter_agent.gate.rules import GateConfigError

    for ips in ((), ("192.0.2.3", "192.0.2.4"), ("192.0.2.0/24",)):
        with pytest.raises(GateConfigError):
            GateConfig("enforce", ips, free_portal=True)
    nft = Nft()
    GateAgent(
        Blocks([DataBlocks("qa", (A,))]), Book(), nft, GateConfig("enforce", PAY, free_portal=True)
    ).run_once()
    assert len(nft.scripts) == 1
    script = nft.scripts[0]
    assert "ratel_meter free_portal { 192.0.2.3 }" in script
    assert "ratel_gate blocked { 10.45.0.1 }" in script
