"""network: the latest report of each network VM, and every eNB seen (ADR 0014)

Revision ID: 5d8a2c6e9f31
Revises: 7c3e9a15b2d4
Create Date: 2026-11-28 20:00:00+00:00

Decided by the project lead on 2026-11-28: RatelDesk shows the network read-only. Each network VM
pushes a report every 30 seconds; bss-app keeps the latest one per VM (`network_report`, one row
each, replaced) and every eNB that ever had an S1 connection with whether it is up and since when
(`network_enb`). Neither table holds a phone, an IMSI or a person.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops both tables. Nothing in them is a record anyone needs: the next
reports rebuild them, except when each eNB last changed state.
"""

from alembic import op
import sqlalchemy as sa

revision = "5d8a2c6e9f31"
down_revision = "7c3e9a15b2d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "network_report",
        sa.Column("host", sa.String(length=20), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "host IN ('core-cp', 'core-up', 'voice')", name=op.f("ck_network_report_host_valid")
        ),
        sa.PrimaryKeyConstraint("host", name=op.f("pk_network_report")),
    )
    op.create_table(
        "network_enb",
        sa.Column("address", sa.String(length=45), nullable=False),
        sa.Column("up", sa.Boolean(), nullable=False),
        sa.Column("since", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("address", name=op.f("pk_network_enb")),
    )


def downgrade() -> None:
    op.drop_table("network_enb")
    op.drop_table("network_report")
