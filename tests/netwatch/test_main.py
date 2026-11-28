"""The collector's command: it posts the report with this VM's key and says nothing of the key."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import ClassVar

import pytest

from netwatch import main as cli

KEY = "a-synthetic-collector-key"
REAL_RUN = cli._run  # the autouse fixture below replaces it in every test


class Recorder(BaseHTTPRequestHandler):
    seen: ClassVar[list[tuple[str, dict[str, object]]]] = []
    status: ClassVar[int] = 200

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Recorder.seen.append((self.headers["Authorization"], body))
        self.send_response(Recorder.status)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"kept": true}' if Recorder.status == 200 else b'{"error": {}}')

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture
def server() -> Iterator[str]:
    Recorder.seen, Recorder.status = [], 200
    httpd = HTTPServer(("127.0.0.1", 0), Recorder)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1/network/reports"
    httpd.shutdown()


@pytest.fixture(autouse=True)
def _no_real_commands(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "_run", lambda cmd: "active\n")
    monkeypatch.setattr(cli, "_fetch", lambda url: "")


def _env(monkeypatch: pytest.MonkeyPatch, url: str) -> None:
    for name, value in {
        "NETWATCH_ROLE": "core-up",
        "NETWATCH_URL": url,
        "NETWATCH_KEY": KEY,
        "NETWATCH_SERVICES": "open5gs-upfd",
    }.items():
        monkeypatch.setenv(name, value)


def test_it_posts_the_report_with_the_key(
    server: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env(monkeypatch, server)
    assert cli.main([]) == 0
    ((auth, body),) = Recorder.seen
    assert auth == f"Bearer {KEY}"
    assert body["services"] == [{"name": "open5gs-upfd", "state": "active"}]
    seen = capsys.readouterr()
    assert KEY not in seen.out + seen.err


def test_a_refusal_exits_1_and_says_so_without_the_key(
    server: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env(monkeypatch, server)
    Recorder.status = 401
    assert cli.main([]) == 1
    err = capsys.readouterr().err
    assert "401" in err and KEY not in err


def test_a_dry_run_prints_and_posts_nothing(
    server: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _env(monkeypatch, server)
    assert cli.main(["--dry-run"]) == 0
    assert Recorder.seen == []
    assert json.loads(capsys.readouterr().out)["services"][0]["name"] == "open5gs-upfd"


def test_no_bss_app_to_reach_exits_2(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, "http://127.0.0.1:9/v1/network/reports")
    assert cli.main([]) == 2


def test_a_command_that_prints_states_and_exits_non_zero_still_counts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """systemctl is-active exits 3 or 4 when a unit is inactive or missing, and still prints."""
    import subprocess

    def fake(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(cmd, 4, stdout="active\ninactive\n", stderr="")

    monkeypatch.setattr(cli.subprocess, "run", fake)
    assert REAL_RUN(["systemctl", "is-active", "a", "b"]) == "active\ninactive\n"


def test_a_command_that_prints_nothing_and_fails_is_unreadable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    def fake(cmd: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            cmd, 1, stdout="", stderr="Failed to retrieve unit state"
        )

    monkeypatch.setattr(cli.subprocess, "run", fake)
    with pytest.raises(RuntimeError):
        REAL_RUN(["systemctl", "is-active", "a"])
