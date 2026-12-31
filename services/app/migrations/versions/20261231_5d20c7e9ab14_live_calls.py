"""meter: the calls going on now

Revision ID: 5d20c7e9ab14
Revises: c3f81a6be042
Create Date: 2026-12-31 12:00:00+00:00

Adds `live_call` (one row per answered call that has not ended) and `live_call_report` (one row: when
the voice VM last reported). Both are replaced at every report, so they hold no history (ADR 0022).
Two new, empty tables: nothing existing is locked or changed.

Personal data: `live_call` holds both phone numbers while a call lasts.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops both tables. Nothing is lost: finished calls are in `call_record`, and the
voice VM reports the calls going on again a minute after the tables are back.
"""

import sqlalchemy as sa
from alembic import op

revision = "5d20c7e9ab14"
down_revision = "c3f81a6be042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_call",
        sa.Column("call_id", sa.String(length=128), nullable=False),
        sa.Column("from_msisdn", sa.String(length=32), nullable=False),
        sa.Column("to_msisdn", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "answered_at >= started_at", name=op.f("ck_live_call_answered_after_start")
        ),
        sa.PrimaryKeyConstraint("call_id", name=op.f("pk_live_call")),
    )
    op.create_table(
        "live_call_report",
        sa.Column("id", sa.SmallInteger(), autoincrement=False, nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("id = 1", name=op.f("ck_live_call_report_single_row")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_live_call_report")),
    )


def downgrade() -> None:
    op.drop_table("live_call_report")
    op.drop_table("live_call")
