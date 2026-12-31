"""The live calls migration builds exactly the models' tables, and goes away cleanly."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError

from app.db import Base
from app.models import LiveCallModel, LiveCallReportModel

VERSIONS = Path(__file__).resolve().parents[3] / "services/app/migrations/versions"
FILE = next(VERSIONS.glob("*_5d20c7e9ab14_live_calls.py"))
TABLES = (LiveCallModel.__tablename__, LiveCallReportModel.__tablename__)


def test_it_builds_the_models_tables_and_takes_them_away() -> None:
    spec = importlib.util.spec_from_file_location("live_calls_migration", FILE)
    assert spec is not None and spec.loader is not None
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite://")
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.upgrade()
    found = inspect(engine)
    for name in TABLES:
        table = Base.metadata.tables[name]
        assert {c["name"] for c in found.get_columns(name)} == {c.name for c in table.columns}
        checks = {c.name for c in table.constraints if str(c.name).startswith("ck_")}
        assert {c["name"] for c in found.get_check_constraints(name)} == checks
    insert = text("INSERT INTO live_call_report VALUES (:id, '2026-12-31', '2026-12-31')")
    with engine.begin() as conn:
        conn.execute(insert, {"id": 1})
    with pytest.raises(IntegrityError), engine.begin() as conn:
        conn.execute(insert, {"id": 2})  # one row only
    with engine.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        migration.downgrade()
    assert not set(TABLES) & set(inspect(engine).get_table_names())
