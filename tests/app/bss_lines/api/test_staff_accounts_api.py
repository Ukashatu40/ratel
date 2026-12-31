"""Staff accounts over HTTP (ADR 0020): the setup code, and what a stolen session cannot do."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from app.bss_lines.domain.staff import LOCKOUT, MAX_FAILED_LOGINS, SETUP_CODE_MAX_AGE
from app.db import Base
from tests.app.bss_lines.desk_helpers import PASSWORD, add_staff, make_app, signed_in, utc
from tests.app.bss_money.sqlite_database import sqlite_engine

T0 = utc(2026, 12, 24, 9, 0)
NEW_PASSWORD = "chosen by the person alone"  # synthetic: belongs to no real account


class Clock:
    now = T0

    def __call__(self):  # type: ignore[no-untyped-def]
        return self.now


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


@pytest.fixture
def factory(tmp_path: Path) -> Iterator[sessionmaker[Session]]:
    engine = sqlite_engine(str(tmp_path / "staff.db"))
    Base.metadata.create_all(engine)
    yield sessionmaker(engine, expire_on_commit=False)
    engine.dispose()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def app(factory: sessionmaker[Session], clock: Clock) -> FastAPI:
    return make_app(factory, clock)


@pytest.fixture
def admin(app: FastAPI, factory: sessionmaker[Session]) -> TestClient:
    return signed_in(app, add_staff(factory, "admin"))  # staff_id 1


def _create(client: TestClient, key: str = "k1", **changes: Any):  # type: ignore[no-untyped-def]
    body = {
        "email": "new@example.test",
        "name": "New Person",
        "role": "agent",
        "current_password": PASSWORD,
        **changes,
    }
    return client.post("/v1/staff", json=body, headers={"Idempotency-Key": key})


def _access(client: TestClient, staff_id: int, key: str = "a1", **changes: Any):  # type: ignore[no-untyped-def]
    body = {"reason": "Moved team", "current_password": PASSWORD, **changes}
    return client.post(f"/v1/staff/{staff_id}/access", json=body, headers={"Idempotency-Key": key})


def _reset(client: TestClient, staff_id: int, key: str = "r1", **changes: Any):  # type: ignore[no-untyped-def]
    body = {"reason": "Forgot it", "current_password": PASSWORD, **changes}
    return client.post(
        f"/v1/staff/{staff_id}/password-reset", json=body, headers={"Idempotency-Key": key}
    )


def _choose(app: FastAPI, code: str, email: str = "new@example.test", password: str = NEW_PASSWORD):  # type: ignore[no-untyped-def]
    return TestClient(app).post(
        "/v1/auth/password", json={"email": email, "setup_code": code, "password": password}
    )


def _login(app: FastAPI, email: str, password: str) -> int:
    return (
        TestClient(app)
        .post("/v1/auth/login", json={"email": email, "password": password})
        .status_code
    )


def _history(factory: sessionmaker[Session]) -> list[tuple[Any, ...]]:
    with factory() as session:
        rows = session.execute(
            text("SELECT action, actor, staff_id, reason, detail FROM desk_audit ORDER BY id")
        )
        return [tuple(r) for r in rows]


def test_a_new_person_chooses_their_own_password_with_the_code(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session]
) -> None:
    made = _create(admin, email=" New@Example.test ")
    assert made.status_code == 201 and made.headers["cache-control"] == "no-store"
    body = made.json()
    assert body["staff"]["email"] == "new@example.test" and body["staff"]["setup_pending"] is True
    assert body["setup_code_expires_at"] == int((T0 + SETUP_CODE_MAX_AGE).timestamp())
    code = body["setup_code"]
    assert _login(app, "new@example.test", code) == 401  # the code is not a password

    assert _choose(app, code).status_code == 204
    assert _login(app, "new@example.test", NEW_PASSWORD) == 200
    assert _choose(app, code, password="another long password").status_code == 401  # used up

    person = admin.get("/v1/staff").json()["staff"][0]
    assert person["name"] == "New Person" and person["setup_pending"] is False
    assert person["last_sign_in_at"] == int(T0.timestamp())
    assert _history(factory)[1:] == [
        ("account_created", "staff:1", 2, "", "agent"),
        ("password_set", "staff:2", 2, "", ""),
    ]


def test_the_code_and_passwords_are_never_stored_or_logged(
    app: FastAPI,
    admin: TestClient,
    factory: sessionmaker[Session],
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.DEBUG):
        code = _create(admin).json()["setup_code"]
        _choose(app, code)
        _access(admin, 2, active=False, reason="a private reason")
    logged = " ".join(f"{r.getMessage()} {vars(r)}" for r in caplog.records)
    for secret in (code, NEW_PASSWORD, PASSWORD, "a private reason", "new@example.test"):
        assert secret not in logged
    with factory() as session:
        stored = str(
            session.execute(text("SELECT * FROM staff_user")).all()
            + session.execute(text("SELECT * FROM desk_audit")).all()
        )
    for secret in (code, NEW_PASSWORD, PASSWORD):
        assert secret not in stored


def test_every_refused_code_is_the_same_401(app: FastAPI, admin: TestClient, clock: Clock) -> None:
    code = _create(admin).json()["setup_code"]
    answers = [_choose(app, "0" * 32), _choose(app, code, email="other@example.test")]
    assert _access(admin, 2, active=False).status_code == 200
    answers.append(_choose(app, code))  # disabled
    assert _access(admin, 2, key="a2", active=True).status_code == 200
    clock.now = T0 + SETUP_CODE_MAX_AGE
    answers.append(_choose(app, code))  # expired
    assert {(r.status_code, r.text) for r in answers} == {(401, answers[0].text)}


def test_a_weak_password_does_not_use_up_the_code(app: FastAPI, admin: TestClient) -> None:
    code = _create(admin).json()["setup_code"]
    assert _choose(app, code, password="aaaaaaaaaaaaaaa").status_code == 422
    assert _choose(app, code, password="short").status_code == 422
    assert _choose(app, f" {code.upper()} ").status_code == 204  # as people paste and type it


def test_a_session_without_the_password_changes_nothing_and_gets_locked_out(
    admin: TestClient, factory: sessionmaker[Session], clock: Clock
) -> None:
    """The stolen session: it holds the cookie, not the password."""
    before = _history(factory)
    for n in range(MAX_FAILED_LOGINS):
        refused = _create(admin, key=f"g{n}", current_password="a guess at it")
        assert refused.status_code == 403
        assert refused.json()["error"]["code"] == "wrong_password"
    # locked now, so even the right password is refused, on every kind of change
    assert _create(admin).status_code == 403
    assert _access(admin, 1, active=False).json()["error"]["code"] == "wrong_password"
    assert _reset(admin, 1).status_code == 403
    assert _history(factory) == before
    assert len(admin.get("/v1/staff").json()["staff"]) == 1
    clock.now = T0 + LOCKOUT + timedelta(seconds=1)
    assert _create(admin).status_code == 201


def test_the_right_password_clears_earlier_wrong_ones(admin: TestClient) -> None:
    for n in range(MAX_FAILED_LOGINS - 1):
        _create(admin, key=f"g{n}", current_password="a guess at it")
    assert _create(admin).status_code == 201
    _create(admin, key="g9", current_password="a guess at it")
    assert _access(admin, 2, role="noc").status_code == 200


def test_changing_a_role_or_disabling_ends_the_sessions(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session]
) -> None:
    agent = signed_in(app, add_staff(factory, "agent"))
    changed = _access(admin, 2, role="noc")
    assert changed.status_code == 200 and changed.json()["role"] == "noc"
    assert agent.get("/v1/auth/me").status_code == 401
    again = signed_in(app, "agent@example.test")
    assert _access(admin, 2, key="a2", active=False, role="agent").json()["active"] is False
    assert again.get("/v1/auth/me").status_code == 401
    assert _login(app, "agent@example.test", PASSWORD) == 401
    assert _history(factory)[2:] == [
        ("role_changed", "staff:1", 2, "Moved team", "agent to noc"),
        ("role_changed", "staff:1", 2, "Moved team", "noc to agent"),
        ("account_disabled", "staff:1", 2, "Moved team", ""),
    ]


def test_what_is_already_so_changes_and_records_nothing(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session]
) -> None:
    agent = signed_in(app, add_staff(factory, "agent"))
    before = _history(factory)
    assert _access(admin, 2, role="agent", active=True).status_code == 200
    assert _history(factory) == before and agent.get("/v1/auth/me").status_code == 200


def test_a_reset_stops_the_old_password_and_ends_the_sessions(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session]
) -> None:
    email = add_staff(factory, "agent")
    agent = signed_in(app, email)
    first = _reset(admin, 2).json()["setup_code"]
    assert agent.get("/v1/auth/me").status_code == 401
    assert _login(app, email, PASSWORD) == 401
    second = _reset(admin, 2, key="r2").json()["setup_code"]
    assert _choose(app, first, email=email).status_code == 401  # replaced by the second
    assert _choose(app, second, email=email).status_code == 204


def test_nobody_changes_their_own_account_here(admin: TestClient) -> None:
    """The caller is an active admin and stays one, so one always remains."""
    for refused in (_access(admin, 1, active=False), _access(admin, 1, role="agent")):
        assert refused.status_code == 409
    assert _reset(admin, 1).status_code == 409


def test_a_disabled_account_is_not_reset_and_an_unknown_one_not_found(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    add_staff(factory, "agent")
    assert _access(admin, 2, active=False).status_code == 200
    assert _reset(admin, 2).status_code == 409
    for missing in (99, 2**31, 2**70):
        assert _access(admin, missing, key=f"m{missing}", active=False).status_code == 404
        assert _reset(admin, missing, key=f"n{missing}").status_code == 404


def test_a_repeat_returns_the_account_without_a_second_code(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session]
) -> None:
    code = _create(admin).json()["setup_code"]
    repeat = _create(admin)
    assert repeat.status_code == 201
    assert repeat.json()["setup_code"] is None and repeat.json()["staff"]["staff_id"] == 2
    assert _reset(admin, 2).json()["setup_code"] is not None
    assert _reset(admin, 2).json()["setup_code"] is None
    assert _choose(app, code).status_code == 401  # the reset replaced it
    assert len(_history(factory)) == 3


def test_a_repeated_access_change_does_not_undo_a_later_one(
    admin: TestClient, factory: sessionmaker[Session]
) -> None:
    add_staff(factory, "agent")
    assert _access(admin, 2, key="old", active=False).json()["active"] is False
    assert _access(admin, 2, key="new", active=True).json()["active"] is True
    assert _access(admin, 2, key="old", active=False).json()["active"] is True


def test_one_key_for_two_changes_and_a_taken_email_are_conflicts(admin: TestClient) -> None:
    assert _create(admin).status_code == 201
    assert _create(admin, email="other@example.test").status_code == 409
    assert _reset(admin, 2, key="k1").status_code == 409
    assert _create(admin, key="k2", email="NEW@example.test").status_code == 409


@pytest.mark.parametrize(
    "bad",
    [
        {"email": "not an email"},
        {"name": "   "},
        {"role": "root"},
        {"current_password": ""},
        {"password": "chosen by the admin"},  # not a field: an admin never sets one
    ],
)
def test_a_bad_new_account_is_refused(admin: TestClient, bad: dict[str, str]) -> None:
    assert _create(admin, **bad).status_code == 422


def test_an_access_change_needs_a_change_a_reason_and_a_key(admin: TestClient) -> None:
    assert _access(admin, 2).status_code == 422
    assert _access(admin, 2, active=False, reason="  x  ").status_code == 422
    body = {"active": False, "reason": "Left us", "current_password": PASSWORD}
    assert admin.post("/v1/staff/2/access", json=body).status_code == 422


def test_an_auditor_reads_accounts_and_changes_none(
    app: FastAPI, factory: sessionmaker[Session]
) -> None:
    auditor = signed_in(app, add_staff(factory, "auditor"))
    listed = auditor.get("/v1/staff")
    assert listed.status_code == 200 and "password" not in listed.text and "hash" not in listed.text
    refused = [_create(auditor), _access(auditor, 1, active=False), _reset(auditor, 1)]
    assert [r.json()["error"]["code"] for r in refused] == ["forbidden"] * 3


def test_the_list_shows_a_lockout_only_while_it_lasts(
    app: FastAPI, admin: TestClient, factory: sessionmaker[Session], clock: Clock
) -> None:
    email = add_staff(factory, "agent")
    for _ in range(MAX_FAILED_LOGINS):
        _login(app, email, "wrong password entirely")
    locked = admin.get("/v1/staff").json()["staff"][1]
    assert locked["locked_until"] == int((T0 + LOCKOUT).timestamp())
    clock.now = T0 + LOCKOUT
    assert admin.get("/v1/staff").json()["staff"][1]["locked_until"] is None
