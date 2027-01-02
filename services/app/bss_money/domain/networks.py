"""Which network a number was given to, by its first digits. Pure: no I/O.

From the NCC's National Numbering Plan, as updated on 29 November 2026: https://ncc.gov.ng/node/498.
Public data. How to update it: docs/runbooks/noc-calls.md.

For reading only. A number keeps its first network's digits when its owner moves it to another one
(number portability), and nothing we receive says so: never price, route or settle a call by this.
"""

from __future__ import annotations

from enum import StrEnum


class Network(StrEnum):
    MTN = "mtn"
    AIRTEL = "airtel"
    GLO = "glo"
    T2 = "t2"  # 9mobile until 2025; the NCC still writes EMTS Limited (9Mobile)
    NTEL = "ntel"
    SMILE = "smile"
    MAFAB = "mafab"
    LANDLINE = "landline"  # a number with an area code, whoever runs it
    SHARED = "shared"  # 0700 and 0800, which many companies share
    OTHER_NIGERIAN = "other_nigerian"  # a small network in the NCC's table
    INTERNATIONAL = "international"
    UNKNOWN = "unknown"  # not in the NCC's table, or not a whole number: never a guess


# The first digits after 234 (0803 is "803"). No prefix begins another, so their order is nothing.
PREFIXES: dict[Network, tuple[str, ...]] = {
    Network.MTN: (
        "703", "704", "706", "707", "803", "806", "810", "813", "814", "816", "903", "906", "910",
        "913", "916", "7025", "7026",
    ),
    Network.AIRTEL: (
        "701", "708", "802", "808", "812", "901", "902", "904", "907", "911", "912",
    ),
    Network.GLO: ("705", "805", "807", "811", "815", "905", "915"),
    Network.T2: ("809", "817", "818", "908", "909"),
    Network.NTEL: ("804",),
    Network.SMILE: ("7020",),
    Network.MAFAB: ("8010",),
    Network.LANDLINE: ("2",),
    Network.SHARED: ("700", "800"),
    Network.OTHER_NIGERIAN: (
        "7023", "7100", "7104", "7107", "7120", "7124", "7130", "7180", "7187", "7190", "7200",
        "7210", "7220", "7230", "7240", "7250", "7260", "71270", "71340", "71341", "71940", "71941",
        "71970", "70220000", "70220001",
    ),
}  # fmt: skip
