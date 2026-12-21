"""Record welcome eligibility separately from timed allowances. No retroactive grants."""

import sqlalchemy as sa
from alembic import op

revision = "d3f269bd47ae"
down_revision = "c6a034fc5e28"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "welcome_window",
        sa.Column(
            "line_id",
            sa.Integer(),
            sa.ForeignKey("line.line_id"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column("plan_id", sa.Integer(), sa.ForeignKey("plan.plan_id"), nullable=False),
        sa.Column("offer_name", sa.String(80), nullable=False),
        sa.Column("data_bytes", sa.BigInteger(), nullable=False),
        sa.Column("validity_days", sa.Integer(), nullable=False),
        sa.Column("entry_id", sa.BigInteger(), unique=True),
        sa.Column("paid_before_attach", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("armed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("bucket_id", sa.BigInteger(), unique=True),
        sa.CheckConstraint("data_bytes > 0 AND validity_days > 0", name="positive_welcome"),
        sa.CheckConstraint("started_at IS NULL OR started_at >= armed_at", name="ordered_welcome"),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM welcome_window")):
        raise RuntimeError("Preserve welcome history before downgrading")
    op.drop_table("welcome_window")
