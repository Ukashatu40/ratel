"""Outgoing interconnect permission. Import existing callers separately, never from Git."""

import sqlalchemy as sa
from alembic import op

revision = "78b1a05d3f26"
down_revision = "d3f269bd47ae"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "interconnect_access",
        sa.Column("msisdn", sa.String(15), primary_key=True),
        sa.Column("line_id", sa.Integer(), sa.ForeignKey("line.line_id"), unique=True),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM interconnect_access")):
        raise RuntimeError("Preserve interconnect permissions before downgrading")
    op.drop_table("interconnect_access")
