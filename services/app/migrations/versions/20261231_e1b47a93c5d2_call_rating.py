"""money: what each call costs at the tariff of its start

Revision ID: e1b47a93c5d2
Revises: 5d20c7e9ab14
Create Date: 2026-12-31 14:00:00+00:00

Adds `call_rating`: one row per call record, written once by the call job, with the answered
seconds, the rate and the cost under the voice tariff in force when the call started, or the first
ever approved for a call made before it (ADR 0023).
It takes no money; `call_charge` stays the record of money taken. One new, empty table: nothing
existing is locked or changed. The job fills it for the calls already stored, 500 a minute.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops the table. Nothing else is lost: the calls stay, and the job rates
them again once the table is back (at the tariff of each call's start, so the figures return).
"""

import sqlalchemy as sa
from alembic import op

revision = "e1b47a93c5d2"
down_revision = "5d20c7e9ab14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "call_rating",
        sa.Column(
            "call_record_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            autoincrement=False,
            nullable=False,
        ),
        sa.Column("seconds", sa.Integer(), nullable=False),
        sa.Column("rate_kobo_per_min", sa.BigInteger(), nullable=False),
        sa.Column("rated_kobo", sa.BigInteger(), nullable=False),
        sa.Column("tariff_revision", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("seconds >= 0", name=op.f("ck_call_rating_seconds_not_negative")),
        sa.CheckConstraint(
            "rate_kobo_per_min >= 0", name=op.f("ck_call_rating_rate_not_negative")
        ),
        sa.CheckConstraint("rated_kobo >= 0", name=op.f("ck_call_rating_rated_not_negative")),
        sa.ForeignKeyConstraint(
            ["call_record_id"],
            ["call_record.id"],
            name=op.f("fk_call_rating_call_record_id_call_record"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("call_record_id", name=op.f("pk_call_rating")),
    )


def downgrade() -> None:
    op.drop_table("call_rating")
