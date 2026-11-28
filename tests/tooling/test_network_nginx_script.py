"""The script that adds the network page's reports path to a live nginx config (ADR 0014)."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "deploy/bss-app/nginx/add-network-reports-path.py"
TEMPLATE = (ROOT / "deploy/bss-app/nginx/ratel-app.conf.example").read_text()
CORE_CP, CORE_UP, VOICE = "192.0.2.42", "192.0.2.43", "192.0.2.44"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("add_network_reports_path", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # No bytecode next to the script: the deploy folder is scanned for secrets as text.
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


tool = _load()


def _filled(text: str) -> str:
    values = {
        "<name-of-this-host>": "bss.example.test",
        "<address-of-core-cp>": CORE_CP,
        "<address-of-core-up>": CORE_UP,
        "<address-of-voice-vm>": VOICE,
        "<office-and-vpn-range>": "127.0.0.1",
    }
    for key, value in values.items():
        text = text.replace(key, value)
    return re.sub(r"<paystack-address-\d>", "192.0.2.50", text)


def _without_block(text: str) -> str:
    block = tool.BLOCK.search(text)
    assert block is not None
    return text.replace(block.group(0) + "\n", "", 1)


def test_a_live_file_without_the_block_gets_the_template_block_with_the_three_vms() -> None:
    old = _filled(_without_block(TEMPLATE))
    assert "/v1/network/reports" not in old
    new = tool.patch(old, TEMPLATE, CORE_CP)
    assert new == _filled(TEMPLATE)
    block = tool.BLOCK.search(new)
    assert block is not None
    assert re.findall(r"allow ([^;]+);", block.group(0)) == [CORE_CP, CORE_UP, VOICE]


def test_running_it_twice_changes_nothing() -> None:
    once = tool.patch(_filled(_without_block(TEMPLATE)), TEMPLATE, CORE_CP)
    assert tool.patch(once, TEMPLATE, CORE_CP) == once


def test_a_typo_in_core_cps_address_or_an_unknown_file_is_refused() -> None:
    with pytest.raises(ValueError):
        tool.patch(_filled(_without_block(TEMPLATE)), TEMPLATE, "192.0.2")
    with pytest.raises(ValueError):
        tool.patch("server {\n}\n", TEMPLATE, CORE_CP)


def test_the_block_comes_before_the_staff_catch_all() -> None:
    new = tool.patch(_filled(_without_block(TEMPLATE)), TEMPLATE, CORE_CP)
    assert new.index("location = /v1/network/reports") < new.index("location /v1/ {")
