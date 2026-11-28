"""deploy/netwatch/ stays read-only in spirit, hardened, and free of secrets and addresses."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy/netwatch"


def test_the_unit_runs_the_collector_unprivileged_and_hardened() -> None:
    unit = (DEPLOY / "ratel-netwatch.service").read_text()
    assert "ExecStart=/usr/bin/python3 -m netwatch.main" in unit
    assert "EnvironmentFile=/etc/ratel-netwatch.env" in unit
    for setting in (
        "User=ratel-netwatch",
        "NoNewPrivileges=yes",
        "ProtectSystem=strict",
        "ProtectHome=yes",
        "CapabilityBoundingSet=\n",
        "ReadOnlyPaths=/opt/ratel-netwatch",
    ):
        assert setting in unit, setting
    assert "User=root" not in unit


def test_the_timer_runs_it_every_30_seconds() -> None:
    assert "OnUnitActiveSec=30" in (DEPLOY / "ratel-netwatch.timer").read_text()


def test_the_env_template_holds_placeholders_only() -> None:
    text = (DEPLOY / "ratel-netwatch.env.example").read_text()
    assert re.search(r"^NETWATCH_KEY=CHANGE_ME$", text, re.M)
    assert re.search(r"^NETWATCH_URL=https://<address-of-bss-app>/", text, re.M)
    for path in DEPLOY.iterdir():
        addresses = re.findall(r"\b(?:\d{1,3}\.){3}\d{1,3}\b", path.read_text())
        assert all(a.startswith("127.") for a in addresses), (path.name, addresses)
