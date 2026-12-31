"""Bind LTE prepaid orders to their product and reject duplicate OPay captures."""

import sqlalchemy as sa
from alembic import op

revision = "9d822fc5ae71"
down_revision = "41a76d8f315e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("payment", sa.Column("lte_order", sa.JSON(), nullable=True))
    op.create_index(
        "uq_opay_txn",
        "payment",
        ["provider", "provider_txn_id"],
        unique=True,
        postgresql_where=sa.text("provider in ('opay', 'opay_test') AND status='succeeded'"),
    )


def downgrade() -> None:
    op.drop_index("uq_opay_txn", table_name="payment")
    op.drop_column("payment", "lte_order")
