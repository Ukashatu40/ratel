"""docs/runbooks/commands.md names every command and option the tools really have."""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.bss_lines import staff_cli, stock_cli
from app.bss_money import ops_cli, voucher_cli
from app.meter_api import reconcile_cli
from ratel_link import admin_cli

ROOT = Path(__file__).resolve().parents[2]
PAGE = (ROOT / "docs/runbooks/commands.md").read_text()
PARSERS = {
    "staff_cli": staff_cli._parser(),
    "stock_cli": stock_cli._parser(),
    "ops_cli": ops_cli._parser(),
    "voucher_cli": voucher_cli._parser(),
    "reconcile_cli": reconcile_cli._parser(),
    "admin_cli": admin_cli.build_parser(),
}


def _section(tool: str) -> str:
    found = re.search(rf"(?ms)^## [^\n]*`{tool}`\n(.*?)(?=^## )", PAGE)
    assert found is not None, f"no section for {tool}"
    return found.group(1)


def _commands(parser: argparse.ArgumentParser, path: str = "") -> Iterator[tuple[str, set[str]]]:
    """Each full command with its options (and the fixed choices of each)."""
    subs = [a for a in parser._actions if isinstance(a, argparse._SubParsersAction)]
    for action in subs:
        for name, child in action.choices.items():
            yield from _commands(child, f"{path} {name}".strip())
    if not subs:
        words: set[str] = set()
        for option in parser._actions:
            if not isinstance(option, argparse._HelpAction):
                words.update(option.option_strings)
                words.update(option.choices or ())
        yield path, words


@pytest.mark.parametrize("tool", PARSERS)
def test_every_command_and_option_is_on_the_page(tool: str) -> None:
    section = _section(tool)
    real = dict(_commands(PARSERS[tool]))
    for command, words in real.items():
        rows = [r for r in section.splitlines() if r.startswith("|") and f"`{command}`" in r]
        assert rows or not command, f"{tool} {command} is not on the page"
        options = {w for w in words if w.startswith("--")}
        where = rows[0] if rows else section
        assert options <= set(re.findall(r"--[a-z][a-z-]+", where)), f"{tool} {command}"
        assert all(f"`{w}`" in section for w in words - options), f"{tool} {command}"
    known = set().union(*real.values())
    named = set(re.findall(r"--[a-z][a-z-]+", section))
    assert named <= known, f"{tool}: not real options: {named - known}"


@pytest.mark.parametrize("tool", sorted(p.stem for p in (ROOT / "services").rglob("*_cli.py")))
def test_every_tool_is_on_the_page(tool: str) -> None:
    assert tool in PAGE
