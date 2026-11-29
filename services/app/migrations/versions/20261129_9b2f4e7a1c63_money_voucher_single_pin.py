"""money: vouchers whose PIN is typed alone (ADR 0015)

Revision ID: 9b2f4e7a1c63
Revises: 5d8a2c6e9f31
Create Date: 2026-11-29 20:00:00+00:00

Decided by the project lead on 2026-11-29: a customer recharges by texting the PIN alone, as with
other Nigerian networks, instead of a 20 digit card number and a 14 digit PIN. Cards printed from
RatelDesk from now on carry a 16 digit PIN and `voucher.pin_lookup` (an HMAC of the PIN under
VOUCHER_PIN_KEY, unique) to find them by. Failures with a PIN alone count per phone number, in
`voucher_pin_attempt`. Older cards are untouched and still redeemed with their card number.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() refuses while any card has a lookup value (it could no longer be redeemed).
Lock those cards' batches and delete their lookup values first, or restore from the backup.
"""

from alembic import op
import sqlalchemy as sa

revision = "9b2f4e7a1c63"
down_revision = "5d8a2c6e9f31"
branch_labels = None
depends_on = None

BIGINT_PK = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade() -> None:
    op.add_column("voucher", sa.Column("pin_lookup", sa.String(length=64), nullable=True))
    op.create_unique_constraint(op.f("uq_voucher_pin_lookup"), "voucher", ["pin_lookup"])
    op.create_table(
        "voucher_pin_attempt",
        sa.Column("attempt_id", BIGINT_PK, autoincrement=True, nullable=False),
        sa.Column("msisdn", sa.String(length=15), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "length(msisdn) BETWEEN 10 AND 15", name=op.f("ck_voucher_pin_attempt_msisdn_length")
        ),
        sa.PrimaryKeyConstraint("attempt_id", name=op.f("pk_voucher_pin_attempt")),
    )
    op.create_index(
        "ix_voucher_pin_attempt_msisdn_attempted_at",
        "voucher_pin_attempt",
        ["msisdn", "attempted_at"],
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM voucher WHERE pin_lookup IS NOT NULL)")
    ).scalar():
        raise RuntimeError(
            "refusing: cards printed with a PIN typed alone exist and could no longer be redeemed"
        )
    op.drop_index("ix_voucher_pin_attempt_msisdn_attempted_at", table_name="voucher_pin_attempt")
    op.drop_table("voucher_pin_attempt")
    op.drop_constraint(op.f("uq_voucher_pin_lookup"), "voucher", type_="unique")
    op.drop_column("voucher", "pin_lookup")
