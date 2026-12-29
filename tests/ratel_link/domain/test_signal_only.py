from ipaddress import IPv4Address, IPv4Network

import pytest
from pydantic import SecretStr

from ratel_link.domain.signal_only import RANGES, address, check_reservations, pending
from tests.synthetic import SYNTHETIC_KI_HEX, SYNTHETIC_OPC_HEX

KI, OPC = SecretStr(SYNTHETIC_KI_HEX), SecretStr(SYNTHETIC_OPC_HEX)


def test_insert_only_ipv4_shared_apn() -> None:
    fields = pending(offset=7559, ki=KI, opc=OPC)
    assert not fields.owned
    doc = fields.created_only
    assert "msisdn" not in doc and "security.sqn" not in doc
    assert doc["network_access_mode"] == 2
    (network,) = doc["slice"]
    (session,) = network["session"]
    assert session["name"] == "ratelplus.net"
    assert session["type"] == 1
    assert session["ue"] == {"ipv4": "10.45.93.137"}
    assert not session["pcc_rule"]
    assert "redacted" in repr(fields)


def test_all_fixed_addresses_in_guarded_blocks() -> None:
    addresses = {IPv4Address(address(i)) for i in range(10_000)}
    assert len(addresses) == 10_000
    assert all(any(ip in net for net in RANGES) for ip in addresses)
    assert all(
        not addresses.intersection((net[0], net[1], net.broadcast_address)) for net in RANGES
    )
    assert address(8188) == "10.45.95.254"
    assert address(8189) == "10.45.96.2"


@pytest.mark.parametrize("offset", [-1, 10_000, True])
def test_invalid_position(offset: int) -> None:
    with pytest.raises(ValueError, match="Outside batch"):
        address(offset)


def test_incomplete_credential_rejected() -> None:
    with pytest.raises(ValueError, match="format"):
        pending(offset=0, ki=SecretStr(""), opc=OPC)


def test_guarded_pools_must_be_reserved() -> None:
    check_reservations(map(IPv4Network, ("10.45.0.0/18", "10.45.128.0/17", "10.45.127.0/24")))
    for pool in ("10.45.0.0/16", "10.45.64.0/32", "10.45.111.255/32"):
        with pytest.raises(ValueError, match="conflicting"):
            check_reservations([IPv4Network(pool)])
    with pytest.raises(ValueError, match="Missing"):
        check_reservations([])
