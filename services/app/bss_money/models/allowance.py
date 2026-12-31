"""Data allowances: how much data a line may still use, from which plan or bundle, until when.

Structure only here. The rating job (M-17) deducts from buckets soonest-expiry-first.

`line_id` is a foreign key to `line` (RESTRICT). `source_id` stays a plain integer: it names a plan
or a bundle depending on `source_kind`, which one foreign key cannot say.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.bss_money.models.ledger import BIGINT_PK
from app.db import Base, TimestampMixin


class AllowanceBucket(Base, TimestampMixin):
    """Data a line may still use, from one plan or bundle, until it expires."""

    __tablename__ = "allowance_bucket"
    __table_args__ = (
        CheckConstraint("source_kind IN ('plan', 'bundle')", name="source_kind_valid"),
        CheckConstraint("data_bytes_total >= 0", name="total_not_negative"),
        CheckConstraint("data_bytes_used >= 0", name="used_not_negative"),
        CheckConstraint("data_bytes_used <= data_bytes_total", name="used_within_total"),
        CheckConstraint("valid_to > valid_from", name="valid_to_after_valid_from"),
        # The rating job takes the bucket that expires soonest.
        Index("ix_allowance_bucket_line_id_valid_to", "line_id", "valid_to"),
    )

    bucket_id: Mapped[int] = mapped_column(BIGINT_PK, primary_key=True, autoincrement=True)
    line_id: Mapped[int] = mapped_column(Integer, ForeignKey("line.line_id", ondelete="RESTRICT"))
    source_kind: Mapped[str] = mapped_column(String(10))
    source_id: Mapped[int] = mapped_column(Integer)
    data_bytes_total: Mapped[int] = mapped_column(BigInteger)
    data_bytes_used: Mapped[int] = mapped_column(BigInteger, server_default="0")
    valid_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    valid_to: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AllowanceReceipt(Base):
    """One posted purchase or welcome grant, with the offer name at issue time."""

    __tablename__ = "allowance_receipt"
    entry_id: Mapped[int] = mapped_column(
        ForeignKey("ledger_entry.entry_id", ondelete="RESTRICT"),
        primary_key=True,
        autoincrement=False,
    )
    bucket_id: Mapped[int] = mapped_column(
        ForeignKey("allowance_bucket.bucket_id", ondelete="RESTRICT"), unique=True
    )
    offer_name: Mapped[str] = mapped_column(String(80))


class ComplimentaryGrant(Base):
    """One non-monetary receipt. The bucket owns the line, bundle, volume and times."""

    __tablename__ = "complimentary_grant"

    request_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    bucket_id: Mapped[int] = mapped_column(
        ForeignKey("allowance_bucket.bucket_id", ondelete="RESTRICT"), unique=True
    )
    staff_id: Mapped[int] = mapped_column(ForeignKey("staff_user.staff_id", ondelete="RESTRICT"))
    offer_name: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(String(32))
