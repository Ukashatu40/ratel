"""Staff accounts and their sign-in sessions.

`password_hash` is a salted scrypt hash, never the password. `staff_session.token_hash` is the
SHA-256 of the cookie's value, never the value, so a copy of this table cannot be used to sign in.
`setup_code_hash` is the same for a one-time setup code (ADR 0020).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, TimestampMixin


class StaffUser(Base, TimestampMixin):
    __tablename__ = "staff_user"
    # The roles of domain/staff.py Role (ADR 0014).
    __table_args__ = (
        CheckConstraint("role IN ('agent', 'admin', 'noc', 'auditor')", name="role_valid"),
    )

    staff_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(120), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(200))
    active: Mapped[bool] = mapped_column(Boolean, server_default="true")
    failed_logins: Mapped[int] = mapped_column(Integer, server_default="0")
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set while the person has yet to choose a password with the code; cleared when they do.
    setup_code_hash: Mapped[str | None] = mapped_column(String(64), nullable=True, unique=True)
    setup_code_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_sign_in_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class StaffSession(Base, TimestampMixin):
    __tablename__ = "staff_session"
    __table_args__ = (Index("ix_staff_session_staff_id", "staff_id"),)

    session_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff_user.staff_id", ondelete="CASCADE"))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class DeskAudit(Base, TimestampMixin):
    """What was done to staff accounts, and the stock imports and reports nothing else records.

    Appended to, never edited: a trigger refuses it (ADR 0020). Never a password, a setup code, a
    SIM or phone number, or anything a report holds. `reason` is what staff typed and is never
    logged. `request_key` is the Idempotency-Key of an account change and `request_hash` the hash of
    what it asked for, so a repeat is told apart from a key used twice.
    """

    __tablename__ = "desk_audit"
    __table_args__ = (
        CheckConstraint("area IN ('staff', 'stock', 'report')", name="area_valid"),
        CheckConstraint("(area = 'staff') = (staff_id IS NOT NULL)", name="staff_area_names_staff"),
        Index("ix_desk_audit_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    area: Mapped[str] = mapped_column(String(10))
    action: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(120))
    # The account that was changed, not who changed it.
    staff_id: Mapped[int | None] = mapped_column(
        ForeignKey("staff_user.staff_id", ondelete="RESTRICT"), nullable=True
    )
    reason: Mapped[str] = mapped_column(String(200))
    detail: Mapped[str] = mapped_column(String(500))
    request_key: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    request_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
