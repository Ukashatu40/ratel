"""Router mode (ADR 0019) through the real app, with in-memory storage. Synthetic data only.

A router line's subscriber document starts with an attach-only session (its own address from the
attach pool), then the data session on the line's usual address, then ims. Every later operation
keeps that order; deactivation keeps the flag so the line comes back as a router line.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from ratel_link.config import Settings
from ratel_link.main import create_app
from tests.ratel_link.fakes import (
    FakeClock,
    InMemoryApiKeyRepository,
    InMemoryAuditLogRepository,
    InMemoryIpAllocationRepository,
    InMemoryLineStateRepository,
    InMemorySimKeyRepository,
    InMemorySubscriberRepository,
    InMemoryVoiceTemplate,
    StaticKeyProvider,
)
from tests.ratel_link.helpers import all_fakes, register_system
from tests.synthetic import (
    SYNTHETIC_IMS_SESSION,
    SYNTHETIC_IMSI,
    SYNTHETIC_IMSI_2,
    SYNTHETIC_KI_HEX,
    SYNTHETIC_MSISDN,
    SYNTHETIC_OPC_HEX,
)

LINE = f"/v1/lines/{SYNTHETIC_IMSI}"
ACTIVATE = {"msisdn": SYNTHETIC_MSISDN, "speed_ul_mbps": 5, "speed_dl_mbps": 10, "voice": True}


class Env:
    def __init__(self, *, attach_pool: str | None = "10.45.127.0/24") -> None:
        self.api_keys = InMemoryApiKeyRepository()
        self.audit = InMemoryAuditLogRepository()
        self.lines = InMemoryLineStateRepository()
        self.ips = InMemoryIpAllocationRepository()
        self.attach_ips = InMemoryIpAllocationRepository()
        self.subscribers = InMemorySubscriberRepository()
        self.clock = FakeClock()
        app = create_app(
            Settings(ratel_link_ue_pool="10.45.128.0/17", ratel_link_attach_pool=attach_pool),
            **{
                **all_fakes(),
                "api_keys": self.api_keys,
                "sim_keys": InMemorySimKeyRepository(),
                "audit": self.audit,
                "line_states": self.lines,
                "ip_allocations": self.ips,
                "attach_ip_allocations": self.attach_ips,
                "subscribers": self.subscribers,
                "voice_template": InMemoryVoiceTemplate(SYNTHETIC_IMS_SESSION),
            },
            key_provider=StaticKeyProvider(),
            clock=self.clock,
        )
        self.client = TestClient(app, raise_server_exceptions=False)
        token = register_system(self.api_keys, self.clock)
        self.headers = {"Authorization": f"Bearer {token}"}
        for imsi in (SYNTHETIC_IMSI, SYNTHETIC_IMSI_2):
            r = self.post(
                "/v1/sims", {"imsi": imsi, "ki": SYNTHETIC_KI_HEX, "opc": SYNTHETIC_OPC_HEX}
            )
            assert r.status_code == 200

    def post(self, path: str, body: Any) -> Any:
        return self.client.post(path, json=body, headers=self.headers)

    def router(self, enabled: bool, imsi: str = SYNTHETIC_IMSI) -> Any:
        return self.post(f"/v1/lines/{imsi}/router-mode", {"enabled": enabled})

    def sessions(self, imsi: str = SYNTHETIC_IMSI) -> list[tuple[str, str | None]]:
        doc = self.subscribers.documents[imsi]
        return [(s["name"], (s.get("ue") or {}).get("ipv4")) for s in doc["slice"][0]["session"]]

    def line(self) -> dict[str, Any]:
        return dict(self.client.get(LINE, headers=self.headers).json())


@pytest.fixture
def env() -> Env:
    return Env()


def test_router_mode_puts_an_attach_session_first(env: Env) -> None:
    assert env.post(f"{LINE}/activate", ACTIVATE).status_code == 200
    assert env.router(True).status_code == 200
    assert env.sessions() == [
        ("attach", "10.45.127.2"),
        ("ratelplus.net", "10.45.128.2"),
        ("ims", None),
    ]
    body = env.line()
    assert body["router_mode"] is True
    assert body["apns"] == ["attach", "ratelplus.net", "ims"]
    assert body["ue_ip"] == "10.45.128.2"  # the line's address is still the data address


def test_the_attach_session_has_no_rules_and_the_smallest_speed(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    attach = env.subscribers.documents[SYNTHETIC_IMSI]["slice"][0]["session"][0]
    assert attach["pcc_rule"] == []
    assert attach["ambr"] == {
        "downlink": {"value": 1, "unit": 1},
        "uplink": {"value": 1, "unit": 1},
    }
    assert attach["type"] == 1


def test_activating_again_keeps_the_attach_session(env: Env) -> None:
    """The BSS activates again when an expired or suspended line comes back."""
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    env.post(f"{LINE}/activate", {**ACTIVATE, "speed_dl_mbps": 20})
    assert [name for name, _ in env.sessions()] == ["attach", "ratelplus.net", "ims"]
    assert env.sessions()[0] == ("attach", "10.45.127.2")


def test_data_off_and_on_puts_the_data_session_back_after_attach(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    assert env.post(f"{LINE}/data", {"mode": "off"}).status_code == 200
    assert [name for name, _ in env.sessions()] == ["attach", "ims"]
    full = {"mode": "full", "speed_ul_mbps": 5, "speed_dl_mbps": 10}
    assert env.post(f"{LINE}/data", full).status_code == 200
    assert [name for name, _ in env.sessions()] == ["attach", "ratelplus.net", "ims"]
    assert env.line()["apns"] == ["attach", "ratelplus.net", "ims"]


def test_deactivation_releases_the_attach_address_and_keeps_the_flag(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    assert env.post(f"{LINE}/deactivate", {"reason": "suspended"}).status_code == 200
    held = env.attach_ips.find_by_imsi(SYNTHETIC_IMSI)
    assert held is not None and held.state == "released"
    assert env.line()["router_mode"] is True
    env.post(f"{LINE}/activate", ACTIVATE)
    assert env.sessions()[0] == ("attach", "10.45.127.2")  # its own address, back from hold


def test_router_mode_off_removes_the_attach_session(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    assert env.router(False).status_code == 200
    assert [name for name, _ in env.sessions()] == ["ratelplus.net", "ims"]
    assert env.line()["router_mode"] is False
    held = env.attach_ips.find_by_imsi(SYNTHETIC_IMSI)
    assert held is not None and held.state == "released"


def test_a_provisioned_line_only_records_the_flag(env: Env) -> None:
    assert env.router(True).status_code == 200
    assert SYNTHETIC_IMSI not in env.subscribers.documents
    env.post(f"{LINE}/activate", ACTIVATE)
    assert [name for name, _ in env.sessions()] == ["attach", "ratelplus.net", "ims"]


def test_switching_on_twice_changes_nothing_more(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    entries = len(env.audit.entries)
    env.router(True)
    assert len(env.audit.entries) == entries
    assert [name for name, _ in env.sessions()] == ["attach", "ratelplus.net", "ims"]


def test_a_hand_made_attach_session_is_replaced_by_ratel_links(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    hand = {"name": "attach", "type": 1, "ue": {"ipv4": "10.45.127.250"}, "pcc_rule": []}
    env.subscribers.documents[SYNTHETIC_IMSI]["slice"][0]["session"].insert(0, hand)
    env.router(True)
    assert env.sessions()[0] == ("attach", "10.45.127.2")
    assert [name for name, _ in env.sessions()].count("attach") == 1


def test_attach_addresses_are_never_listed_as_assignments(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.router(True)
    listed = env.client.get("/v1/assignments", headers=env.headers).json()["assignments"]
    assert [a["ue_ip"] for a in listed] == ["10.45.128.2"]


def test_other_lines_are_untouched(env: Env) -> None:
    env.post(f"{LINE}/activate", ACTIVATE)
    env.post(f"/v1/lines/{SYNTHETIC_IMSI_2}/activate", ACTIVATE)
    env.router(True)
    assert [name for name, _ in env.sessions(SYNTHETIC_IMSI_2)] == ["ratelplus.net", "ims"]


def test_without_an_attach_pool_it_is_503() -> None:
    e = Env(attach_pool=None)
    e.post(f"{LINE}/activate", ACTIVATE)
    r = e.router(True)
    assert r.status_code == 503
    assert [name for name, _ in e.sessions()] == ["ratelplus.net", "ims"]


def test_an_unknown_line_is_404(env: Env) -> None:
    assert env.router(True, imsi="001010000000099").status_code == 404


def test_the_body_takes_only_enabled(env: Env) -> None:
    r = env.post(f"{LINE}/router-mode", {"enabled": True, "attach_ip": "10.45.127.9"})
    assert r.status_code == 422


@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_enabled_must_be_a_real_boolean(env: Env, value: object) -> None:
    assert env.post(f"{LINE}/router-mode", {"enabled": value}).status_code == 422


def test_it_needs_an_api_key(env: Env) -> None:
    r = env.client.post(f"{LINE}/router-mode", json={"enabled": True})
    assert r.status_code == 401
