"""Keep voice prices as append-only revisions. Existing settings remain the baseline."""

import sqlalchemy as sa
from alembic import op

revision = "c6a034fc5e28"
down_revision = "bf8274c5a19d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "voice_tariff_event",
        sa.Column("revision", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("action", sa.String(10), nullable=False),
        sa.Column("onnet", sa.BigInteger(), nullable=False),
        sa.Column("offnet", sa.BigInteger(), nullable=False),
        sa.Column("effective_at", sa.BigInteger(), nullable=True),
        sa.Column("approval_ref", sa.String(120), nullable=True),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("recorded_at", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("onnet > 0 AND offnet > 0", name="positive_rates"),
        sa.CheckConstraint(
            "(action = 'approve' AND effective_at IS NOT NULL AND approval_ref IS NOT NULL) OR "
            "(action IN ('draft','withdraw') AND effective_at IS NULL AND approval_ref IS NULL)",
            name="valid_action",
        ),
    )
    op.create_index("ix_voice_tariff_event_effective_at", "voice_tariff_event", ["effective_at"])
    op.add_column("call_reservation", sa.Column("on_net", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("call_reservation", "on_net")
    op.drop_table("voice_tariff_event")
