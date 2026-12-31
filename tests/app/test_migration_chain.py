"""The migrations are one line. Two branches that each add one after the same parent both merge
cleanly, and then `alembic upgrade head` refuses to run at all, on the server too."""

from __future__ import annotations

from pathlib import Path

from alembic.script import ScriptDirectory

MIGRATIONS = Path(__file__).resolve().parents[2] / "services/app/migrations"


def test_there_is_one_latest_migration() -> None:
    heads = ScriptDirectory(str(MIGRATIONS)).get_heads()
    assert len(heads) == 1, f"put one of {sorted(heads)} after the other (its down_revision)"
