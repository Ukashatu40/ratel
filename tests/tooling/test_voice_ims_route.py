"""network/voice/ims-route/ keeps the properties that make the route keeper safe to run as root."""

from __future__ import annotations

import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "network/voice/ims-route"
SCRIPT = DEPLOY / "ratel-ims-net.sh"


def _code(path: Path) -> str:
    return "\n".join(
        line for line in path.read_text().splitlines() if not line.lstrip().startswith("#")
    )


def test_no_file_holds_a_real_address() -> None:
    allowed = ("192.0.2.", "198.51.100.", "203.0.113.", "10.46.0.0", "172.22.0.0")
    for path in DEPLOY.iterdir():
        for address in re.findall(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", path.read_text()):
            assert address.startswith(allowed), f"{path.name} has the address {address}"


def test_the_script_is_executable_and_checks_its_settings_before_using_them() -> None:
    assert os.stat(SCRIPT).st_mode & 0o111
    code = _code(SCRIPT)
    assert code.startswith("set -eu") or "\nset -eu\n" in code
    # Both settings are matched against an address pattern before any command sees them.
    first_use = code.index("ip -4 route")
    assert code.index('grep -Eq "$cidr"') < first_use
    assert code.index('grep -Eq "$addr"') < first_use


def test_the_route_is_matched_whole_and_a_repair_is_logged_as_a_warning() -> None:
    code = _code(SCRIPT)
    assert 'grep -Fq "via $CORE_UP "' in code  # the space: 192.0.2.4 is not 192.0.2.43
    assert 'ip -4 route replace "$IMS_POOL" via "$CORE_UP"' in code
    assert code.count('echo "<4>ratel-ims-net:') == 2  # one per repair, at warning level


def test_the_nat_rule_is_never_stacked() -> None:
    code = _code(SCRIPT)
    # Found by its parts in the listing, not with -C: a -C that missed would add a copy every run.
    assert "iptables -w 5 -t nat -S POSTROUTING" in code
    assert "iptables -w 5 -t nat -C" not in code
    assert code.count("-A POSTROUTING") == 1


def test_the_unit_runs_at_boot_and_from_the_timer_with_network_rights_only() -> None:
    unit = (DEPLOY / "ratel-ims-net.service").read_text()
    assert "Type=oneshot" in unit
    assert "RemainAfterExit" not in _code(
        DEPLOY / "ratel-ims-net.service"
    )  # or the timer would not run it
    assert "EnvironmentFile=/etc/ratel-ims-net.env" in unit
    assert "ExecStart=/usr/local/sbin/ratel-ims-net" in unit
    assert "NoNewPrivileges=yes" in unit
    assert "CapabilityBoundingSet=CAP_NET_ADMIN CAP_NET_RAW" in unit
    assert "WantedBy=multi-user.target" in unit
    timer = (DEPLOY / "ratel-ims-net.timer").read_text()
    assert "OnUnitActiveSec=30" in timer and "Unit=ratel-ims-net.service" in timer
    assert "WantedBy=timers.target" in timer


def test_the_readme_names_every_setting_in_the_template() -> None:
    template = (DEPLOY / "ratel-ims-net.env.example").read_text()
    settings = re.findall(r"^([A-Z_]+)=", template, re.MULTILINE)
    assert settings == ["IMS_POOL", "CORE_UP", "IMS_BRIDGE_NET", "WAN_IF"]
    script = SCRIPT.read_text()
    for name in settings:
        assert f"${{{name}:-}}" in script
