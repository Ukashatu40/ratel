"""Moving a line to another plan, on SQLite with the fake RatelLink client.

Synthetic data only. The line's plan decides what "Renew plan" buys, the line's speeds and what
happens when data runs out. RatelLink is told first, and only when the line's state has speeds of
its own; if it refuses, nothing changes here.
"""

# The fixtures are imported from test_lines.py, so pytest finds them; their names as parameters
# then look like redefinitions to the linter.
# ruff: noqa: F811

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.bss_lines.models.lines import Line, LineAudit, Plan
from app.bss_lines.services.plan_change import PlanHasNoSlowSpeeds, speeds_to_send
from app.bss_lines.services.ratel_link_client import RatelLinkError
from tests.app.bss_lines.api.test_lines import (  # noqa: F401 (pytest fixtures)
    _activate,
    client_with_seeded_line,
    fake_client,
)
from tests.app.bss_lines.fakes import FakeRatelLinkClient, RecordedData

IMSI = "621000000000001"


def _db(client: TestClient):  # type: ignore[no-untyped-def]
    return client.app.state.session_factory()  # type: ignore[attr-defined]


def _plan(client: TestClient, name: str, **changes: object) -> int:
    values: dict[str, object] = {
        "name": name,
        "price_kobo": 350000,
        "validity_days": 30,
        "data_bytes": 15_000_000_000,
        "speed_ul_mbps": 10.0,
        "speed_dl_mbps": 30.0,
        "slow_ul_mbps": None,
        "slow_dl_mbps": None,
        "channels": "desk",
        "on_exhaustion": "stop",
        "state": "on_sale",
    }
    values.update(changes)
    with _db(client) as s:
        plan = Plan(**values)
        s.add(plan)
        s.commit()
        return plan.plan_id


def _move(client: TestClient, line_id: int, plan_id: object, key: str = "plan-1"):  # type: ignore[no-untyped-def]
    return client.post(
        f"/v1/lines/{line_id}/plan", json={"plan_id": plan_id}, headers={"Idempotency-Key": key}
    )


def _set_state(client: TestClient, line_id: int, state: str) -> None:
    with _db(client) as s:
        s.get(Line, line_id).state = state
        s.commit()


def _line(client: TestClient, line_id: int) -> tuple[int, str]:
    with _db(client) as s:
        line = s.get(Line, line_id)
        return line.plan_id, line.state


def _reasons(client: TestClient, line_id: int) -> list[str]:
    with _db(client) as s:
        return list(s.scalars(select(LineAudit.reason).where(LineAudit.line_id == line_id)))


def _data_calls(fake: FakeRatelLinkClient) -> list[RecordedData]:
    return [c for c in fake.calls if isinstance(c, RecordedData)]


def test_an_active_line_moves_and_ratel_link_gets_the_new_speeds_first(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    assert _activate(c, line_id).status_code == 200
    plus = _plan(c, "Ratel Plus")

    r = _move(c, line_id, plus)

    assert r.status_code == 200
    assert _line(c, line_id) == (plus, "active")
    assert _data_calls(fake_client) == [RecordedData("/data", IMSI, "full", 10.0, 30.0, "plan-1")]
    assert any(
        reason.startswith("plan changed from ") and reason.endswith(" to Ratel Plus")
        for reason in _reasons(c, line_id)
    )
    assert c.get(f"/v1/lines/{line_id}").json()["plan_id"] == plus


def test_a_line_that_is_not_in_service_moves_without_a_call_to_ratel_link(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    plus = _plan(c, "Ratel Plus")  # stops when the data runs out
    back = _line(c, line_id)[0]
    # Not yet activated, expired, suspended, and out of data on a plan that stops: bringing the
    # line back sends the plan's speeds, so nothing is sent now.
    for n, state in enumerate(("awaiting_activation", "expired", "suspended", "out_of_data")):
        _set_state(c, line_id, state)
        assert _move(c, line_id, plus, key=f"there-{n}").status_code == 200, state
        assert _line(c, line_id) == (plus, state)
        assert fake_client.calls == [], state
        _set_state(c, line_id, "awaiting_activation")
        assert _move(c, line_id, back, key=f"back-{n}").status_code == 200, state
    assert fake_client.calls == []


def test_out_of_data_on_a_plan_that_slows_gets_the_new_slow_speeds(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    slow = _plan(c, "Slow plan", on_exhaustion="slow", slow_ul_mbps=0.5, slow_dl_mbps=1.0)
    _set_state(c, line_id, "out_of_data")

    assert _move(c, line_id, slow).status_code == 200

    assert _data_calls(fake_client) == [RecordedData("/data", IMSI, "slow", 0.5, 1.0, "plan-1")]


def test_a_plan_that_slows_without_slow_speeds_is_never_sent_as_it_is() -> None:
    # The database refuses such a plan (a CHECK on the table); this is the guard behind it.
    broken = Plan(speed_ul_mbps=10.0, speed_dl_mbps=20.0, on_exhaustion="slow")
    with pytest.raises(PlanHasNoSlowSpeeds):
        speeds_to_send("out_of_data", broken)


def test_a_refusal_from_ratel_link_changes_nothing(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    assert _activate(c, line_id).status_code == 200
    plus = _plan(c, "Ratel Plus")
    before = _line(c, line_id)[0]
    fake_client.fail_on_data = RatelLinkError("no", status=503)

    r = _move(c, line_id, plus)

    assert r.status_code == 502
    assert _line(c, line_id)[0] == before
    assert not any("plan changed" in reason for reason in _reasons(c, line_id))


def test_a_repeat_changes_nothing_and_writes_no_second_history_line(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    assert _activate(c, line_id).status_code == 200
    plus = _plan(c, "Ratel Plus")

    assert _move(c, line_id, plus).status_code == 200
    assert _move(c, line_id, plus).status_code == 200  # the same key again
    assert _move(c, line_id, plus, key="plan-2").status_code == 200  # already on it

    assert len(_data_calls(fake_client)) == 1
    assert sum("plan changed" in reason for reason in _reasons(c, line_id)) == 1


def test_only_a_plan_on_sale_can_be_chosen(
    client_with_seeded_line: TestClient, fake_client: FakeRatelLinkClient
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    before = _line(c, line_id)[0]
    retired = _plan(c, "Old plan", state="retired")

    assert _move(c, line_id, retired).status_code == 409
    assert _move(c, line_id, 99999, key="plan-2").status_code == 404
    assert _move(c, 99999, before, key="plan-3").status_code == 404
    assert _line(c, line_id)[0] == before and fake_client.calls == []


def test_a_line_on_a_retired_plan_can_stay_on_it_and_can_leave_it(
    client_with_seeded_line: TestClient,
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    own = _line(c, line_id)[0]
    with _db(c) as s:
        s.get(Plan, own).state = "retired"
        s.commit()
    plus = _plan(c, "Ratel Plus")

    assert _move(c, line_id, own).status_code == 200  # no change asked: not an error
    assert _move(c, line_id, plus, key="plan-2").status_code == 200
    assert _line(c, line_id)[0] == plus
    assert _move(c, line_id, own, key="plan-3").status_code == 409  # no way back to a retired plan


def test_a_terminated_line_cannot_move(client_with_seeded_line: TestClient) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    plus = _plan(c, "Ratel Plus")
    _set_state(c, line_id, "terminated")

    assert _move(c, line_id, plus).status_code == 409


@pytest.mark.parametrize("body", [{}, {"plan_id": 0}, {"plan_id": "x"}, {"plan_id": 2, "x": 1}])
def test_a_malformed_request_is_refused(client_with_seeded_line: TestClient, body: dict) -> None:  # type: ignore[type-arg]
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    r = c.post(f"/v1/lines/{line_id}/plan", json=body, headers={"Idempotency-Key": "k"})
    assert r.status_code == 422


def test_speeds_are_sent_only_for_states_that_have_their_own() -> None:
    plan = Plan(
        speed_ul_mbps=10.0,
        speed_dl_mbps=20.0,
        slow_ul_mbps=0.5,
        slow_dl_mbps=1.0,
        on_exhaustion="slow",
    )
    assert speeds_to_send("active", plan) is not None
    assert speeds_to_send("out_of_data", plan) is not None
    for state in ("awaiting_activation", "expired", "suspended", "terminated"):
        assert speeds_to_send(state, plan) is None
    plan.on_exhaustion = "stop"
    assert speeds_to_send("out_of_data", plan) is None


def test_care_consent_is_audited_and_not_carried_to_a_new_plan(
    client_with_seeded_line: TestClient,
) -> None:
    c = client_with_seeded_line
    line_id = c.seeded_line_id  # type: ignore[attr-defined]
    assert _activate(c, line_id).status_code == 200
    url = f"/v1/lines/{line_id}/renewal"
    status = c.get(url).json()
    assert status["enabled"] is False
    body = {k: status[k] for k in ("version", "plan_id", "price_kobo")} | {"enabled": True}
    assert c.post(url, json=body).json()["enabled"]
    assert _move(c, line_id, _plan(c, "Plus")).status_code == 200
    assert c.post(url, json=body).status_code == 409
    assert not c.get(url).json()["enabled"]
    reasons = _reasons(c, line_id)
    assert any("Auto-renewal ON" in r for r in reasons)
    assert any("Auto-renewal OFF" in r for r in reasons)
