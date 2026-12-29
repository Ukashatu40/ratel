"""Lab-only pre-registration profile. No provisioning action is exposed.

These addresses must be excluded from all ordinary allocations. The matching
UPF and firewall controls must be in force before inserting any lab subscriber.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from ipaddress import IPv4Network

from pydantic import SecretStr

from ratel_link.domain.subscriber import (
    ATTACH_SPEED,
    DATA_APN,
    INTERNET_SESSION_TYPE,
    SubscriberFields,
    ambr_document,
    internet_session,
)

RANGES = (IPv4Network("10.45.64.0/19"), IPv4Network("10.45.96.0/20"))
BATCH_SIZE = 10_000
PACKET_ONLY = 2


def check_reservations(other_pools: Iterable[IPv4Network]) -> None:
    """Reject overlap with normal static, dynamic, IMS and router allocations."""
    pools = tuple(other_pools)
    if not pools or any(net.overlaps(pool) for net in RANGES for pool in pools):
        raise ValueError("Missing or conflicting address reservations")


def address(offset: int) -> str:
    """Use a stable zero-based inventory position, never a filtered row number."""
    if isinstance(offset, bool) or not isinstance(offset, int) or not 0 <= offset < BATCH_SIZE:
        raise ValueError("Outside batch")
    for net in RANGES:
        usable = net.num_addresses - 3
        if offset < usable:
            return str(net[offset + 2])
        offset -= usable
    raise ValueError("Batch too large")


def pending(*, offset: int, ki: SecretStr, opc: SecretStr) -> SubscriberFields:
    """Only create an absent record. Replaying stock must never change a line.

    Use a unique IMSI index. Once verified, the standard activation fields replace
    this sole session with the subscriber's ordinary static address and entitlements.
    An existing bearer keeps its old restrictions until a new connection.
    """
    for item in (ki, opc):
        if not re.fullmatch("[a-fA-F0-9]{32}", item.get_secret_value()):
            raise ValueError("Invalid credential format")
    if DATA_APN != "ratelplus.net" or INTERNET_SESSION_TYPE != 1:
        raise ValueError("Signal-only lab requires the IPv4 ratelplus.net profile")
    ambr = ambr_document(ATTACH_SPEED, ATTACH_SPEED)
    session = internet_session(ambr, address(offset))
    return SubscriberFields(
        owned={},
        created_only={
            "security.k": ki.get_secret_value().upper(),
            "security.opc": opc.get_secret_value().upper(),
            "security.op": None,
            "security.amf": "8000",
            "ambr": ambr,
            "slice": [{"sst": 1, "default_indicator": True, "session": [session]}],
            "subscriber_status": 0,
            "operator_determined_barring": 0,
            "access_restriction_data": 32,
            "network_access_mode": PACKET_ONLY,
            "schema_version": 1,
            "imeisv": [],
            "mme_host": [],
            "mme_realm": [],
            "mm_realm": [],
            "mme_timestamp": [],
            "purge_flag": [],
            "subscribed_rau_tau_timer": 12,
            "__v": 0,
        },
    )
