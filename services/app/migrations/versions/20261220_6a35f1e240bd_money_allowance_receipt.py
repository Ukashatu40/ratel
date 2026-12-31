"""Link each new allowance to its exact charge or welcome credit.

Additive only. Existing allowances cannot safely be matched by time or price.
Rollback application code with this migration retained once any receipts exist.
"""

import sqlalchemy as sa
from alembic import op

revision = "6a35f1e240bd"
down_revision = "d81f3a6c2b47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "allowance_receipt",
        sa.Column(
            "entry_id",
            sa.BigInteger(),
            sa.ForeignKey("ledger_entry.entry_id", ondelete="RESTRICT"),
            primary_key=True,
            autoincrement=False,
        ),
        sa.Column(
            "bucket_id",
            sa.BigInteger(),
            sa.ForeignKey("allowance_bucket.bucket_id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("offer_name", sa.String(80), nullable=False),
    )
    op.execute("""
        CREATE FUNCTION allowance_receipt_refuse_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'allowance_receipt is append-only: % is refused', TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER allowance_receipt_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON allowance_receipt
        FOR EACH STATEMENT EXECUTE FUNCTION allowance_receipt_refuse_change()
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM allowance_receipt)")):
        raise RuntimeError("refusing to drop posted allowance receipts")
    op.drop_table("allowance_receipt")
    op.execute("DROP FUNCTION allowance_receipt_refuse_change()")
