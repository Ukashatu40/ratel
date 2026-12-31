"""RATEL_LINK_ATTACH_POOL (ADR 0019): off when unset or empty, never overlapping the line pool."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from ratel_link.config import Settings


def test_unset_or_empty_means_router_mode_is_off() -> None:
    assert Settings().ratel_link_attach_pool is None
    assert Settings(ratel_link_attach_pool="").ratel_link_attach_pool is None


def test_a_pool_beside_the_line_pool_is_accepted() -> None:
    s = Settings(ratel_link_ue_pool="10.45.128.0/17", ratel_link_attach_pool="10.45.127.0/24")
    assert s.ratel_link_attach_pool == "10.45.127.0/24"


@pytest.mark.parametrize(
    "pool", ["10.45.128.0/24", "10.45.0.0/16", "8.8.8.0/24", "10.45.127.0/31", "10.45.127.5/24"]
)
def test_overlapping_public_tiny_or_untidy_pools_are_refused(pool: str) -> None:
    with pytest.raises(ValidationError):
        Settings(ratel_link_ue_pool="10.45.128.0/17", ratel_link_attach_pool=pool)
