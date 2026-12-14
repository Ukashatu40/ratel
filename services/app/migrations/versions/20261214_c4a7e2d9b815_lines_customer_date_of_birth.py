"""lines: date of birth, state of origin, LGA and NIMC's matched record (NIN check, NCC KYC)

Revision ID: c4a7e2d9b815
Revises: 9b2f4e7a1c63
Create Date: 2026-12-14 10:30:00+00:00

Decided by the project lead on 2026-12-14: a customer's NIN is checked with BIA, and a match on
name and date of birth verifies them automatically. RatelDesk did not record a date of birth, so
`customer.date_of_birth` is added, nullable: customers registered before have none, and are checked
once it is added.

Also decided that day: NIMC's record is kept for the NCC monthly KYC report, but only when it
matched the customer (a mismatch may be a stranger's record). `customer_nimc_record`, one row per
customer, replaced by a later match. Personal data, like the rest of the customer row.
`customer.state_of_origin` and `customer.lga` are columns of that report that BIA does not return,
so staff type them at registration. Nullable, as for the date of birth.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() drops the table and the column, and every NIMC record and date of birth
recorded since. Take a backup first.
"""

from alembic import op
import sqlalchemy as sa

revision = "c4a7e2d9b815"
down_revision = "9b2f4e7a1c63"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("customer", sa.Column("date_of_birth", sa.Date(), nullable=True))
    op.add_column("customer", sa.Column("state_of_origin", sa.String(length=60), nullable=True))
    op.add_column("customer", sa.Column("lga", sa.String(length=80), nullable=True))
    op.create_table(
        "customer_nimc_record",
        sa.Column("customer_id", sa.Integer(), nullable=False),
        sa.Column("first_name", sa.String(length=120), nullable=False),
        sa.Column("middle_name", sa.String(length=120), nullable=False),
        sa.Column("last_name", sa.String(length=120), nullable=False),
        sa.Column("date_of_birth", sa.Date(), nullable=False),
        sa.Column("gender", sa.String(length=20), nullable=False),
        sa.Column("phone", sa.String(length=20), nullable=False),
        sa.Column("address", sa.String(length=500), nullable=False),
        sa.Column("photo", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("matched_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer.customer_id"],
            name=op.f("fk_customer_nimc_record_customer_id_customer"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("customer_id", name=op.f("pk_customer_nimc_record")),
    )


def downgrade() -> None:
    op.drop_table("customer_nimc_record")
    op.drop_column("customer", "lga")
    op.drop_column("customer", "state_of_origin")
    op.drop_column("customer", "date_of_birth")
