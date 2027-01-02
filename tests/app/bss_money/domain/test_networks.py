"""The prefix table against the NCC's own rows (National Numbering Plan, 29 November 2026)."""

from __future__ import annotations

from itertools import permutations

import pytest

from app.bss_money.domain.networks import PREFIXES, Network

# The first and last number of every mobile row in the NCC's table, without the leading 0.
WHOLE_CODES = {  # 10,000,000 numbers each
    Network.MTN: "703 704 706 707 803 806 810 813 814 816 903 906 910 913 916",
    Network.AIRTEL: "701 708 802 808 812 901 902 904 907 911 912",
    Network.GLO: "705 805 807 811 815 905 915",
    Network.T2: "809 817 818 908 909",
    Network.NTEL: "804",
}
ROWS = [
    *(
        (network, code + "0000000", code + "9999999")
        for network, codes in WHOLE_CODES.items()
        for code in codes.split()
    ),
    (Network.MTN, "7025000000", "7026999999"),
    (Network.SMILE, "7020000000", "7020999999"),
    (Network.MAFAB, "8010000000", "8010999999"),
    (Network.OTHER_NIGERIAN, "7022000000", "7022000199"),
    (Network.OTHER_NIGERIAN, "7023000000", "7023999999"),
    (Network.OTHER_NIGERIAN, "7120000000", "7120999999"),
    (Network.OTHER_NIGERIAN, "7127000000", "7127099999"),
    (Network.OTHER_NIGERIAN, "7134000000", "7134199999"),
    (Network.OTHER_NIGERIAN, "7194000000", "7194199999"),
    (Network.OTHER_NIGERIAN, "7197000000", "7197099999"),
    (Network.OTHER_NIGERIAN, "7260000000", "7260999999"),
    (Network.SHARED, "7000000000", "7008199999"),
    (Network.SHARED, "8000000000", "8008199999"),
    (Network.LANDLINE, "2012490000", "2012499999"),
]


def named(number: str) -> set[Network]:
    return {n for n, starts in PREFIXES.items() if number.startswith(starts)}


@pytest.mark.parametrize(("network", "first", "last"), ROWS)
def test_the_ends_of_each_row_get_its_name(network: Network, first: str, last: str) -> None:
    assert named(first) == named(last) == {network}


@pytest.mark.parametrize(
    "number",
    [
        *("7021000000", "7021999999", "7022000200", "7024000000", "7027000000"),  # around the 0702s
        *("8011000000", "8190000000", "7090000000", "7127100000", "7134200000", "6000000000"),
    ],
)
def test_a_number_the_ncc_gave_nobody_has_no_name(number: str) -> None:
    assert named(number) == set()


def test_no_prefix_begins_another_so_their_order_does_not_matter() -> None:
    every = [p for starts in PREFIXES.values() for p in starts]
    assert not [(a, b) for a, b in permutations(every, 2) if b.startswith(a)]


def test_every_network_has_prefixes_but_the_two_that_cannot() -> None:
    assert set(Network) - set(PREFIXES) == {Network.INTERNATIONAL, Network.UNKNOWN}
