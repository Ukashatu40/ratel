"""Synthetic MME journal fixtures, with no SIM keys or external calls."""

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest


def _observer() -> ModuleType:
    path = Path(__file__).resolve().parents[2] / "deploy/core-cp/welcome_connections.py"
    spec = importlib.util.spec_from_file_location("observer", path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    # Loading a deployable script must not place a .pyc in the release directory.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "dont_write_bytecode", True)
        spec.loader.exec_module(mod)
    return mod


def test_only_identified_home_attach_completes_are_reported() -> None:
    observer = _observer()
    row = {
        "_SYSTEMD_UNIT": "open5gs-mmed.service",
        "_COMM": "open5gs-mmed",
        "_TRANSPORT": "stdout",
        "__REALTIME_TIMESTAMP": "1797807577559201",
    }
    prefix = "[\x1b[33memm\x1b[0m] \x1b[1;32mINFO\x1b[0m: [621000000000001] "
    msg = prefix + "Attach complete (../src/mme/emm-sm.c:123)"
    rows = [
        {**row, "MESSAGE": list(msg.encode())},
        {**row, "MESSAGE": msg.replace("62100", "00101")},
        {**row, "MESSAGE": msg, "_COMM": "test"},
        {**row, "MESSAGE": prefix + "Attach request"},
        {**row, "MESSAGE": prefix + "Attach reject"},
    ]
    assert observer.connections([json.dumps(item).encode() for item in rows]) == [
        {"imsi": "621000000000001", "at_us": 1797807577559201}
    ]


def test_checkpoint_advances_only_after_ack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    observer = _observer()
    (tmp_path / "key").write_text("synthetic")
    cursor = tmp_path / "through"
    cursor.write_text("1000")
    monkeypatch.setattr(observer, "collect", lambda *_: [])

    def offline(*_args: object) -> None:
        raise TimeoutError

    monkeypatch.setattr(observer, "submit", offline)
    with pytest.raises(TimeoutError):
        observer.run(tmp_path)
    assert cursor.read_text() == "1000"
    monkeypatch.setattr(observer, "submit", lambda *_: None)
    observer.run(tmp_path)
    assert cursor.read_text() == "4600"
