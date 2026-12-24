"""Staff setup codes, the last sign-in, and the history of accounts, imports and reports (ADR 0020).

Additive only: existing accounts, passwords and sessions are untouched. The database itself refuses
to change or remove a row of desk_audit, as it does for the ledger (ADR 0009). The three new indexes
let the audit log read each older history by time.
"""

import sqlalchemy as sa
from alembic import op

revision = "e4b7c2d95a10"
down_revision = "78b1a05d3f26"
branch_labels = None
depends_on = None

_READ_BY_TIME = ("line_audit", "customer_audit", "voucher_event")


def upgrade() -> None:
    op.add_column("staff_user", sa.Column("setup_code_hash", sa.String(64), nullable=True))
    op.add_column(
        "staff_user",
        sa.Column("setup_code_expires_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "staff_user", sa.Column("last_sign_in_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_unique_constraint("uq_staff_user_setup_code_hash", "staff_user", ["setup_code_hash"])
    op.create_table(
        "desk_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("area", sa.String(10), nullable=False),
        sa.Column("action", sa.String(30), nullable=False),
        sa.Column("actor", sa.String(120), nullable=False),
        sa.Column(
            "staff_id",
            sa.Integer(),
            sa.ForeignKey("staff_user.staff_id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("reason", sa.String(200), nullable=False),
        sa.Column("detail", sa.String(500), nullable=False),
        sa.Column("request_key", sa.String(100), nullable=True, unique=True),
        sa.Column("request_hash", sa.String(64), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "area IN ('staff', 'stock', 'report')", name=op.f("ck_desk_audit_area_valid")
        ),
        sa.CheckConstraint(
            "(area = 'staff') = (staff_id IS NOT NULL)",
            name=op.f("ck_desk_audit_staff_area_names_staff"),
        ),
    )
    op.create_index("ix_desk_audit_created_at", "desk_audit", ["created_at"])
    for table in _READ_BY_TIME:
        op.create_index(f"ix_{table}_created_at", table, ["created_at"])
    op.execute("""
        CREATE FUNCTION desk_audit_refuse_change() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'desk_audit is append-only: % is refused', TG_OP
                USING ERRCODE = 'integrity_constraint_violation';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER desk_audit_immutable
        BEFORE UPDATE OR DELETE OR TRUNCATE ON desk_audit
        FOR EACH STATEMENT EXECUTE FUNCTION desk_audit_refuse_change()
    """)


def downgrade() -> None:
    if op.get_bind().scalar(sa.text("SELECT EXISTS (SELECT 1 FROM desk_audit)")):
        raise RuntimeError("refusing to drop the history of staff accounts, imports and reports")
    for table in _READ_BY_TIME:
        op.drop_index(f"ix_{table}_created_at", table_name=table)
    op.drop_table("desk_audit")
    op.execute("DROP FUNCTION desk_audit_refuse_change()")
    op.drop_constraint("uq_staff_user_setup_code_hash", "staff_user", type_="unique")
    op.drop_column("staff_user", "last_sign_in_at")
    op.drop_column("staff_user", "setup_code_expires_at")
    op.drop_column("staff_user", "setup_code_hash")
