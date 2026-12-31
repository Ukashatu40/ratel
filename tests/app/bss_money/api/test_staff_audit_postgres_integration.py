"""Staff accounts and the audit log on a real PostgreSQL: the migration, the locks, the order."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from tests.app.bss_lines.desk_helpers import PASSWORD, add_staff, signed_in
from tests.app.bss_money.api.desk_postgres import Desk
from tests.app.bss_money.api.test_audit_log_api import ALL, EPOCH, seed_histories
from tests.app.bss_money.postgres import Database, db  # noqa: F401

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def _cheap_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("common.passwords._N", 2**10)


def _together(*calls: Callable[[], int]) -> list[int]:
    with ThreadPoolExecutor(len(calls)) as pool:
        return [f.result() for f in [pool.submit(c) for c in calls]]


def test_two_admins_disabling_each_other_leave_one(db: Database) -> None:  # noqa: F811
    desk = Desk(db)  # agent 1, admin 2
    factory = sessionmaker(db.engine, expire_on_commit=False)
    other = signed_in(desk.app, add_staff(factory, "admin", "second@example.test"))

    def disable(client, staff_id: int, key: str) -> int:  # type: ignore[no-untyped-def]
        return client.post(
            f"/v1/staff/{staff_id}/access",
            json={"active": False, "reason": "A dispute", "current_password": PASSWORD},
            headers={"Idempotency-Key": key},
        ).status_code

    for n in range(5):
        results = _together(
            lambda n=n: disable(desk.admin, 3, f"a{n}"),  # type: ignore[misc]
            lambda n=n, other=other: disable(other, 2, f"b{n}"),  # type: ignore[misc]
        )
        assert results.count(200) == 1, results  # the loser is refused: no longer an active admin
        left = db.rows("SELECT staff_id FROM staff_user WHERE role = 'admin' AND active")
        assert len(left) == 1
        db.run("UPDATE staff_user SET active = true, failed_logins = 0, locked_until = NULL")
        desk.admin = signed_in(desk.app, "admin@example.test")
        other = signed_in(desk.app, "second@example.test")


def test_one_key_sent_twice_at_once_makes_one_account_and_one_code(
    db: Database,  # noqa: F811
) -> None:
    desk = Desk(db)
    body = {"email": "n@example.test", "name": "N", "role": "agent", "current_password": PASSWORD}
    codes: list[str | None] = []

    def create() -> int:
        response = desk.admin.post("/v1/staff", json=body, headers={"Idempotency-Key": "same"})
        codes.append(response.json()["setup_code"])
        return response.status_code

    assert _together(create, create, create) == [201] * 3
    assert sum(code is not None for code in codes) == 1
    assert db.scalar("SELECT count(*) FROM staff_user") == 3


def test_a_code_used_twice_at_once_sets_one_password(db: Database) -> None:  # noqa: F811
    desk = Desk(db)
    body = {"email": "n@example.test", "name": "N", "role": "agent", "current_password": PASSWORD}
    made = desk.admin.post("/v1/staff", json=body, headers={"Idempotency-Key": "k"}).json()

    def choose(password: str) -> int:
        return desk.agent.post(
            "/v1/auth/password",
            json={
                "email": "n@example.test",
                "setup_code": made["setup_code"],
                "password": password,
            },
        ).status_code

    results = _together(lambda: choose("first long password"), lambda: choose("second long one"))
    assert sorted(results) == [204, 401]


@pytest.mark.parametrize(
    "statement",
    ["UPDATE desk_audit SET reason = 'x'", "DELETE FROM desk_audit", "TRUNCATE desk_audit"],
)
def test_the_database_refuses_to_change_the_history(
    db: Database,  # noqa: F811
    statement: str,
) -> None:
    Desk(db)
    with pytest.raises(DBAPIError, match="append-only"):
        db.run(statement)


def test_the_downgrade_will_not_drop_a_history(db: Database) -> None:  # noqa: F811
    db.alembic("downgrade", "78b1a05d3f26")
    db.alembic("upgrade", "head")
    Desk(db)
    with pytest.raises(RuntimeError, match="refusing"):
        db.alembic("downgrade", "78b1a05d3f26")


@pytest.mark.parametrize("limit", [1, 3, 200])
def test_the_log_pages_join_up(db: Database, limit: int) -> None:  # noqa: F811
    desk = Desk(db)
    factory = sessionmaker(db.engine)
    with factory() as session, session.begin():
        seed_histories(session)
    seen: list[str] = []
    cursor = ""
    while cursor is not None:
        page = desk.admin.get(
            f"/v1/audit?from={EPOCH}&to={EPOCH + 3600}&limit={limit}&cursor={cursor}"
            if cursor
            else f"/v1/audit?from={EPOCH}&to={EPOCH + 3600}&limit={limit}"
        ).json()
        seen += [i["entry_id"].rsplit("-", 1)[0] for i in page["items"]]
        cursor = page["next_cursor"]
    assert seen == [name.rsplit("-", 1)[0] for name in ALL]
    for kind in ("staff", "system", "customer"):
        assert desk.admin.get(f"/v1/audit?actor_kind={kind}&staff_id=2").status_code == 200
