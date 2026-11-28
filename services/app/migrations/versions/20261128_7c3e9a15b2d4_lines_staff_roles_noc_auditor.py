"""lines: staff roles noc and auditor (ADR 0014)

Revision ID: 7c3e9a15b2d4
Revises: 4e1b8c7d2a90
Create Date: 2026-11-28 17:00:00+00:00

Decided by the project lead on 2026-11-28: RatelDesk is scoped by role. Two roles join `agent` and
`admin`: `noc` (network operations: the Network page and lines, not customers' identities or money)
and `auditor` (reads every record, changes none). Only the check on `staff_user.role` changes; no
row is touched.

Reviewer checklist: see docs/DATABASE_AND_MIGRATIONS.md.

Rollback: downgrade() refuses while an account holds a new role. Give it `agent` or `admin` first
(`staff_cli set-role`), or disable it, then downgrade.
"""

from alembic import op
import sqlalchemy as sa

revision = "7c3e9a15b2d4"
down_revision = "4e1b8c7d2a90"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint(op.f("ck_staff_user_role_valid"), "staff_user", type_="check")
    op.create_check_constraint(
        op.f("ck_staff_user_role_valid"),
        "staff_user",
        "role IN ('agent', 'admin', 'noc', 'auditor')",
    )


def downgrade() -> None:
    bind = op.get_bind()
    if bind.execute(
        sa.text("SELECT EXISTS (SELECT 1 FROM staff_user WHERE role IN ('noc', 'auditor'))")
    ).scalar():
        raise RuntimeError(
            "refusing: an account holds the role noc or auditor; set it to agent or admin first "
            "(staff_cli set-role)"
        )
    op.drop_constraint(op.f("ck_staff_user_role_valid"), "staff_user", type_="check")
    op.create_check_constraint(
        op.f("ck_staff_user_role_valid"), "staff_user", "role IN ('agent', 'admin')"
    )
