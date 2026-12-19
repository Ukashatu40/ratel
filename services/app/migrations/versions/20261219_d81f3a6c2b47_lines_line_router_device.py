"""lines: a line can be a desk phone with WiFi (router mode, ADR 0019)

Revision ID: d81f3a6c2b47
Revises: c4a7e2d9b815
Create Date: 2026-12-19 02:00:00+00:00

Decided by the project lead on 2026-12-19: Ratelplus sells fixed wireless desk phones. Their WiFi
needs RatelLink's router mode (an attach-only session first, ADR 0019). Staff choose it at sale and
can switch it later. `line.router_device`, false for every existing line (handsets).

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops the column. RatelLink keeps its own setting per line: switch router
mode off there for any desk phone first, or it stays on.
"""

from alembic import op
import sqlalchemy as sa

revision = "d81f3a6c2b47"
down_revision = "c4a7e2d9b815"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "line",
        sa.Column("router_device", sa.Boolean(), server_default="false", nullable=False),
    )


def downgrade() -> None:
    op.drop_column("line", "router_device")
