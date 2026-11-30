"""Pure rules of the data gate (ADR 0016): addresses, and the nft script."""

from __future__ import annotations

import pytest

from services.meter_agent.gate.rules import (
    GateConfigError,
    nft_script,
    parse_addresses,
    resolve,
)

A, B, C = "621000000000001", "621000000000002", "621000000000003"


def test_resolve_finds_each_blocked_line_address_and_counts_the_rest() -> None:
    book = {"10.45.0.10": A, "10.45.0.2": B, "10.45.0.9": "621000000000099"}
    got = resolve([B, A, C], book)
    assert got.addresses == ("10.45.0.2", "10.45.0.10")  # numeric order, not text order
    assert got.unresolved == 1  # C has no address yet


def test_resolve_never_passes_on_something_that_is_not_an_ipv4_address() -> None:
    got = resolve([A], {"10.45.0.1; drop table": A, "::1": A})
    assert got.addresses == ()
    assert got.unresolved == 1


def test_allowed_addresses_are_checked_sorted_and_unique() -> None:
    assert parse_addresses(" 192.0.2.9, 192.0.2.10,,192.0.2.9 ") == ("192.0.2.9", "192.0.2.10")
    assert parse_addresses("") == ()
    with pytest.raises(GateConfigError):
        parse_addresses("192.0.2.1, example.com")


def test_the_script_replaces_both_sets_in_one_transaction() -> None:
    script = nft_script("inet", "ratel_gate", "blocked", "allowed", ["10.45.0.5"], ["192.0.2.3"])
    assert script.splitlines() == [
        "flush set inet ratel_gate blocked",
        "add element inet ratel_gate blocked { 10.45.0.5 }",
        "flush set inet ratel_gate allowed",
        "add element inet ratel_gate allowed { 192.0.2.3 }",
    ]


def test_an_empty_list_only_flushes() -> None:
    script = nft_script("inet", "ratel_gate", "blocked", "allowed", [], [])
    assert script.splitlines() == [
        "flush set inet ratel_gate blocked",
        "flush set inet ratel_gate allowed",
    ]


@pytest.mark.parametrize(
    ("family", "table", "blocked", "allowed", "addresses"),
    [
        ("bridge", "ratel_gate", "blocked", "allowed", []),
        ("inet", "ratel gate", "blocked", "allowed", []),
        ("inet", "ratel_gate", "blocked;", "allowed", []),
        ("inet", "ratel_gate", "blocked", "allowed", ["10.45.0.5 }; flush ruleset"]),
    ],
)
def test_nothing_but_names_and_addresses_reach_the_script(
    family: str, table: str, blocked: str, allowed: str, addresses: list[str]
) -> None:
    with pytest.raises(ValueError):
        nft_script(family, table, blocked, allowed, addresses, [])
