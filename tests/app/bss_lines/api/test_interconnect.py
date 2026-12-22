"""Exercise the logged-in operator and the independent trunk gate using synthetic lines."""

# ruff: noqa: F811
from typing import Any

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select

from app.bss_lines.models.lines import InterconnectAccess, Line, LineAudit, Number
from tests.app.bss_lines.api.test_lines import client_with_seeded_line, fake_client  # noqa: F401
from tests.app.bss_lines.desk_helpers import add_staff, signed_in

NUMBER = "2342064739510"
GATE = "/v1/pay/calls/interconnect"
HEADER = {"Authorization": "Bearer test-gateway"}


def setup(client: Any) -> tuple[str, TestClient]:
    app = client.app
    app.state.settings.pay_api_key = SecretStr("test-gateway")
    factory = app.state.session_factory
    with factory.begin() as db:
        line = db.get(Line, client.seeded_line_id)
        db.add(Number(msisdn=NUMBER, state="in_use"))
        line.msisdn = NUMBER
        line.state = "active"
    return f"/v1/lines/{client.seeded_line_id}/interconnect", signed_in(
        app, add_staff(factory, "admin")
    )


def test_interconnect_permission_and_audit(client_with_seeded_line: Any) -> None:
    care = client_with_seeded_line
    path, admin = setup(care)
    initial = {"enabled": False, "can_enable": True, "version": 0}
    assert care.get(path).json() == initial
    change = {"enabled": True, "version": 0}
    assert TestClient(care.app).get(path).status_code == 401
    for role in ("noc", "auditor", "agent"):
        person = (
            care
            if role == "agent"
            else signed_in(care.app, add_staff(care.app.state.session_factory, role))
        )
        assert person.get(path).json() == initial
        assert person.post(path, json=change).status_code == 403
    assert admin.post(path, json={**change, "enabled": "yes"}).status_code == 422
    assert admin.post(path, json={**change, "caller": NUMBER}).status_code == 422
    assert admin.post(GATE, json={"caller": NUMBER}).status_code == 401
    assert admin.post(GATE, json={"caller": "123"}, headers=HEADER).status_code == 422

    def check(want: str) -> None:
        r = admin.post(GATE, json={"caller": NUMBER}, headers=HEADER)
        assert r.status_code == 200 and r.text == want and r.headers["cache-control"] == "no-store"
        assert admin.post(GATE, json={"caller": "2342064739511"}, headers=HEADER).text == "deny"

    check("deny")
    for _ in range(2):
        assert admin.post(path, json=change).json() == dict(initial, enabled=True, version=1)
    check("allow")
    assert admin.post(path, json={"enabled": False, "version": 1}).json() == dict(
        initial, version=2
    )
    check("deny")
    assert admin.post(path, json=change).status_code == 409
    with care.app.state.session_factory() as db:
        events = db.scalars(select(LineAudit).order_by(LineAudit.id)).all()
        assert [x.reason for x in events] == [
            "Outgoing interconnect turned on",
            "Outgoing interconnect turned off",
        ]
        assert all(
            x.from_state == x.to_state == "active" and x.actor.startswith("staff:") for x in events
        )


@pytest.mark.parametrize(
    ("state", "allowed"),
    [
        ("out_of_data", True),
        ("expired", True),
        ("awaiting_activation", False),
        ("suspended", False),
        ("terminated", False),
    ],
)
def test_line_lifecycle_and_reassignment(
    client_with_seeded_line: Any, state: str, allowed: bool
) -> None:
    care = client_with_seeded_line
    path, admin = setup(care)
    with care.app.state.session_factory.begin() as db:
        db.get(Line, care.seeded_line_id).state = state
        db.add(InterconnectAccess(msisdn=NUMBER, line_id=None, enabled=True, version=1))
        db.add(InterconnectAccess(msisdn="2342064739555", line_id=None, enabled=True, version=1))
    assert admin.post(GATE, json={"caller": "2342064739555"}, headers=HEADER).text == "allow"
    assert admin.post(GATE, json={"caller": NUMBER}, headers=HEADER).text == "deny"
    assert not admin.get(path).json()["enabled"]
    assert admin.post(path, json={"enabled": True, "version": 0}).status_code == (
        200 if allowed else 409
    )
    assert admin.post(GATE, json={"caller": NUMBER}, headers=HEADER).text == (
        "allow" if allowed else "deny"
    )
    if allowed:
        with care.app.state.session_factory.begin() as db:
            db.get(Line, care.seeded_line_id).state = "suspended"
        assert admin.post(GATE, json={"caller": NUMBER}, headers=HEADER).text == "deny"
        assert admin.post(path, json={"enabled": False, "version": 1}).status_code == 200
