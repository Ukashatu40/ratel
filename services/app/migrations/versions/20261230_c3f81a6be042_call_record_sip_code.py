"""meter: the network's own code on a call record

Revision ID: c3f81a6be042
Revises: 9d822fc5ae71
Create Date: 2026-12-30 12:00:00+00:00

Adds `call_record.sip_code`, nullable: 200 for an answered call, else the SIP code that decided
`end_reason`. RatelDesk's Calls page shows it so the NOC can tell a phone that was off from a fault
(ADR 0021). Calls already stored keep null: their codes were never sent.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops the column and the codes with it. The calls stay, and the voice VM's own
tables still hold the codes.
"""

import sqlalchemy as sa
from alembic import op

revision = "c3f81a6be042"
down_revision = "9d822fc5ae71"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("call_record") as table:
        table.add_column(sa.Column("sip_code", sa.SmallInteger(), nullable=True))
        table.create_check_constraint(
            op.f("ck_call_record_sip_code_valid"),
            "sip_code IS NULL OR (sip_code >= 100 AND sip_code <= 699)",
        )


def downgrade() -> None:
    with op.batch_alter_table("call_record") as table:
        table.drop_constraint(op.f("ck_call_record_sip_code_valid"), type_="check")
        table.drop_column("sip_code")
