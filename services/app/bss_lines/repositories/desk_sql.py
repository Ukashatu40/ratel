"""SQLAlchemy implementations of the interfaces in `desk_ports.py`."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import ColumnElement, delete, func, literal, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.bss_lines.domain.nin_match import NimcIdentity
from app.bss_lines.models.lines import (
    Customer,
    CustomerAudit,
    CustomerNimcRecord,
    Line,
    LineAudit,
    Number,
    Plan,
    Sim,
)
from app.bss_lines.models.replay import IdempotentCreate
from app.bss_lines.models.staff import DeskAudit, StaffSession, StaffUser
from app.bss_lines.repositories.desk_ports import (
    AttentionRow,
    CustomerHistoryRow,
    CustomerRecord,
    CustomerRow,
    DuplicateCreate,
    DuplicateStaff,
    HistoryRow,
    LineRecord,
    LineRow,
    PlanRecord,
    SessionRecord,
    SimRecord,
    StaffEvent,
    StaffRecord,
)


def _utc(moment: datetime) -> datetime:
    """SQLite hands back naive times; they were stored as UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _staff(row: StaffUser) -> StaffRecord:
    return StaffRecord(
        staff_id=row.staff_id,
        email=row.email,
        name=row.name,
        role=row.role,
        password_hash=row.password_hash,
        active=row.active,
        failed_logins=row.failed_logins,
        locked_until=None if row.locked_until is None else _utc(row.locked_until),
        created_at=_utc(row.created_at),
        last_sign_in_at=None if row.last_sign_in_at is None else _utc(row.last_sign_in_at),
        setup_pending=row.setup_code_hash is not None,
        setup_code_expires_at=(
            None if row.setup_code_expires_at is None else _utc(row.setup_code_expires_at)
        ),
    )


class SqlStaffRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_staff(self, *, email: str, name: str, role: str, password_hash: str) -> StaffRecord:
        row = StaffUser(
            email=email,
            name=name,
            role=role,
            password_hash=password_hash,
            active=True,
            failed_logins=0,
        )
        try:
            with self._session.begin_nested():
                self._session.add(row)
                self._session.flush()
        except IntegrityError as exc:
            if self.by_email(email) is None:
                raise
            raise DuplicateStaff from exc
        return _staff(row)

    def by_email(self, email: str, *, lock: bool = False) -> StaffRecord | None:
        statement = select(StaffUser).where(StaffUser.email == email)
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        row = self._session.execute(statement).scalar_one_or_none()
        return None if row is None else _staff(row)

    def by_id(self, staff_id: int, *, lock: bool = False) -> StaffRecord | None:
        row = self._session.get(
            StaffUser, staff_id, with_for_update=lock or None, populate_existing=True
        )
        return None if row is None else _staff(row)

    def by_setup_code(self, code_hash: str) -> StaffRecord | None:
        row = self._session.scalar(
            select(StaffUser)
            .where(StaffUser.setup_code_hash == code_hash)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return None if row is None else _staff(row)

    def lock_active_admins(self) -> list[StaffRecord]:
        rows = self._session.scalars(
            select(StaffUser)
            .where(StaffUser.role == "admin", StaffUser.active)
            .order_by(StaffUser.staff_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return [_staff(row) for row in rows]

    def all_staff(self) -> list[StaffRecord]:
        rows = self._session.scalars(select(StaffUser).order_by(StaffUser.staff_id))
        return [_staff(row) for row in rows]

    def record_failure(self, staff_id: int, failures: int, locked_until: datetime | None) -> None:
        self._session.execute(
            update(StaffUser)
            .where(StaffUser.staff_id == staff_id)
            .values(failed_logins=failures, locked_until=locked_until)
        )

    def clear_failures(self, staff_id: int) -> None:
        self.record_failure(staff_id, 0, None)

    def record_sign_in(self, staff_id: int, now: datetime) -> None:
        self._session.execute(
            update(StaffUser).where(StaffUser.staff_id == staff_id).values(last_sign_in_at=now)
        )

    def set_password_hash(self, staff_id: int, password_hash: str) -> None:
        self._session.execute(
            update(StaffUser)
            .where(StaffUser.staff_id == staff_id)
            .values(
                password_hash=password_hash,
                failed_logins=0,
                locked_until=None,
                setup_code_hash=None,
                setup_code_expires_at=None,
            )
        )

    def set_setup_code(self, staff_id: int, code_hash: str, expires_at: datetime) -> None:
        self._session.execute(
            update(StaffUser)
            .where(StaffUser.staff_id == staff_id)
            .values(setup_code_hash=code_hash, setup_code_expires_at=expires_at)
        )

    def add_event(
        self,
        staff_id: int,
        *,
        action: str,
        actor: str,
        reason: str = "",
        detail: str = "",
        request_key: str | None = None,
        request_hash: str | None = None,
    ) -> None:
        self._session.add(
            DeskAudit(
                area="staff",
                action=action,
                actor=actor,
                staff_id=staff_id,
                reason=reason,
                detail=detail,
                request_key=request_key,
                request_hash=request_hash,
            )
        )
        self._session.flush()

    def event_by_key(self, request_key: str) -> StaffEvent | None:
        row = self._session.scalar(select(DeskAudit).where(DeskAudit.request_key == request_key))
        if row is None or row.staff_id is None or row.request_hash is None:
            return None
        return StaffEvent(row.staff_id, row.request_hash)

    def set_active(self, staff_id: int, active: bool) -> None:
        self._session.execute(
            update(StaffUser).where(StaffUser.staff_id == staff_id).values(active=active)
        )

    def set_role(self, staff_id: int, role: str) -> None:
        self._session.execute(
            update(StaffUser).where(StaffUser.staff_id == staff_id).values(role=role)
        )

    def add_session(
        self, staff_id: int, token_hash: str, expires_at: datetime, now: datetime
    ) -> None:
        self._session.add(
            StaffSession(
                token_hash=token_hash, staff_id=staff_id, expires_at=expires_at, last_seen_at=now
            )
        )
        self._session.flush()

    def session_by_hash(self, token_hash: str) -> tuple[SessionRecord, StaffRecord] | None:
        row = self._session.execute(
            select(StaffSession, StaffUser)
            .join(StaffUser, StaffUser.staff_id == StaffSession.staff_id)
            .where(StaffSession.token_hash == token_hash)
        ).first()
        if row is None:
            return None
        session, staff = row
        record = SessionRecord(
            session_id=session.session_id,
            staff_id=session.staff_id,
            expires_at=_utc(session.expires_at),
            last_seen_at=_utc(session.last_seen_at),
        )
        return record, _staff(staff)

    def touch_session(self, session_id: int, now: datetime) -> None:
        self._session.execute(
            update(StaffSession)
            .where(StaffSession.session_id == session_id)
            .values(last_seen_at=now)
        )

    def delete_session(self, token_hash: str) -> None:
        self._session.execute(delete(StaffSession).where(StaffSession.token_hash == token_hash))

    def delete_sessions_of(self, staff_id: int) -> None:
        self._session.execute(delete(StaffSession).where(StaffSession.staff_id == staff_id))

    def delete_expired_sessions(self, now: datetime) -> int:
        result = self._session.execute(delete(StaffSession).where(StaffSession.expires_at < now))
        return int(result.rowcount or 0)  # type: ignore[attr-defined]


def record_desk_event(session: Session, *, area: str, action: str, actor: str, detail: str) -> None:
    """Record a stock import or a report download, in the caller's transaction. Counts only."""
    session.add(
        DeskAudit(area=area, action=action, actor=actor, staff_id=None, reason="", detail=detail)
    )
    session.flush()


def _customer(row: Customer) -> CustomerRecord:
    return CustomerRecord(
        customer_id=row.customer_id,
        name=row.name,
        phone=row.phone,
        email=row.email,
        id_type=row.id_type,
        id_number=row.id_number,
        address=row.address,
        kyc_status=row.kyc_status,
        blocked=row.blocked,
        date_of_birth=row.date_of_birth,
        state_of_origin=row.state_of_origin,
        lga=row.lga,
    )


class SqlCustomerRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_customer(
        self,
        *,
        name: str,
        phone: str,
        email: str,
        id_type: str,
        id_number: str,
        address: str,
        kyc_status: str,
        date_of_birth: date | None = None,
        state_of_origin: str | None = None,
        lga: str | None = None,
    ) -> CustomerRecord:
        row = Customer(
            date_of_birth=date_of_birth,
            state_of_origin=state_of_origin,
            lga=lga,
            name=name,
            phone=phone,
            email=email,
            id_type=id_type,
            id_number=id_number,
            address=address,
            kyc_status=kyc_status,
            blocked=False,
        )
        self._session.add(row)
        self._session.flush()
        return _customer(row)

    def get_customer(self, customer_id: int) -> CustomerRecord | None:
        row = self._session.get(Customer, customer_id)
        return None if row is None else _customer(row)

    def get_customer_for_update(self, customer_id: int) -> CustomerRecord | None:
        row = self._session.get(Customer, customer_id, with_for_update=True, populate_existing=True)
        return None if row is None else _customer(row)

    def set_kyc_status(self, customer_id: int, status: str) -> CustomerRecord:
        row = self._session.get(Customer, customer_id)
        assert row is not None  # the caller holds the row (get_customer_for_update)
        row.kyc_status = status
        self._session.flush()
        return _customer(row)

    def add_audit(self, customer_id: int, *, action: str, actor: str, reason: str) -> None:
        self._session.add(
            CustomerAudit(customer_id=customer_id, action=action, actor=actor, reason=reason)
        )
        self._session.flush()

    def last_audit_at(self, customer_id: int, action: str) -> datetime | None:
        at = self._session.scalar(
            select(func.max(CustomerAudit.created_at)).where(
                CustomerAudit.customer_id == customer_id, CustomerAudit.action == action
            )
        )
        if at is None:
            return None
        return at if at.tzinfo is not None else at.replace(tzinfo=UTC)

    def save_nimc_record(
        self, customer_id: int, record: NimcIdentity, *, date_of_birth: date, matched_at: datetime
    ) -> None:
        fields = {
            "first_name": record.first_name,
            "middle_name": record.middle_name,
            "last_name": record.last_name,
            "date_of_birth": date_of_birth,
            "gender": record.gender,
            "phone": record.phone,
            "address": record.address,
            "photo": record.photo,
            "source": "bia",
            "matched_at": matched_at,
        }
        row = self._session.get(CustomerNimcRecord, customer_id)
        if row is None:
            self._session.add(CustomerNimcRecord(customer_id=customer_id, **fields))
        else:
            for key, value in fields.items():
                setattr(row, key, value)
        self._session.flush()


class SqlReplayRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def created_by(self, scope: str, key: str) -> int | None:
        return self._session.scalar(
            select(IdempotentCreate.resource_id).where(
                IdempotentCreate.scope == scope, IdempotentCreate.key == key
            )
        )

    def remember(self, scope: str, key: str, resource_id: int) -> None:
        try:
            with self._session.begin_nested():
                self._session.add(IdempotentCreate(scope=scope, key=key, resource_id=resource_id))
                self._session.flush()
        except IntegrityError as exc:
            raise DuplicateCreate from exc


class SqlCatalogRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def plans_on_sale(self) -> list[PlanRecord]:
        rows = self._session.scalars(
            select(Plan).where(Plan.state == "on_sale").order_by(Plan.plan_id)
        )
        return [
            PlanRecord(
                plan_id=p.plan_id,
                name=p.name,
                price_kobo=p.price_kobo,
                validity_days=p.validity_days,
                data_bytes=p.data_bytes,
                speed_ul_mbps=p.speed_ul_mbps,
                speed_dl_mbps=p.speed_dl_mbps,
                slow_ul_mbps=p.slow_ul_mbps,
                slow_dl_mbps=p.slow_dl_mbps,
                channels=p.channels,
                on_exhaustion=p.on_exhaustion,
                state=p.state,
            )
            for p in rows
        ]

    def free_sims(self, limit: int, suffix: str | None = None) -> list[SimRecord]:
        stock = select(Sim).where(Sim.state == "in_stock")
        if suffix is not None:
            # Match the Desk's paired number (234 + last ten IMSI digits) before limiting.
            number = literal("234") + func.substr(Sim.imsi, func.length(Sim.imsi) - 9)
            stock = stock.where(or_(Sim.iccid.endswith(suffix), number.endswith(suffix)))
        rows = self._session.scalars(stock.order_by(Sim.iccid).limit(limit))
        return [SimRecord(s.iccid, s.imsi, s.batch, s.state) for s in rows]

    def free_numbers(self, limit: int) -> list[str]:
        rows = self._session.scalars(
            select(Number.msisdn)
            .where(Number.state == "available")
            .order_by(Number.msisdn)
            .limit(limit)
        )
        return list(rows)


def _line(row: Line) -> LineRecord:
    return LineRecord(
        line_id=row.line_id,
        customer_id=row.customer_id,
        iccid=row.iccid,
        imsi=row.imsi,
        msisdn=row.msisdn,
        plan_id=row.plan_id,
        state=row.state,
        state_before_suspension=row.state_before_suspension,
        expires_at=None if row.expires_at is None else _utc(row.expires_at),
        router_device=bool(row.router_device),
        pending_welcome_bytes=row.welcome.pending if row.welcome else 0,
    )


class SqlLineSalesRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_plan(self, plan_id: int) -> PlanRecord | None:
        p = self._session.get(Plan, plan_id)
        if p is None:
            return None
        return PlanRecord(
            plan_id=p.plan_id,
            name=p.name,
            price_kobo=p.price_kobo,
            validity_days=p.validity_days,
            data_bytes=p.data_bytes,
            speed_ul_mbps=p.speed_ul_mbps,
            speed_dl_mbps=p.speed_dl_mbps,
            slow_ul_mbps=p.slow_ul_mbps,
            slow_dl_mbps=p.slow_dl_mbps,
            channels=p.channels,
            on_exhaustion=p.on_exhaustion,
            state=p.state,
        )

    def take_sim(self, iccid: str) -> SimRecord | None:
        # One statement: the database lets exactly one of two simultaneous callers see the row.
        # Raw SQL, as in services/stock.py: a SIM's state is not a line's, and the line-state
        # rule refuses any `.values(state=...)` it cannot attribute.
        row = self._session.execute(
            text(
                "UPDATE sim SET state = 'in_use', updated_at = now() "
                "WHERE iccid = :iccid AND state = 'in_stock' RETURNING iccid, imsi, batch"
            ),
            {"iccid": iccid},
        ).first()
        return None if row is None else SimRecord(row.iccid, row.imsi, row.batch, "in_use")

    def take_number(self, msisdn: str) -> bool:
        row = self._session.execute(
            text(
                "UPDATE number SET state = 'in_use', updated_at = now() "
                "WHERE msisdn = :msisdn AND state = 'available' RETURNING msisdn"
            ),
            {"msisdn": msisdn},
        ).first()
        return row is not None

    def add_line(
        self,
        *,
        customer_id: int,
        iccid: str,
        imsi: str,
        msisdn: str,
        plan_id: int,
        router_device: bool = False,
    ) -> LineRecord:
        row = Line(
            router_device=router_device,
            customer_id=customer_id,
            iccid=iccid,
            imsi=imsi,
            msisdn=msisdn,
            plan_id=plan_id,
            state="awaiting_activation",
        )
        self._session.add(row)
        self._session.flush()
        return _line(row)

    def get_line(self, line_id: int) -> LineRecord | None:
        row = self._session.get(Line, line_id)
        return None if row is None else _line(row)


def _counted(rows: Iterable[Any]) -> dict[str, int]:
    """(name, count) rows as a dict."""
    return {name: int(n) for name, n in rows}


def _like(q: str) -> str:
    """`q` as a contains-pattern. `%`, `_` and the escape character in `q` match themselves."""
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _contains(column: ColumnElement[str] | Any, q: str) -> ColumnElement[bool]:
    return column.ilike(_like(q), escape="\\")


class SqlDeskReadRepository:
    """RatelDesk's read-only views. Never writes, never commits."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def list_customers(
        self, *, q: str, kyc_status: str | None, offset: int, limit: int
    ) -> tuple[list[CustomerRow], int, dict[str, int]]:
        search = (
            [
                or_(
                    _contains(Customer.name, q),
                    _contains(Customer.phone, q),
                    _contains(Customer.email, q),
                )
            ]
            if q
            else []
        )
        counts = _counted(
            self._session.execute(
                select(Customer.kyc_status, func.count())
                .where(*search)
                .group_by(Customer.kyc_status)
            )
        )
        total = counts.get(kyc_status, 0) if kyc_status else sum(counts.values())
        lines_count = (
            select(func.count())
            .where(Line.customer_id == Customer.customer_id)
            .correlate(Customer)
            .scalar_subquery()
        )
        statement = select(Customer, lines_count).where(*search)
        if kyc_status:
            statement = statement.where(Customer.kyc_status == kyc_status)
        rows = self._session.execute(
            statement.order_by(Customer.customer_id.desc()).offset(offset).limit(limit)
        ).all()
        return (
            [
                CustomerRow(
                    customer_id=c.customer_id,
                    name=c.name,
                    phone=c.phone,
                    email=c.email,
                    kyc_status=c.kyc_status,
                    blocked=c.blocked,
                    lines_count=int(n),
                )
                for c, n in rows
            ],
            total,
            counts,
        )

    def list_lines(
        self, *, q: str, state: str | None, offset: int, limit: int, with_names: bool
    ) -> tuple[list[LineRow], int, dict[str, int]]:
        matches = [_contains(Line.msisdn, q), _contains(Line.iccid, q), Line.imsi == q]
        if with_names:
            matches.append(_contains(Customer.name, q))
        search = [or_(*matches)] if q else []
        counts = _counted(
            self._session.execute(
                select(Line.state, func.count())
                .join(Customer, Customer.customer_id == Line.customer_id)
                .where(*search)
                .group_by(Line.state)
            )
        )
        total = counts.get(state, 0) if state else sum(counts.values())
        statement = (
            select(Line, Customer.name, Plan.name)
            .options(selectinload(Line.welcome))
            .join(Customer, Customer.customer_id == Line.customer_id)
            .join(Plan, Plan.plan_id == Line.plan_id)
            .where(*search)
        )
        if state:
            statement = statement.where(Line.state == state)
        rows = self._session.execute(
            statement.order_by(Line.line_id.desc()).offset(offset).limit(limit)
        ).all()
        return (
            [
                LineRow(
                    line_id=line.line_id,
                    customer_id=line.customer_id,
                    customer_name=customer_name if with_names else None,
                    iccid=line.iccid,
                    imsi=line.imsi,
                    msisdn=line.msisdn,
                    plan_id=line.plan_id,
                    plan_name=plan_name,
                    state=line.state,
                    pending_welcome_bytes=line.welcome.pending if line.welcome else 0,
                    expires_at=None if line.expires_at is None else _utc(line.expires_at),
                )
                for line, customer_name, plan_name in rows
            ],
            total,
            counts,
        )

    def line_history(
        self, line_id: int, *, offset: int, limit: int
    ) -> tuple[list[HistoryRow], int] | None:
        if self._session.get(Line, line_id) is None:
            return None
        total = self._session.scalar(
            select(func.count()).select_from(LineAudit).where(LineAudit.line_id == line_id)
        )
        rows = self._session.scalars(
            select(LineAudit)
            .where(LineAudit.line_id == line_id)
            .order_by(LineAudit.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return (
            [
                HistoryRow(
                    at=_utc(r.created_at),
                    from_state=r.from_state,
                    to_state=r.to_state,
                    actor=r.actor,
                    reason=r.reason,
                )
                for r in rows
            ],
            int(total or 0),
        )

    def customer_history(
        self, customer_id: int, *, offset: int, limit: int
    ) -> tuple[list[CustomerHistoryRow], int] | None:
        if self._session.get(Customer, customer_id) is None:
            return None
        total = self._session.scalar(
            select(func.count())
            .select_from(CustomerAudit)
            .where(CustomerAudit.customer_id == customer_id)
        )
        rows = self._session.scalars(
            select(CustomerAudit)
            .where(CustomerAudit.customer_id == customer_id)
            .order_by(CustomerAudit.id.desc())
            .offset(offset)
            .limit(limit)
        )
        return (
            [
                CustomerHistoryRow(
                    at=_utc(r.created_at), action=r.action, actor=r.actor, reason=r.reason
                )
                for r in rows
            ],
            int(total or 0),
        )

    def line_state_counts(self) -> dict[str, int]:
        return _counted(
            self._session.execute(select(Line.state, func.count()).group_by(Line.state))
        )

    def kyc_pending_count(self) -> int:
        return int(
            self._session.scalar(
                select(func.count()).select_from(Customer).where(Customer.kyc_status == "pending")
            )
            or 0
        )

    def attention(self, limit: int) -> list[AttentionRow]:
        ran_out_at = (
            select(func.max(LineAudit.created_at))
            .where(LineAudit.line_id == Line.line_id, LineAudit.to_state == "out_of_data")
            .correlate(Line)
            .scalar_subquery()
        )
        out_of_data = self._session.execute(
            select(Line, Customer.name, func.coalesce(ran_out_at, Line.updated_at))
            .join(Customer, Customer.customer_id == Line.customer_id)
            .where(Line.state == "out_of_data")
            .order_by(func.coalesce(ran_out_at, Line.updated_at), Line.line_id)
            .limit(limit)
        ).all()
        waiting = self._session.scalars(
            select(Customer)
            .where(Customer.kyc_status == "pending")
            .order_by(Customer.created_at, Customer.customer_id)
            .limit(limit)
        ).all()
        items = [
            AttentionRow(
                issue="out_of_data",
                customer_id=line.customer_id,
                line_id=line.line_id,
                customer_name=name,
                msisdn=line.msisdn,
                since=_utc(since),
            )
            for line, name, since in out_of_data
        ]
        for customer in waiting:
            newest = self._session.scalar(
                select(Line)
                .where(Line.customer_id == customer.customer_id)
                .order_by(Line.line_id.desc())
                .limit(1)
            )
            items.append(
                AttentionRow(
                    issue="pending_kyc",
                    customer_id=customer.customer_id,
                    line_id=None if newest is None else newest.line_id,
                    customer_name=customer.name,
                    msisdn=None if newest is None else newest.msisdn,
                    since=_utc(customer.created_at),
                )
            )
        return items
