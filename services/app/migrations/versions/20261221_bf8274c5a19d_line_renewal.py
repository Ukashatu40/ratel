"""Require explicit consent before spending airtime on another plan period."""

import sqlalchemy as sa
from alembic import op

revision = "bf8274c5a19d"
down_revision = "6a35f1e240bd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # No price agreed on any existing line. Do not infer consent from the global switch.
    op.add_column("line", sa.Column("renewal_price_kobo", sa.BigInteger(), nullable=True))
    op.add_column(
        "line", sa.Column("renewal_version", sa.Integer(), nullable=False, server_default="0")
    )


def downgrade() -> None:
    op.drop_column("line", "renewal_version")
    op.drop_column("line", "renewal_price_kobo")
