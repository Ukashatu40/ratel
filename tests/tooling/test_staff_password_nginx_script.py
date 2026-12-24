"""The script that rate-limits /v1/auth/password copies the sign-in block and nothing else."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest

NGINX = Path(__file__).resolve().parents[2] / "deploy/bss-app/nginx"
TEMPLATE = (NGINX / "ratel-app.conf.example").read_text()
BLOCK = re.compile(r"\n    location = /v1/auth/(login|password) \{\n.*?\n    \}\n", re.S)


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), NGINX / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # No bytecode next to the script: the deploy folder is scanned for secrets as text.
    keep, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = keep
    return module


tool = _load("add-staff-password-path")
public = _load("make-desk-public")


def _older() -> str:
    """The live file from before ADR 0020: no block for the password path."""
    return BLOCK.sub(lambda m: "" if m.group(1) == "password" else m.group(0), TEMPLATE)


def _blocks(text: str) -> dict[str, str]:
    return {m.group(1): m.group(0) for m in BLOCK.finditer(text)}


@pytest.mark.parametrize("live", [_older(), public.make_public(_older(), "desk.example.test")])
def test_the_new_block_is_the_files_own_sign_in_block(live: str) -> None:
    assert "password" not in _blocks(live)
    out = tool.add(live)
    blocks = _blocks(out)
    assert blocks["password"] == blocks["login"].replace("/login", "/password")
    assert "limit_req zone=ratel_login" in blocks["password"]
    assert out.replace(blocks["password"], "", 1) == live
    assert tool.add(out) == out


def test_the_template_has_it_and_going_public_opens_it_with_its_limit() -> None:
    assert _blocks(TEMPLATE).keys() == {"login", "password"}
    opened = _blocks(public.make_public(TEMPLATE, "desk.example.test"))["password"]
    assert "deny" not in opened and "limit_req zone=ratel_login" in opened


def test_the_command_writes_once_and_refuses_a_file_it_does_not_know(tmp_path: Path) -> None:
    live = tmp_path / "ratel-app.conf"
    live.write_text(_older())
    assert tool.main([str(live)]) == 0 and "password" in _blocks(live.read_text())
    assert tool.main([str(live)]) == 0
    live.write_text("server {}\n")
    assert tool.main([str(live)]) == 1 and live.read_text() == "server {}\n"


def _two_servers() -> str:
    """As found on bss-app: a staff server kept to its addresses, then the public one."""
    older = _older()
    opened = public.make_public(older, "desk.example.test")
    return older + opened[opened.rindex("\nserver {") :]


def test_each_of_two_servers_gets_a_copy_of_its_own_block() -> None:
    live = _two_servers()
    out = tool.add(live)
    found = BLOCK.findall(out)
    assert found == ["login", "password"] * 2
    staff, desk = [m.group(0) for m in BLOCK.finditer(out) if m.group(1) == "password"]
    assert "deny" in staff and "deny" not in desk
    assert all("limit_req zone=ratel_login" in block for block in (staff, desk))
    assert out.replace(staff, "", 1).replace(desk, "", 1) == live
    # Run again, or on a file where only the first server was done: only what is missing is added.
    assert tool.add(out) == out
    assert tool.add(out.replace(desk, "", 1)) == out


def test_one_server_without_a_limit_refuses_the_whole_file(tmp_path: Path) -> None:
    head, _, tail = _two_servers().rpartition("limit_req zone=ratel_login")
    live = tmp_path / "ratel-app.conf"
    live.write_text(head + "# " + tail)
    before = live.read_text()
    assert tool.main([str(live)]) == 1 and live.read_text() == before
