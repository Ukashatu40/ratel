"""The call rating migration builds exactly the model's table, and goes away cleanly."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.bss_money.models.catalogue import CallRating
from app.db import Base

VERSIONS = Path(__file__).resolve().parents[4] / "services/app/migrations/versions"
FILE = next(VERSIONS.glob("*_e1b47a93c5d2_call_rating.py"))
TABLE = CallRating.__tablename__


def test_it_builds_the_models_table_and_takes_it_away() -> None:
    spec = importlib.util.spec_from_file_location("call_rating_migration", FILE)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.down_revision == "5d20c7e9ab14"
    engine = create_engine("sqlite://")
    with engine.begin() as conn:  # the table it points at
        conn.execute(text("CREATE TABLE call_record (id INTEGER PRIMARY KEY)"))
        conn.execute(text("INSERT INTO call_record VALUES (1)"))
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
    found = inspect(engine)
    table = Base.metadata.tables[TABLE]
    assert {c["name"] for c in found.get_columns(TABLE)} == {c.name for c in table.columns}
    checks = {c.name for c in table.constraints if str(c.name).startswith("ck_")}
    assert {c["name"] for c in found.get_check_constraints(TABLE)} == checks
    assert found.get_pk_constraint(TABLE)["constrained_columns"] == ["call_record_id"]
    (key,) = found.get_foreign_keys(TABLE)
    assert (key["referred_table"], key["name"]) == (
        "call_record",
        "fk_call_rating_call_record_id_call_record",
    )
    insert = text(
        "INSERT INTO call_rating (call_record_id, seconds, rate_kobo_per_min, rated_kobo) "
        "VALUES (1, :seconds, 800, :cost)"
    )
    with engine.begin() as conn:
        conn.execute(insert, {"seconds": 61, "cost": 814})
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert, {"seconds": 61, "cost": 814})  # a call is rated once
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(text("DELETE FROM call_rating"))
        conn.execute(insert, {"seconds": 61, "cost": -1})
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
    assert TABLE not in inspect(engine).get_table_names()
