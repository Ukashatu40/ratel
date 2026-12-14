"""Reads for the NCC monthly KYC report (domain/ncc_kyc.py). Read-only."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.bss_lines.domain.ncc_kyc import KycSubject
from app.bss_lines.domain.state_machine import LineState
from app.bss_lines.models.lines import Customer, CustomerNimcRecord, Line, LineAudit


def _utc(at: datetime | None) -> datetime | None:
    if at is None:
        return None
    return at if at.tzinfo is not None else at.replace(tzinfo=UTC)


class SqlNccReportRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def kyc_subjects(self, start: datetime, end: datetime) -> list[KycSubject]:
        """Verified customers whose NIN matched in [start, end) and who hold a number."""
        found = self._session.execute(
            select(Customer, CustomerNimcRecord)
            .join(CustomerNimcRecord, CustomerNimcRecord.customer_id == Customer.customer_id)
            .where(
                Customer.kyc_status == "verified",
                CustomerNimcRecord.matched_at >= start,
                CustomerNimcRecord.matched_at < end,
            )
            .order_by(CustomerNimcRecord.matched_at, Customer.customer_id)
        ).all()
        subjects = []
        for customer, record in found:
            numbers = tuple(
                self._session.scalars(
                    select(Line.msisdn)
                    .where(
                        Line.customer_id == customer.customer_id,
                        Line.state != LineState.TERMINATED.value,
                    )
                    .order_by(Line.line_id)
                )
            )
            if not numbers:
                continue  # NCC asks only for customers who have been given a number
            first_activation = self._session.scalar(
                select(func.min(LineAudit.created_at))
                .join(Line, Line.line_id == LineAudit.line_id)
                .where(
                    Line.customer_id == customer.customer_id,
                    LineAudit.to_state == LineState.ACTIVE.value,
                )
            )
            matched_at = _utc(record.matched_at)
            assert matched_at is not None
            subjects.append(
                KycSubject(
                    nin=customer.id_number,
                    numbers=numbers,
                    first_name=record.first_name,
                    last_name=record.last_name,
                    middle_name=record.middle_name,
                    gender=record.gender,
                    date_of_birth=record.date_of_birth,
                    state_of_origin=customer.state_of_origin,
                    lga=customer.lga,
                    contact_phone=customer.phone,
                    address=record.address,
                    verified_at=matched_at,
                    completed_at=_utc(first_activation),
                )
            )
        return subjects
