"""Which lines have their internet stopped on core-up (ADR 0016)."""

from __future__ import annotations

import pytest

from app.bss_lines.domain.data_gate import GATED_STATES, block_version, data_stopped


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
