"""meter: which carrier a call went through

Revision ID: 7a4d1f0c96be
Revises: c3f81a6be042
Create Date: 2026-12-31 10:00:00+00:00

Adds two nullable columns to `call_record`:

- `route_attempts`: the carriers the call was offered to, as the trunk gateway wrote it, in order,
  each with the carrier's own final code once it gave one ("ICN=503,MKEL=200").
- `route`: the carrier that carried or ended the call, the last of them. Kept apart, and indexed,
  so RatelDesk's Call records page can filter and total by carrier.

Both stay null on an on-net call and on every call already stored: the route was not recorded
before 2026-12-31. Filling in old outgoing calls is a separate, deliberate step, not this migration.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops both columns and the routes with them. The calls stay, and the voice
VM's own tables still hold the routes for as long as it keeps its rows.
"""

import sqlalchemy as sa
from alembic import op

revision = "7a4d1f0c96be"
down_revision = "c3f81a6be042"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("call_record") as table:
        table.add_column(sa.Column("route_attempts", sa.String(length=96), nullable=True))
        table.add_column(sa.Column("route", sa.String(length=12), nullable=True))
        table.create_index(op.f("ix_call_record_route"), ["route"], unique=False)
        table.create_check_constraint(
            op.f("ck_call_record_route_with_attempts"),
            "(route IS NULL) = (route_attempts IS NULL)",
        )


def downgrade() -> None:
    with op.batch_alter_table("call_record") as table:
        table.drop_constraint(op.f("ck_call_record_route_with_attempts"), type_="check")
        table.drop_index(op.f("ix_call_record_route"))
        table.drop_column("route")
        table.drop_column("route_attempts")
