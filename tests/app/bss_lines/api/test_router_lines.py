"""Desk phones (router mode, ADR 0019) in RatelBSS, on SQLite with the fake RatelLink client.

Synthetic data only. A desk phone line tells RatelLink first, at activation and when staff switch
it; if RatelLink refuses, nothing changes here.
"""

# The fixtures are imported from test_lines.py, so pytest finds them; their names as parameters
# then look like redefinitions to the linter.
# ruff: noqa: F811

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.bss_lines.models.lines import Line, LineAudit
from app.bss_lines.services.ratel_link_client import RatelLinkError
from tests.app.bss_lines.api.test_lines import (  # noqa: F401 (pytest fixtures)
    _activate,
    client_with_seeded_line,
    fake_client,
)
from tests.app.bss_lines.fakes import FakeRatelLinkClient, RecordedRouterMode


def _switch(client: TestClient, line_id: int, enabled: object, key: str = "router-1"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/v1/lines/{line_id}/router-mode",
        json={"enabled": enabled},
        headers={"Idempotency-Key": key},
    )


def _db(client: TestClient):  # type: ignore[no-untyped-def]
    return client.app.state.session_factory()  # type: ignore[attr-defined]


def test_a_line_is_a_handset_unless_marked(client_with_seeded_line: TestClient) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    assert client_with_seeded_line.get(f"/v1/lines/{line_id}").json()["router_device"] is False


def test_switching_on_tells_ratel_link_and_records_it(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    r = _switch(client_with_seeded_line, line_id, True)
    assert r.status_code == 200 and r.json()["router_device"] is True
    assert [c for c in fake_client.calls if isinstance(c, RecordedRouterMode)] == [
        RecordedRouterMode("/router-mode", "621000000000001", True, "router-1")
    ]
    with _db(client_with_seeded_line) as s:
        reasons = s.scalars(select(LineAudit.reason).where(LineAudit.line_id == line_id)).all()
    assert "desk phone (WiFi router) mode on" in reasons


def test_activation_of_a_desk_phone_sets_router_mode_before_activate(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    with _db(client_with_seeded_line) as s:
        s.get(Line, line_id).router_device = True
        s.commit()
    assert _activate(client_with_seeded_line, line_id).status_code == 200
    assert [c.endpoint for c in fake_client.calls] == ["/router-mode", "/activate"]


def test_activation_of_a_handset_never_calls_router_mode(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    assert _activate(client_with_seeded_line, line_id).status_code == 200
    assert [c.endpoint for c in fake_client.calls] == ["/activate"]


def test_a_refusal_from_ratel_link_changes_nothing(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    fake_client.fail_on_router_mode = RatelLinkError("no", status=503)
    assert _switch(client_with_seeded_line, line_id, True).status_code == 502
    assert client_with_seeded_line.get(f"/v1/lines/{line_id}").json()["router_device"] is False


def test_switching_twice_records_one_change(client_with_seeded_line: TestClient) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    _switch(client_with_seeded_line, line_id, True, "a")
    _switch(client_with_seeded_line, line_id, True, "b")
    with _db(client_with_seeded_line) as s:
        reasons = s.scalars(select(LineAudit.reason).where(LineAudit.line_id == line_id)).all()
    assert reasons.count("desk phone (WiFi router) mode on") == 1


def test_switching_off_again(client_with_seeded_line: TestClient) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    _switch(client_with_seeded_line, line_id, True, "a")
    r = _switch(client_with_seeded_line, line_id, False, "b")
    assert r.status_code == 200 and r.json()["router_device"] is False


def test_a_terminated_line_cannot_be_switched(client_with_seeded_line: TestClient) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    with _db(client_with_seeded_line) as s:
        s.get(Line, line_id).state = "terminated"
        s.commit()
    assert _switch(client_with_seeded_line, line_id, True).status_code == 409


def test_enabled_must_be_a_real_boolean(client_with_seeded_line: TestClient) -> None:
    line_id = client_with_seeded_line.seeded_line_id  # type: ignore[attr-defined]
    for value in (0, 1, "true", None):
        assert _switch(client_with_seeded_line, line_id, value).status_code == 422


def test_an_unknown_line_is_404(client_with_seeded_line: TestClient) -> None:
    assert _switch(client_with_seeded_line, 9999, True).status_code == 404
