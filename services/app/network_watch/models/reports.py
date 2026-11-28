"""Tables for the network page (ADR 0014): the latest report per VM, and every eNB ever seen.

Only the latest report per VM is kept (one row each, replaced), so this holds no history. The
eNB table holds addresses and times only: never a phone, an IMSI or a person.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, CheckConstraint, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class NetworkReport(Base):
    __tablename__ = "network_report"
    __table_args__ = (
        CheckConstraint("host IN ('core-cp', 'core-up', 'voice')", name="host_valid"),
    )

    host: Mapped[str] = mapped_column(String(20), primary_key=True)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # {"counters": {...}, "services": [{"name": ..., "state": ...}]} as JSON text.
    body: Mapped[str] = mapped_column(Text)


class NetworkEnb(Base):
    __tablename__ = "network_enb"

    address: Mapped[str] = mapped_column(String(45), primary_key=True)
    up: Mapped[bool] = mapped_column(Boolean)
    since: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
