"""Keep a durable receipt for complimentary data independent of the financial ledger."""

import sqlalchemy as sa
from alembic import op

revision = "41a76d8f315e"
down_revision = "e4b7c2d95a10"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "complimentary_grant",
        sa.Column("request_key", sa.String(100), primary_key=True),
        sa.Column(
            "bucket_id",
            sa.BigInteger(),
            sa.ForeignKey("allowance_bucket.bucket_id", ondelete="RESTRICT"),
            unique=True,
            nullable=False,
        ),
        sa.Column(
            "staff_id",
            sa.Integer(),
            sa.ForeignKey("staff_user.staff_id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("offer_name", sa.String(80), nullable=False),
        sa.Column("reason", sa.String(32), nullable=False),
    )


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT count(*) FROM complimentary_grant")):
        raise RuntimeError("Preserve the complimentary grant audit and retry keys")
    op.drop_table("complimentary_grant")
