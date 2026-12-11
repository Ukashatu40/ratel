"""Which lines have their internet stopped on core-up (ADR 0016)."""

from __future__ import annotations

import pytest

from app.bss_lines.domain.data_gate import (
    GATED_STATES,
    block_version,
    data_stopped,
    repair_mode,
)
from app.bss_lines.domain.state_machine import DataMode, LineState, OnExhaustion


@pytest.mark.parametrize(
    ("state", "on_exhaustion", "stopped"),
    [
        ("expired", "stop", True),
        ("expired", "slow", True),  # the plan ended: no internet whatever the plan says
        ("out_of_data", "stop", True),
        ("out_of_data", "slow", False),  # slowed by RatelLink, not stopped
        ("active", "stop", False),
        ("awaiting_activation", "stop", False),
        ("suspended", "stop", False),  # off the network already
        ("terminated", "stop", False),
    ],
)
def test_which_lines_have_their_data_stopped(state: str, on_exhaustion: str, stopped: bool) -> None:
    assert data_stopped(state, on_exhaustion) is stopped


def test_only_the_gated_states_can_be_stopped() -> None:
    assert set(GATED_STATES) == {"expired", "out_of_data"}


def test_the_version_follows_the_list_not_its_order() -> None:
    a, b = "621000000000001", "621000000000002"
    assert block_version([a, b]) == block_version([b, a, a])
    assert block_version([a]) != block_version([a, b])
    assert len(block_version([])) == 16


# ---------------------------------------------------------------------------
# The one-off repair (ADR 0016, rollout step 5): which /data mode puts the data APN back.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "on_exhaustion", "expected"),
    [
        ("active", "slow", DataMode.FULL),
        ("active", "stop", DataMode.FULL),
        ("out_of_data", "slow", DataMode.SLOW),
        ("out_of_data", "stop", DataMode.FULL),  # the gate blocks it; the APN must be there
        ("expired", "slow", DataMode.FULL),
        ("expired", "stop", DataMode.FULL),
        ("awaiting_activation", "stop", None),
        ("suspended", "stop", None),
        ("terminated", "slow", None),
    ],
)
def test_repair_gives_every_line_in_service_its_data_apn_back(
    state: str, on_exhaustion: str, expected: DataMode | None
) -> None:
    assert repair_mode(state, on_exhaustion) is expected


def test_repair_never_turns_data_off() -> None:
    for state in LineState:
        for on_exhaustion in OnExhaustion:
            assert repair_mode(state.value, on_exhaustion.value) is not DataMode.OFF
