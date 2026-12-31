"""SQLAlchemy models for RatelBSS: lines.

Five tables for the sell-to-activate flow, plus one audit table.
No ki or opc anywhere: those live only in RatelLink.
No money yet: billing is a later issue.

Primary keys use Integer, not BigInteger, because SQLite only auto-generates
row ids for `INTEGER PRIMARY KEY`; BigInteger primary keys would require the
application to supply the id. PostgreSQL treats Integer primary keys as SERIAL,
which is what we want for a surrogate key.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, TimestampMixin


class Customer(Base, TimestampMixin):
    __tablename__ = "customer"

    customer_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20))
    # Required: matches the Customer schema in contracts/openapi.yaml.
    email: Mapped[str] = mapped_column(String(120))
    # TODO(PRD, decision 3): allowed id_type values. Demo value: NIN.
    id_type: Mapped[str] = mapped_column(String(20))
    id_number: Mapped[str] = mapped_column(String(20))  # NIN
    # TODO(PRD, decision 3): address format. Demo value: free text.
    address: Mapped[str] = mapped_column(String(500))
    # For the NIN check (matched on name and date of birth, 2026-12-14). Personal data.
    date_of_birth: Mapped[date | None] = mapped_column(Date, nullable=True)
    # For the NCC monthly KYC report (2026-12-14): typed at registration, BIA does not return them.
    state_of_origin: Mapped[str | None] = mapped_column(String(60), nullable=True)
    lga: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # pending | verified | rejected
    kyc_status: Mapped[str] = mapped_column(String(20))
    blocked: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)

    lines: Mapped[list[Line]] = relationship(back_populates="customer")


class Sim(Base, TimestampMixin):
    __tablename__ = "sim"

    iccid: Mapped[str] = mapped_column(String(20), primary_key=True)
    imsi: Mapped[str] = mapped_column(String(15), unique=True)
    batch: Mapped[str] = mapped_column(String(40))
    # in_stock | in_use | retired
    state: Mapped[str] = mapped_column(String(20))


class Number(Base, TimestampMixin):
    __tablename__ = "number"

    msisdn: Mapped[str] = mapped_column(String(15), primary_key=True)
    # available | in_use | quarantined
    state: Mapped[str] = mapped_column(String(20))


class Plan(Base, TimestampMixin):
    __tablename__ = "plan"
    __table_args__ = (
        CheckConstraint("price_kobo >= 0", name="ck_plan_price_kobo_non_negative"),
        CheckConstraint("validity_days > 0", name="ck_plan_validity_days_positive"),
        CheckConstraint("data_bytes >= 0", name="ck_plan_data_bytes_non_negative"),
        CheckConstraint(
            "(on_exhaustion = 'slow' AND slow_ul_mbps IS NOT NULL AND slow_dl_mbps IS NOT NULL) "
            "OR (on_exhaustion <> 'slow' AND slow_ul_mbps IS NULL AND slow_dl_mbps IS NULL)",
            name="ck_plan_slow_speeds_present_only_for_slow",
        ),
    )

    plan_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    price_kobo: Mapped[int] = mapped_column(BigInteger)
    validity_days: Mapped[int] = mapped_column(Integer)
    data_bytes: Mapped[int] = mapped_column(BigInteger)
    speed_ul_mbps: Mapped[float] = mapped_column()
    speed_dl_mbps: Mapped[float] = mapped_column()
    # Present iff on_exhaustion = 'slow' (ck_plan_slow_speeds_present_only_for_slow).
    slow_ul_mbps: Mapped[float | None] = mapped_column(nullable=True)
    slow_dl_mbps: Mapped[float | None] = mapped_column(nullable=True)
    # TODO(PRD): how `channels` is represented (a list, a separate table, or
    # a comma-separated string). String for now, matching bundle.channels.
    channels: Mapped[str] = mapped_column(String(40))
    on_exhaustion: Mapped[str] = mapped_column(String(10))
    state: Mapped[str] = mapped_column(String(20))


class Line(Base, TimestampMixin):
    __tablename__ = "line"
    __table_args__ = (
        Index("ix_line_msisdn", "msisdn"),
        Index("ix_line_iccid", "iccid"),
        Index("ix_line_imsi", "imsi"),
    )

    line_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.customer_id", ondelete="RESTRICT")
    )
    iccid: Mapped[str] = mapped_column(ForeignKey("sim.iccid", ondelete="RESTRICT"))
    imsi: Mapped[str] = mapped_column(String(15))
    msisdn: Mapped[str] = mapped_column(ForeignKey("number.msisdn", ondelete="RESTRICT"))
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.plan_id", ondelete="RESTRICT"))
    # NULL means one-time. Consent never carries over to a different plan or price.
    renewal_price_kobo: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    renewal_version: Mapped[int] = mapped_column(Integer, server_default="0", default=0)
    # a LineState value from domain.py
    state: Mapped[str] = mapped_column(String(30))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    state_before_suspension: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # A desk phone with WiFi (ADR 0019): RatelLink gives it an attach-only session first, so its
    # router can open the data session. Set at sale, switchable later. Not for handsets.
    router_device: Mapped[bool] = mapped_column(Boolean, server_default="false", default=False)

    customer: Mapped[Customer] = relationship(back_populates="lines")
    plan: Mapped[Plan] = relationship()
    welcome: Mapped[WelcomeWindow | None] = relationship()


class InterconnectAccess(Base):
    """Per-line voice entitlement. NULL line_id is reserved for imported, network-only SIMs."""

    __tablename__ = "interconnect_access"
    msisdn: Mapped[str] = mapped_column(String(15), primary_key=True)
    line_id: Mapped[int | None] = mapped_column(ForeignKey("line.line_id"), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)


class WelcomeWindow(Base):
    """One entitlement per line. No expiring allowance exists until a confirmed attach."""

    __tablename__ = "welcome_window"
    __table_args__ = (
        CheckConstraint("data_bytes > 0 AND validity_days > 0", name="positive_welcome"),
        CheckConstraint("started_at IS NULL OR started_at >= armed_at", name="ordered_welcome"),
    )
    line_id: Mapped[int] = mapped_column(ForeignKey("line.line_id"), primary_key=True)
    plan_id: Mapped[int] = mapped_column(ForeignKey("plan.plan_id"), nullable=False)
    offer_name: Mapped[str] = mapped_column(String(80))
    data_bytes: Mapped[int] = mapped_column(BigInteger)
    validity_days: Mapped[int] = mapped_column(Integer)
    # NULL for a data-only replacement. Never create another airtime entry on attach.
    entry_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)
    paid_before_attach: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    armed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    bucket_id: Mapped[int | None] = mapped_column(BigInteger, unique=True)

    @property
    def pending(self) -> int:
        return self.data_bytes if self.started_at is None else 0


class LineAudit(Base, TimestampMixin):
    """Every state change goes here: who did it, why, from and to."""

    __tablename__ = "line_audit"
    __table_args__ = (Index("ix_line_audit_created_at", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    line_id: Mapped[int] = mapped_column(ForeignKey("line.line_id", ondelete="RESTRICT"))
    from_state: Mapped[str] = mapped_column(String(30))
    to_state: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(200))


class CustomerSms(Base, TimestampMixin):
    """An SMS to a customer, sent from 555 by the voice VM (docs/customer-sms.md).

    Written in the same transaction as what it reports (an activation, a charged call), so it can
    never fail that and is never lost. `dedupe_key` makes each one happen once: `welcome:<line>`,
    `call:<call record>`. The text is final when queued: a call summary carries the balance then.
    """

    __tablename__ = "customer_sms"

    sms_id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    line_id: Mapped[int] = mapped_column(
        ForeignKey("line.line_id", ondelete="RESTRICT"), index=True
    )
    kind: Mapped[str] = mapped_column(String(16))
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True)
    text: Mapped[str] = mapped_column(String(160))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CustomerNimcRecord(Base, TimestampMixin):
    """NIMC's record for a customer, from BIA, kept for the NCC monthly KYC report (2026-12-14).

    Written only when the NIN check matched this customer on name and date of birth; a later match
    replaces it. Personal data: never logged, never in fixtures, never sent to RatelLink.
    """

    __tablename__ = "customer_nimc_record"

    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.customer_id", ondelete="RESTRICT"), primary_key=True
    )
    first_name: Mapped[str] = mapped_column(String(120))
    middle_name: Mapped[str] = mapped_column(String(120))
    last_name: Mapped[str] = mapped_column(String(120))
    date_of_birth: Mapped[date] = mapped_column(Date)
    gender: Mapped[str] = mapped_column(String(20))
    phone: Mapped[str] = mapped_column(String(20))
    address: Mapped[str] = mapped_column(String(500))
    photo: Mapped[str] = mapped_column(Text)  # base64, as BIA sent it; empty when none
    source: Mapped[str] = mapped_column(String(20))  # bia
    matched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CustomerAudit(Base, TimestampMixin):
    """Every change to who a customer is on record as: registered, verified, rejected.

    Who did it and why. Appended to, never edited. `reason` is free text typed by staff, so it is
    personal data: it is never logged.
    """

    __tablename__ = "customer_audit"
    __table_args__ = (
        Index("ix_customer_audit_customer_id", "customer_id"),
        Index("ix_customer_audit_created_at", "created_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    customer_id: Mapped[int] = mapped_column(
        ForeignKey("customer.customer_id", ondelete="RESTRICT")
    )
    # registered | kyc_verified | kyc_rejected | nin_checked
    action: Mapped[str] = mapped_column(String(30))
    actor: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(String(200))


class Bundle(Base, TimestampMixin):
    __tablename__ = "bundle"
    __table_args__ = (
        CheckConstraint("price_kobo >= 0", name="ck_bundle_price_kobo_non_negative"),
        CheckConstraint("validity_days > 0", name="ck_bundle_validity_days_positive"),
        CheckConstraint("data_bytes >= 0", name="ck_bundle_data_bytes_non_negative"),
        CheckConstraint("state IN ('on_sale', 'retired')", name="ck_bundle_state_valid"),
    )

    bundle_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(80))
    price_kobo: Mapped[int] = mapped_column(BigInteger)
    validity_days: Mapped[int] = mapped_column(Integer)
    data_bytes: Mapped[int] = mapped_column(BigInteger)
    channels: Mapped[str] = mapped_column(String(40))
    # on_sale | retired. A retired bundle is never listed or sold; bought ones stand.
    state: Mapped[str] = mapped_column(String(20), server_default="on_sale")
