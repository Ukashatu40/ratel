"""Storage interfaces for what RatelDesk uses: staff, customers, the catalogue, repeated creates.

Kept apart from `ports.py` (the lines themselves). Services depend on these protocols, not on
SQLAlchemy; the implementations are in `desk_sql.py`. Everything works inside the caller's
transaction and never commits.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Protocol

from app.bss_lines.domain.nin_match import NimcIdentity


class DuplicateStaff(Exception):
    """An account with this email exists already. Nothing was changed."""


class DuplicateCreate(Exception):
    """This Idempotency-Key already created a record (a retry that raced the first call)."""


@dataclass(frozen=True)
class StaffRecord:
    staff_id: int
    email: str
    name: str
    role: str
    password_hash: str
    active: bool
    failed_logins: int
    locked_until: datetime | None
    created_at: datetime
    last_sign_in_at: datetime | None = None
    setup_pending: bool = False
    setup_code_expires_at: datetime | None = None


@dataclass(frozen=True)
class StaffEvent:
    """The first history row of an account change, found again by its Idempotency-Key."""

    staff_id: int
    request_hash: str


@dataclass(frozen=True)
class SessionRecord:
    session_id: int
    staff_id: int
    expires_at: datetime
    last_seen_at: datetime


class StaffRepository(Protocol):
    def add_staff(self, *, email: str, name: str, role: str, password_hash: str) -> StaffRecord:
        """Store a new account. Raises `DuplicateStaff` if the email is taken."""
        ...

    def by_email(self, email: str, *, lock: bool = False) -> StaffRecord | None:
        """The account with this (already normalised) email. `lock` holds it for the transaction."""
        ...

    def by_id(self, staff_id: int, *, lock: bool = False) -> StaffRecord | None: ...

    def by_setup_code(self, code_hash: str) -> StaffRecord | None:
        """The account holding this setup code, locked for the transaction."""
        ...

    def lock_active_admins(self) -> list[StaffRecord]:
        """Every active admin, locked in one fixed order, so account changes take turns."""
        ...

    def all_staff(self) -> list[StaffRecord]: ...

    def record_failure(
        self, staff_id: int, failures: int, locked_until: datetime | None
    ) -> None: ...

    def clear_failures(self, staff_id: int) -> None: ...

    def record_sign_in(self, staff_id: int, now: datetime) -> None: ...

    def set_password_hash(self, staff_id: int, password_hash: str) -> None:
        """Also clears a lockout and any setup code."""
        ...

    def set_setup_code(self, staff_id: int, code_hash: str, expires_at: datetime) -> None: ...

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
        """Append to the history of this account."""
        ...

    def event_by_key(self, request_key: str) -> StaffEvent | None: ...

    def set_active(self, staff_id: int, active: bool) -> None: ...

    def set_role(self, staff_id: int, role: str) -> None: ...

    def add_session(
        self, staff_id: int, token_hash: str, expires_at: datetime, now: datetime
    ) -> None: ...

    def session_by_hash(self, token_hash: str) -> tuple[SessionRecord, StaffRecord] | None: ...

    def touch_session(self, session_id: int, now: datetime) -> None: ...

    def delete_session(self, token_hash: str) -> None: ...

    def delete_sessions_of(self, staff_id: int) -> None: ...

    def delete_expired_sessions(self, now: datetime) -> int: ...


@dataclass(frozen=True)
class CustomerRecord:
    customer_id: int
    name: str
    phone: str
    email: str
    id_type: str
    id_number: str
    address: str
    kyc_status: str
    blocked: bool
    date_of_birth: date | None = None
    state_of_origin: str | None = None
    lga: str | None = None


class CustomerRepository(Protocol):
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
    ) -> CustomerRecord: ...

    def get_customer(self, customer_id: int) -> CustomerRecord | None: ...

    def get_customer_for_update(self, customer_id: int) -> CustomerRecord | None:
        """The customer, locked until the transaction ends, so two decisions take turns."""
        ...

    def set_kyc_status(self, customer_id: int, status: str) -> CustomerRecord: ...

    def add_audit(self, customer_id: int, *, action: str, actor: str, reason: str) -> None:
        """Append to the customer's history. Never edited afterwards."""
        ...

    def last_audit_at(self, customer_id: int, action: str) -> datetime | None:
        """When the customer's history last had this action (UTC), or None."""
        ...

    def save_nimc_record(
        self, customer_id: int, record: NimcIdentity, *, date_of_birth: date, matched_at: datetime
    ) -> None:
        """Keep NIMC's matched record for the customer, replacing an earlier one."""
        ...


class ReplayRepository(Protocol):
    """Which Idempotency-Key created which record."""

    def created_by(self, scope: str, key: str) -> int | None:
        """The id of the record this key created, or None if it has not been used."""
        ...

    def remember(self, scope: str, key: str, resource_id: int) -> None:
        """Raises `DuplicateCreate` if the key was used in the meantime."""
        ...


@dataclass(frozen=True)
class PlanRecord:
    plan_id: int
    name: str
    price_kobo: int
    validity_days: int
    data_bytes: int
    speed_ul_mbps: float
    speed_dl_mbps: float
    slow_ul_mbps: float | None
    slow_dl_mbps: float | None
    channels: str
    on_exhaustion: str
    state: str


@dataclass(frozen=True)
class SimRecord:
    iccid: str
    imsi: str
    batch: str
    state: str


class CatalogRepository(Protocol):
    def plans_on_sale(self) -> Sequence[PlanRecord]: ...

    def free_sims(self, limit: int, suffix: str | None = None) -> Sequence[SimRecord]: ...

    def free_numbers(self, limit: int) -> Sequence[str]: ...


@dataclass(frozen=True)
class LineRecord:
    line_id: int
    customer_id: int
    iccid: str
    imsi: str
    msisdn: str
    plan_id: int
    state: str
    state_before_suspension: str | None
    expires_at: datetime | None
    router_device: bool = False
    pending_welcome_bytes: int = 0


class LineSalesRepository(Protocol):
    """What selling a SIM needs: the plan, taking stock, and writing the line."""

    def get_plan(self, plan_id: int) -> PlanRecord | None: ...

    def take_sim(self, iccid: str) -> SimRecord | None:
        """Atomically take a free SIM. None if it is not free (taken, retired or unknown)."""
        ...

    def take_number(self, msisdn: str) -> bool:
        """Atomically take a free number. False if it is not free (taken or unknown)."""
        ...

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
        """A new line in `awaiting_activation`."""
        ...

    def get_line(self, line_id: int) -> LineRecord | None: ...


@dataclass(frozen=True)
class CustomerRow:
    """A customer in a list: no NIN, no address."""

    customer_id: int
    name: str
    phone: str
    email: str
    kyc_status: str
    blocked: bool
    lines_count: int


@dataclass(frozen=True)
class LineRow:
    line_id: int
    customer_id: int
    customer_name: str | None  # None when the reader may not see names
    iccid: str
    imsi: str
    msisdn: str
    plan_id: int
    plan_name: str
    state: str
    expires_at: datetime | None
    pending_welcome_bytes: int = 0


@dataclass(frozen=True)
class HistoryRow:
    at: datetime
    from_state: str
    to_state: str
    actor: str
    reason: str


@dataclass(frozen=True)
class CustomerHistoryRow:
    at: datetime
    action: str
    actor: str
    reason: str


@dataclass(frozen=True)
class AttentionRow:
    issue: str  # "out_of_data" | "pending_kyc"
    customer_id: int
    line_id: int | None
    customer_name: str
    msisdn: str | None
    since: datetime


class DeskReadRepository(Protocol):
    """Read-only views for RatelDesk's lists, a line's history and the front page."""

    def list_customers(
        self, *, q: str, kyc_status: str | None, offset: int, limit: int
    ) -> tuple[list[CustomerRow], int, dict[str, int]]:
        """A page, the total matching, and the count per `kyc_status` for `q` alone."""
        ...

    def list_lines(
        self, *, q: str, state: str | None, offset: int, limit: int, with_names: bool
    ) -> tuple[list[LineRow], int, dict[str, int]]:
        """A page, the total matching, and the count per `state` for `q` alone.

        Without `with_names` the customer's name is None and `q` does not match on it: a search
        that found a line by name would give the name away.
        """
        ...

    def line_history(
        self, line_id: int, *, offset: int, limit: int
    ) -> tuple[list[HistoryRow], int] | None:
        """Newest first, with the total. None if there is no such line."""
        ...

    def customer_history(
        self, customer_id: int, *, offset: int, limit: int
    ) -> tuple[list[CustomerHistoryRow], int] | None:
        """Newest first, with the total. None if there is no such customer."""
        ...

    def line_state_counts(self) -> dict[str, int]: ...

    def kyc_pending_count(self) -> int: ...

    def attention(self, limit: int) -> list[AttentionRow]:
        """Up to `limit` of each issue, the longest waiting first."""
        ...
