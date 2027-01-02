"""SQLAlchemy models for the meter API in PostgreSQL.

Table usage_record: primary key id; natural unique constraint (imsi, period_start).
Table call_record: primary key id; natural unique constraint call_id (the SIP Call-ID).

Tables live_call and live_call_report: the calls going on now, replaced as a whole at every report
from the voice VM (ADR 0022). They hold no history.

Call records are personal data (who called whom, and when): never logged, never in fixtures.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ColumnElement,
    DateTime,
    Integer,
    SmallInteger,
    String,
    UniqueConstraint,
    case,
)
from sqlalchemy.orm import Mapped, column_property, mapped_column

from app.db import Base, TimestampMixin


def _full_caller(number: Mapped[str]) -> ColumnElement[str]:
    """The caller as 234 and ten digits. One carrier sends a Nigerian caller as ten digits alone,
    and until 2027-01-02 the agent kept that; the trunk gateway reads it the same way. Only a
    caller: a called number is kept as dialled, and ten digits is a misdialled one that never left
    our network."""
    return case((number.regexp_match("^[789][0-9]{9}$"), "234" + number), else_=number)


class UsageRecordModel(Base, TimestampMixin):
    __tablename__ = "usage_record"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    imsi: Mapped[str] = mapped_column(String(15), nullable=False, index=True)
    period_start: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    bytes_up: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bytes_down: Mapped[int] = mapped_column(BigInteger, nullable=False)

    __table_args__ = (
        UniqueConstraint("imsi", "period_start", name="uq_usage_record_imsi_period_start"),
        CheckConstraint("bytes_up >= 0", name="ck_usage_record_bytes_up_non_negative"),
        CheckConstraint("bytes_down >= 0", name="ck_usage_record_bytes_down_non_negative"),
        CheckConstraint("period_end >= period_start", name="ck_usage_record_period_valid"),
    )


# Constraint names are short: the naming convention in app/db.py adds the `ck_call_record_` prefix.
class CallRecordModel(Base, TimestampMixin):
    __tablename__ = "call_record"

    id: Mapped[int] = mapped_column(
        BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True
    )
    call_id: Mapped[str] = mapped_column(String(128), nullable=False)
    from_msisdn: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    to_msisdn: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    caller: Mapped[str] = column_property(_full_caller(from_msisdn))  # what staff see and search
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ended_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_reason: Mapped[str] = mapped_column(String(20), nullable=False)
    # The network's own code for the outcome. Null on calls from before it was kept (2026-12-30).
    sip_code: Mapped[int | None] = mapped_column(SmallInteger, nullable=True)
    # The carriers the call was offered to, as the trunk gateway wrote it, and the one that carried
    # or ended it (the last of them). Both null on an on-net call and on calls from before the
    # route was kept (2026-12-31). `route` is kept apart so a page can filter and group by it.
    route_attempts: Mapped[str | None] = mapped_column(String(96), nullable=True)
    route: Mapped[str | None] = mapped_column(String(12), nullable=True, index=True)

    __table_args__ = (
        UniqueConstraint("call_id", name="uq_call_record_call_id"),
        CheckConstraint(
            "end_reason IN ('completed', 'cancelled', 'declined', 'not_answered', "
            "'unavailable', 'failed')",
            name="end_reason_valid",
        ),
        CheckConstraint("ended_at >= started_at", name="period_valid"),
        CheckConstraint(
            "answered_at IS NULL OR (answered_at >= started_at AND answered_at <= ended_at)",
            name="answered_within_call",
        ),
        CheckConstraint(
            "(end_reason = 'completed') = (answered_at IS NOT NULL)",
            name="completed_means_answered",
        ),
        CheckConstraint(
            "sip_code IS NULL OR (sip_code >= 100 AND sip_code <= 699)", name="sip_code_valid"
        ),
        CheckConstraint("(route IS NULL) = (route_attempts IS NULL)", name="route_with_attempts"),
    )


class LiveCallModel(Base):
    __tablename__ = "live_call"

    call_id: Mapped[str] = mapped_column(String(128), primary_key=True)
    from_msisdn: Mapped[str] = mapped_column(String(32), nullable=False)
    to_msisdn: Mapped[str] = mapped_column(String(32), nullable=False)
    caller: Mapped[str] = column_property(_full_caller(from_msisdn))  # as on a finished call
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    answered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (CheckConstraint("answered_at >= started_at", name="answered_after_start"),)


class LiveCallReportModel(Base):
    """One row: when the voice VM last said which calls are going on, even when there were none."""

    __tablename__ = "live_call_report"

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True, autoincrement=False)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (CheckConstraint("id = 1", name="single_row"),)
