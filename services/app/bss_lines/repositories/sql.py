"""SQLAlchemy implementation of LinesRepository.

This is the only file in bss_lines that imports models.lines or uses a
SQLAlchemy session.
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bss_lines.domain.customer_sms import SmsKind, welcome_text
from app.bss_lines.models.lines import CustomerSms, Line, LineAudit, Plan, Sim


class SqlLinesRepository:
    def __init__(self, session: Session, *, request_commits: bool = False) -> None:
        """`request_commits`: the caller commits the transaction itself (an API request does).

        Then `commit()` only writes what is pending, because committing from inside the caller's
        `with session.begin()` block closes the transaction and the next statement fails. A job
        that opens a plain session leaves this off and `commit()` commits.
        """
        self._session = session
        self._request_commits = request_commits

    def get(self, line_id: int) -> Line | None:
        # Held until the transaction ends, so two requests changing the same line take turns and
        # the second sees the state the first left. `populate_existing` re-reads a line this
        # session already loaded. (SQLite has no row locks; PostgreSQL does.)
        return self._session.get(Line, line_id, with_for_update=True, populate_existing=True)

    def find_by_identifier(
        self,
        *,
        line_id: int | None = None,
        msisdn: str | None = None,
        iccid: str | None = None,
        imsi: str | None = None,
    ) -> Line | None:
        """Look a line up by exactly one identifier. None if none matches.

        Exactly one of line_id, msisdn, iccid, imsi must be given; the others
        must be None. Raises ValueError if zero or more than one is supplied.
        """
        identifiers = [line_id is not None, msisdn is not None, iccid is not None, imsi is not None]
        if sum(identifiers) != 1:
            raise ValueError("exactly one of line_id, msisdn, iccid, imsi must be given")
        if line_id is not None:
            return self._session.get(Line, line_id)
        stmt = select(Line)
        if msisdn is not None:
            stmt = stmt.where(Line.msisdn == msisdn)
        elif iccid is not None:
            stmt = stmt.where(Line.iccid == iccid)
        elif imsi is not None:
            stmt = stmt.where(Line.imsi == imsi)
        return self._session.execute(stmt).scalar_one_or_none()

    def save(self, line: Line) -> None:
        self._session.add(line)

    def get_plan(self, plan_id: int) -> Plan | None:
        return self._session.get(Plan, plan_id)

    def retire_sim(self, iccid: str) -> None:
        """Mark a SIM retired. Used when a line is terminated."""
        sim = self._session.get(Sim, iccid)
        if sim is not None:
            sim.state = "retired"

    def add_audit(
        self,
        *,
        line_id: int,
        from_state: str,
        to_state: str,
        actor: str,
        reason: str,
    ) -> None:
        self._session.add(
            LineAudit(
                line_id=line_id,
                from_state=from_state,
                to_state=to_state,
                actor=actor,
                reason=reason,
            )
        )

    def add_welcome_sms(self, line_id: int, msisdn: str, *, welcome: bool = False) -> None:
        key = f"welcome:{line_id}"
        if self._session.scalar(select(CustomerSms.sms_id).where(CustomerSms.dedupe_key == key)):
            return
        self._session.add(
            CustomerSms(
                line_id=line_id,
                kind=SmsKind.WELCOME.value,
                dedupe_key=key,
                text=welcome_text(msisdn, welcome=welcome),
            )
        )

    def commit(self) -> None:
        if self._request_commits:
            self._session.flush()
        else:
            self._session.commit()
