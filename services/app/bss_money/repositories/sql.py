"""The ledger on PostgreSQL (and SQLite in unit tests), through SQLAlchemy.

Only this module talks to the database for RatelBSS: money. It works inside the transaction the
caller owns and never commits, so a purchase can post a debit and its VAT entry together or not
at all. No rules here: those are in the domain and the services.

The rating job's storage (`SqlRatingRepository`) also reads the RatelMeter API's `usage_record`
table and the lines of bss_lines, which BSS: money is allowed to do (docs/DEPENDENCIES.md), and
writes only BSS: money's own tables.
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import Any
from typing import cast as type_cast

from sqlalchemy import (
    BigInteger,
    ColumnElement,
    String,
    and_,
    case,
    cast,
    exists,
    func,
    literal,
    null,
    or_,
    select,
    true,
    union_all,
    update,
)
from sqlalchemy.dialects import postgresql, sqlite
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import InstrumentedAttribute, Session, aliased

from app.bss_lines.domain.customer_sms import SmsKind
from app.bss_lines.domain.state_machine import LineState, validate_transition
from app.bss_lines.models.lines import Bundle as BundleRow
from app.bss_lines.models.lines import CustomerAudit, CustomerSms, Line, LineAudit, WelcomeWindow
from app.bss_lines.models.lines import Plan as PlanRow
from app.bss_lines.models.staff import DeskAudit, StaffUser
from app.bss_money.domain.allowance import Bucket, SourceKind
from app.bss_money.domain.audit_log import CUSTOMER_PREFIX, STAFF_PREFIX, ActorKind, AuditArea
from app.bss_money.domain.call_health import (
    LONGEST_CALL,
    WRONG_FORMS,
    CallCount,
    CallType,
    MostAtOnce,
    Window,
    WrongNumber,
)
from app.bss_money.domain.call_records import CallLine, Rated
from app.bss_money.domain.catalogue import CatalogueSettings, channels_to_list
from app.bss_money.domain.complimentary import Grant, GrantConflict, GrantReason, GrantRequest
from app.bss_money.domain.data_warnings import Renewal, renewal_warnings
from app.bss_money.domain.entries import EntryKind, Posting
from app.bss_money.domain.money_sms import complimentary_sms
from app.bss_money.domain.networks import PREFIXES, Network
from app.bss_money.domain.plans import Bundle as BundleOffer
from app.bss_money.domain.plans import OnExhaustion, Plan
from app.bss_money.domain.purchase import OfferKind
from app.bss_money.domain.rating import RatingResult, UsageRecord
from app.bss_money.domain.voice import answered_seconds
from app.bss_money.domain.voice_tariffs import Action, RevisionConflict, TariffEvent
from app.bss_money.domain.voucher_batches import batch_name
from app.bss_money.domain.vouchers import VoucherState
from app.bss_money.domain.wallets import WalletMismatch
from app.bss_money.models.allowance import AllowanceBucket, AllowanceReceipt, ComplimentaryGrant
from app.bss_money.models.catalogue import (
    CallCharge,
    CallRating,
    CatalogueAudit,
    CatalogueSetting,
    VoiceTariffEvent,
)
from app.bss_money.models.ledger import LedgerEntry, Wallet
from app.bss_money.models.payments import Payment
from app.bss_money.models.prepaid import CallReservation, SmsCharge
from app.bss_money.models.rating import UsageRating
from app.bss_money.models.vouchers import (
    Voucher,
    VoucherAttempt,
    VoucherBatch,
    VoucherEvent,
    VoucherPinAttempt,
)
from app.bss_money.repositories.ports import (
    AllowanceRow,
    AuditFilter,
    AuditLogRow,
    AuditPlace,
    AuditRow,
    BalanceOutOfRange,
    BatchView,
    CallRecordSearch,
    CallSearch,
    CallToCharge,
    CallToRate,
    CardView,
    DuplicateEntry,
    DuplicateKey,
    LedgerRow,
    LineCallRow,
    LineUsageRow,
    LiveCallRow,
    MoneyMoved,
    NetworkCallRow,
    NewOffer,
    NewVoucher,
    OfferView,
    PendingSms,
    PrepaidLine,
    RatedLine,
    ReceiptRow,
    ReservationView,
    RouteBackfill,
    RouteCount,
    RouteOutcome,
    SmsChargeView,
    StoredEntry,
    StoredPayment,
    StoredVoucher,
    VoucherNotRedeemable,
)
from app.meter_api.models import (
    CallRecordModel,
    LiveCallModel,
    LiveCallReportModel,
    UsageRecordModel,
)


class SqlLedgerRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def append(self, posting: Posting) -> tuple[StoredEntry, int]:
        self._ensure_wallet(posting.line_id)
        try:
            # A savepoint: if the entry or the balance update fails, neither is kept, and the
            # caller's transaction can carry on.
            with self._session.begin_nested():
                entry = LedgerEntry(
                    line_id=posting.line_id,
                    amount_kobo=posting.amount_kobo,
                    kind=posting.kind.value,
                    reference=posting.reference,
                )
                self._session.add(entry)
                self._session.flush()
                balance = self._add_to_balance(posting.line_id, posting.amount_kobo)
        except IntegrityError as exc:
            if self.find(posting.line_id, posting.kind.value, posting.reference) is None:
                raise  # some other rule failed: do not call it a duplicate
            raise DuplicateEntry from exc
        except DataError as exc:
            raise BalanceOutOfRange from exc
        return _stored(entry), balance

    def find(self, line_id: int, kind: str, reference: str) -> StoredEntry | None:
        entry = self._session.execute(
            select(LedgerEntry).where(
                LedgerEntry.line_id == line_id,
                LedgerEntry.kind == kind,
                LedgerEntry.reference == reference,
            )
        ).scalar_one_or_none()
        return None if entry is None else _stored(entry)

    def balance(self, line_id: int) -> int | None:
        value = self._session.execute(
            select(Wallet.balance_kobo).where(Wallet.line_id == line_id)
        ).scalar_one_or_none()
        return None if value is None else int(value)

    def mismatches(self) -> list[WalletMismatch]:
        # Starts from the wallets: an entry cannot exist without one (foreign key), and a wallet
        # with no entries must have a zero balance.
        totals = (
            select(LedgerEntry.line_id, func.sum(LedgerEntry.amount_kobo).label("total"))
            .group_by(LedgerEntry.line_id)
            .subquery()
        )
        ledger_total = func.coalesce(totals.c.total, 0)
        rows = self._session.execute(
            select(Wallet.line_id, Wallet.balance_kobo, ledger_total)
            .outerjoin(totals, totals.c.line_id == Wallet.line_id)
            .where(Wallet.balance_kobo != ledger_total)
            .order_by(Wallet.line_id)
        ).all()
        return [WalletMismatch(int(r[0]), int(r[1]), int(r[2])) for r in rows]

    def _ensure_wallet(self, line_id: int) -> None:
        """Create the wallet with a zero balance if there is none. Safe to repeat and to race."""
        dialect = self._session.get_bind().dialect.name
        if dialect == "postgresql":
            pg = postgresql.insert(Wallet).values(line_id=line_id, balance_kobo=0)
            self._session.execute(pg.on_conflict_do_nothing(index_elements=[Wallet.line_id]))
        elif dialect == "sqlite":
            lite = sqlite.insert(Wallet).values(line_id=line_id, balance_kobo=0)
            self._session.execute(lite.on_conflict_do_nothing(index_elements=[Wallet.line_id]))
        else:
            raise NotImplementedError(
                f"the ledger supports PostgreSQL (and SQLite in tests), not {dialect}"
            )

    def _add_to_balance(self, line_id: int, amount_kobo: int) -> int:
        """One statement, so two postings to a line at the same moment cannot lose one."""
        new_balance = self._session.execute(
            update(Wallet)
            .where(Wallet.line_id == line_id)
            .values(balance_kobo=Wallet.balance_kobo + amount_kobo)
            .returning(Wallet.balance_kobo)
        ).scalar_one()
        return int(new_balance)


def _stored(entry: LedgerEntry) -> StoredEntry:
    return StoredEntry(
        entry.entry_id,
        entry.line_id,
        entry.amount_kobo,
        entry.kind,
        entry.reference,
        entry.created_at,
    )


def _stored_voucher(row: Voucher) -> StoredVoucher:
    return StoredVoucher(
        voucher_id=row.voucher_id,
        pin_hash=row.pin_hash,
        face_value_kobo=row.face_value_kobo,
        state=VoucherState(row.state),
        expires_at=None if row.expires_at is None else _utc(row.expires_at),
        used_by_line_id=row.used_by_line_id,
    )


class SqlVoucherRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_all(self, vouchers: Sequence[NewVoucher]) -> list[int]:
        rows = [
            Voucher(
                card_number=v.card_number,
                pin_hash=v.pin_hash,
                face_value_kobo=v.face_value_kobo,
                state=VoucherState.REQUESTED.value,
                batch=v.batch,
                expires_at=v.expires_at,
                pin_lookup=v.pin_lookup,
            )
            for v in vouchers
        ]
        self._session.add_all(rows)
        self._session.flush()
        return [row.voucher_id for row in rows]

    def lock_card(self, card_number: str) -> StoredVoucher | None:
        if self._session.get_bind().dialect.name == "postgresql":
            # Held to the end of the transaction. It exists even when there is no row to lock.
            self._session.execute(
                select(func.pg_advisory_xact_lock(func.hashtextextended(card_number, 0)))
            )
        row = self._session.execute(
            select(Voucher)
            .where(Voucher.card_number == card_number)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if row is None:
            return None
        return _stored_voucher(row)

    def failed_attempts_since(self, card_number: str, since: datetime) -> int:
        return (
            self._session.scalar(
                select(func.count(VoucherAttempt.attempt_id)).where(
                    VoucherAttempt.card_number == card_number,
                    VoucherAttempt.attempted_at > since,
                )
            )
            or 0
        )

    def record_failed_attempt(self, card_number: str, at: datetime) -> None:
        self._session.add(VoucherAttempt(card_number=card_number, attempted_at=at))
        self._session.flush()

    def lock_msisdn(self, msisdn: str) -> None:
        if self._session.get_bind().dialect.name == "postgresql":
            key = f"voucher-pin:{msisdn}"
            self._session.execute(select(func.pg_advisory_xact_lock(func.hashtextextended(key, 0))))

    def lock_card_by_lookup(self, pin_lookup: str) -> StoredVoucher | None:
        row = self._session.execute(
            select(Voucher)
            .where(Voucher.pin_lookup == pin_lookup)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        return None if row is None else _stored_voucher(row)

    def pin_failures_since(self, msisdn: str, since: datetime) -> int:
        return (
            self._session.scalar(
                select(func.count(VoucherPinAttempt.attempt_id)).where(
                    VoucherPinAttempt.msisdn == msisdn, VoucherPinAttempt.attempted_at > since
                )
            )
            or 0
        )

    def record_pin_failure(self, msisdn: str, at: datetime) -> None:
        self._session.add(VoucherPinAttempt(msisdn=msisdn, attempted_at=at))
        self._session.flush()

    def mark_used(self, voucher_id: int, line_id: int, at: datetime) -> None:
        result = self._session.execute(
            update(Voucher)
            .where(Voucher.voucher_id == voucher_id, Voucher.state == VoucherState.ON_SALE.value)
            .values(state=VoucherState.USED.value, used_by_line_id=line_id, used_at=at)
        )
        if result.rowcount != 1:  # type: ignore[attr-defined]  # CursorResult has it
            raise VoucherNotRedeemable

    def state_of(self, voucher_id: int) -> VoucherState | None:
        state = self._session.scalar(select(Voucher.state).where(Voucher.voucher_id == voucher_id))
        return None if state is None else VoucherState(state)

    def batch_cards(self, batch: str) -> list[tuple[int, VoucherState]]:
        rows = self._session.execute(
            select(Voucher.voucher_id, Voucher.state)
            .where(Voucher.batch == batch)
            .order_by(Voucher.voucher_id)
            .with_for_update()
        )
        return [(voucher_id, VoucherState(state)) for voucher_id, state in rows]

    def set_state(self, voucher_id: int, state: VoucherState) -> None:
        self._session.execute(
            update(Voucher).where(Voucher.voucher_id == voucher_id).values(state=state.value)
        )


class SqlVoucherAdminRepository:
    """Voucher batches and cards for RatelDesk (repositories/ports.py, VoucherAdminRepository)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def _view(self, row: VoucherBatch) -> BatchView:
        used = self._session.scalar(
            select(func.count(Voucher.voucher_id)).where(
                Voucher.batch == row.name, Voucher.state == VoucherState.USED.value
            )
        )
        return BatchView(
            batch_id=row.batch_id,
            name=row.name,
            face_value_kobo=row.face_value_kobo,
            card_count=row.card_count,
            state=row.state,
            requested_by=row.requested_by,
            requested_at=None if row.created_at is None else _utc(row.created_at),
            approved_by=row.approved_by,
            printed_by=row.printed_by,
            printed_at=None if row.printed_at is None else _utc(row.printed_at),
            cards_used=used or 0,
        )

    def batches(self, limit: int) -> list[BatchView]:
        rows = self._session.scalars(
            select(VoucherBatch).order_by(VoucherBatch.batch_id.desc()).limit(limit)
        )
        return [self._view(row) for row in rows]

    def batch(self, batch_id: int, *, lock: bool = False) -> BatchView | None:
        query = select(VoucherBatch).where(VoucherBatch.batch_id == batch_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        row = self._session.scalar(query)
        return None if row is None else self._view(row)

    def batch_for_key(self, idempotency_key: str) -> BatchView | None:
        row = self._session.scalar(
            select(VoucherBatch).where(VoucherBatch.idempotency_key == idempotency_key)
        )
        return None if row is None else self._view(row)

    def add_batch(
        self, *, face_value_kobo: int, card_count: int, requested_by: str, idempotency_key: str
    ) -> BatchView:
        row = VoucherBatch(
            name=f"pending-{secrets.token_hex(8)}",  # renamed from its id just below
            face_value_kobo=face_value_kobo,
            card_count=card_count,
            state="requested",
            requested_by=requested_by,
            idempotency_key=idempotency_key,
        )
        self._session.add(row)
        self._session.flush()
        row.name = batch_name(row.batch_id)
        self._session.flush()
        return self._view(row)

    def set_batch(
        self,
        batch_id: int,
        *,
        state: str,
        approved_by: str | None = None,
        printed_by: str | None = None,
        printed_at: datetime | None = None,
    ) -> None:
        values: dict[str, object] = {"state": state}
        if approved_by is not None:
            values["approved_by"] = approved_by
        if printed_by is not None:
            values["printed_by"] = printed_by
            values["printed_at"] = printed_at
        self._session.execute(
            update(VoucherBatch).where(VoucherBatch.batch_id == batch_id).values(**values)
        )

    def add_cards(self, cards: Sequence[NewVoucher], state: VoucherState) -> list[int]:
        rows = [
            Voucher(
                card_number=v.card_number,
                pin_hash=v.pin_hash,
                face_value_kobo=v.face_value_kobo,
                state=state.value,
                batch=v.batch,
                expires_at=v.expires_at,
                pin_lookup=v.pin_lookup,
            )
            for v in cards
        ]
        self._session.add_all(rows)
        self._session.flush()
        return [row.voucher_id for row in rows]

    def cards_of(self, batch: str) -> list[tuple[int, VoucherState]]:
        rows = self._session.execute(
            select(Voucher.voucher_id, Voucher.state)
            .where(Voucher.batch == batch)
            .order_by(Voucher.voucher_id)
            .with_for_update()
        )
        return [(voucher_id, VoucherState(state)) for voucher_id, state in rows]

    def set_card_states(self, voucher_ids: Sequence[int], state: VoucherState) -> None:
        if voucher_ids:
            self._session.execute(
                update(Voucher)
                .where(Voucher.voucher_id.in_(list(voucher_ids)))
                .values(state=state.value)
            )

    def _card(self, query) -> CardView | None:  # type: ignore[no-untyped-def]
        row = self._session.execute(query).first()
        if row is None:
            return None
        card, msisdn = row
        return CardView(
            voucher_id=card.voucher_id,
            card_number=card.card_number,
            batch=card.batch,
            face_value_kobo=card.face_value_kobo,
            state=VoucherState(card.state),
            used_by_msisdn=msisdn,
            used_at=None if card.used_at is None else _utc(card.used_at),
        )

    def card(self, card_number: str) -> CardView | None:
        return self._card(
            select(Voucher, Line.msisdn)
            .outerjoin(Line, Line.line_id == Voucher.used_by_line_id)
            .where(Voucher.card_number == card_number)
        )

    def card_by_id(self, voucher_id: int, *, lock: bool = False) -> CardView | None:
        query = (
            select(Voucher, Line.msisdn)
            .outerjoin(Line, Line.line_id == Voucher.used_by_line_id)
            .where(Voucher.voucher_id == voucher_id)
        )
        if lock:
            query = query.with_for_update(of=Voucher).execution_options(populate_existing=True)
        return self._card(query)

    def add_event(
        self,
        *,
        actor: str,
        action: str,
        reason: str,
        detail: str,
        batch_id: int | None = None,
        voucher_id: int | None = None,
    ) -> None:
        self._session.add(
            VoucherEvent(
                actor=actor,
                action=action,
                reason=reason,
                detail=detail,
                batch_id=batch_id,
                voucher_id=voucher_id,
            )
        )
        self._session.flush()


_IN_SERVICE = (LineState.ACTIVE.value, LineState.OUT_OF_DATA.value, LineState.EXPIRED.value)


def _utc(moment: datetime) -> datetime:
    """SQLite hands back naive times; they were stored as UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


class SqlRatingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def lines_with_unrated_usage(self) -> list[int]:
        rows = self._session.execute(
            select(Line.line_id)
            .join(UsageRecordModel, UsageRecordModel.imsi == Line.imsi)
            .outerjoin(UsageRating, UsageRating.usage_record_id == UsageRecordModel.id)
            .where(UsageRating.usage_record_id.is_(None))
            .distinct()
            .order_by(Line.line_id)
        )
        return list(rows.scalars())

    def lines_with_allowance(self) -> list[int]:
        has_bucket = exists().where(AllowanceBucket.line_id == Line.line_id)
        rows = self._session.execute(
            select(Line.line_id)
            .where(Line.state.in_(_IN_SERVICE), has_bucket)
            .order_by(Line.line_id)
        )
        return list(rows.scalars())

    def lock_line(self, line_id: int) -> RatedLine | None:
        # FOR UPDATE: a second run (or a purchase) waits here until this transaction ends, then
        # sees what this one stored. populate_existing: re-read the row after waiting.
        line = self._session.execute(
            select(Line)
            .where(Line.line_id == line_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if line is None:
            return None
        return RatedLine(
            line_id=line.line_id,
            imsi=line.imsi,
            state=LineState(line.state),
            plan=_plan_offer(line.plan),
            renewal_price_kobo=line.renewal_price_kobo,
        )

    def unrated_records(self, line: RatedLine, limit: int) -> list[UsageRecord]:
        rows = self._session.execute(
            select(UsageRecordModel)
            .outerjoin(UsageRating, UsageRating.usage_record_id == UsageRecordModel.id)
            .where(UsageRecordModel.imsi == line.imsi, UsageRating.usage_record_id.is_(None))
            .order_by(UsageRecordModel.period_start, UsageRecordModel.id)
            .limit(limit)
        )
        grant = self._session.get(WelcomeWindow, line.line_id)
        # Meter intervals may straddle the LTE attach. Do not lose the first interval
        # to a delayed report, or change the price/validity of unrelated paid buckets.
        if grant is not None and grant.started_at is None and line.state == LineState.ACTIVE:
            if not self._session.scalar(
                select(AllowanceBucket.bucket_id)
                .where(AllowanceBucket.line_id == line.line_id)
                .limit(1)
            ):
                return []
        first = _utc(grant.started_at) if grant and grant.started_at else None
        return [
            UsageRecord(
                record_id=str(row.id),
                period_start=first
                if first and _utc(row.period_start) < first < _utc(row.period_end)
                else _utc(row.period_start),
                bytes_up=row.bytes_up,
                bytes_down=row.bytes_down,
            )
            for row in rows.scalars()
        ]

    def renewal_terms(self, line_id: int) -> Renewal | None:
        row = self._session.execute(
            select(PlanRow.name, PlanRow.price_kobo, Line.renewal_version, Wallet.balance_kobo)
            .select_from(Line)
            .join(PlanRow, PlanRow.plan_id == Line.plan_id)
            .outerjoin(Wallet, Wallet.line_id == Line.line_id)
            .where(
                Line.line_id == line_id,
                PlanRow.state == "on_sale",
                PlanRow.price_kobo > 0,
                Line.renewal_price_kobo == PlanRow.price_kobo,
            )
        ).one_or_none()
        if row is None:
            return None
        return Renewal(row.name, row.price_kobo, row.renewal_version, row.balance_kobo or 0)

    def buckets(self, line_id: int, *, lock: bool = True) -> list[Bucket]:
        query = (
            select(AllowanceBucket)
            .where(AllowanceBucket.line_id == line_id)
            .order_by(AllowanceBucket.valid_to, AllowanceBucket.bucket_id)
        )
        rows = self._session.execute(query.with_for_update() if lock else query)
        return [
            Bucket(
                bucket_id=row.bucket_id,
                source_kind=row.source_kind,  # type: ignore[arg-type]  # validated by Bucket
                source_id=row.source_id,
                data_bytes_total=row.data_bytes_total,
                data_bytes_used=row.data_bytes_used,
                valid_from=_utc(row.valid_from),
                valid_to=_utc(row.valid_to),
            )
            for row in rows.scalars()
        ]

    def save_rating(self, line_id: int, result: RatingResult) -> None:
        for bucket in result.buckets:
            self._session.execute(
                update(AllowanceBucket)
                .where(AllowanceBucket.bucket_id == bucket.bucket_id)
                .values(data_bytes_used=bucket.data_bytes_used)
            )
        for rating in result.ratings:
            self._session.add(
                UsageRating(
                    usage_record_id=int(rating.record_id),
                    line_id=line_id,
                    deducted_bytes=rating.deducted_bytes,
                    uncovered_bytes=rating.uncovered_bytes,
                )
            )
        self._session.flush()


class SqlLineLookup:
    def __init__(self, session: Session) -> None:
        self._session = session

    def line_id_for_msisdn(self, msisdn: str) -> int | None:
        return self._session.scalar(
            select(Line.line_id).where(
                Line.msisdn == msisdn, Line.state != LineState.TERMINATED.value
            )
        )


class SqlCustomerSmsRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, *, line_id: int, kind: str, dedupe_key: str, text: str) -> None:
        exists = self._session.scalar(
            select(CustomerSms.sms_id).where(CustomerSms.dedupe_key == dedupe_key)
        )
        if exists is None:
            self._session.add(
                CustomerSms(line_id=line_id, kind=kind, dedupe_key=dedupe_key, text=text)
            )
            self._session.flush()

    def pending(self, limit: int, *, now: datetime, auto_renew: bool) -> list[PendingSms]:
        # An offline phone can return after STOP, a purchase or a top-up. Recheck the
        # original event without holding locks or consuming slots needed for other SMS.
        rating = SqlRatingRepository(self._session)
        reminders = {SmsKind.RENEW_LOW, SmsKind.RENEW_ENDING, SmsKind.RENEW_SHORT}
        ordinary = {
            SmsKind.DATA_LOW,
            SmsKind.PLAN_ENDING,
            SmsKind.DATA_FINISHED,
            SmsKind.PLAN_ENDED,
        }
        result: list[PendingSms] = []
        # Several notices may be waiting for the same offline line. Reuse the current
        # eligibility and allowance for this poll only. Never cache across sender passes.
        eligible: dict[int, Renewal | None] = {}
        alerts: dict[int, dict[str, str]] = {}
        after = 0
        while len(result) < limit:
            rows = self._session.execute(
                select(CustomerSms, Line)
                .join(Line, Line.line_id == CustomerSms.line_id)
                .where(
                    CustomerSms.sent_at.is_(None),
                    Line.state.in_(_IN_SERVICE),
                    CustomerSms.sms_id > after,
                )
                .order_by(CustomerSms.sms_id)
                .limit(limit)
            ).all()
            for sms, line in rows:
                after = sms.sms_id
                text = sms.text
                # Do not tell a returning customer that the replaced allowance just ended.
                if (
                    sms.kind in ordinary
                    and line.welcome is not None
                    and _utc(sms.created_at) < _utc(line.welcome.armed_at)
                ):
                    continue
                if sms.kind in reminders or (
                    sms.kind in ordinary and line.renewal_price_kobo is not None
                ):
                    if line.line_id not in eligible:
                        eligible[line.line_id] = (
                            rating.renewal_terms(line.line_id)
                            if auto_renew and line.renewal_price_kobo is not None
                            else None
                        )
                    renewal = eligible[line.line_id]
                    if sms.kind in ordinary:
                        if renewal is not None:
                            continue
                    elif renewal is None:
                        continue
                    else:
                        if line.line_id not in alerts:
                            due = renewal_warnings(
                                line.line_id,
                                LineState(line.state),
                                rating.buckets(line.line_id, lock=False),
                                now,
                                renewal,
                            )
                            alerts[line.line_id] = {w.dedupe_key: w.text for w in due}
                        if sms.dedupe_key not in alerts[line.line_id]:
                            continue
                        text = alerts[line.line_id][sms.dedupe_key]
                result.append(PendingSms(sms.sms_id, sms.line_id, line.msisdn, sms.kind, text))
                if len(result) == limit:
                    break
            if len(rows) < limit:
                break
        return result

    def mark_sent(self, sms_id: int, at: datetime) -> datetime | None:
        row = self._session.get(CustomerSms, sms_id, with_for_update=True)
        if row is None:
            return None
        if row.sent_at is None:
            row.sent_at = at
            self._session.flush()
        return _utc(row.sent_at)


def _stored_payment(row: Payment) -> StoredPayment:
    return StoredPayment(
        payment_id=row.payment_id,
        public_id=row.public_id,
        line_id=row.line_id,
        provider=row.provider,
        provider_ref=row.provider_ref,
        amount_kobo=row.amount_kobo,
        status=row.status,
        checkout_url=row.checkout_url,
        lte_order=row.lte_order,
        created_at=_utc(row.created_at),
    )


class SqlPaymentRepository:
    def __init__(self, session: Session, provider: str | None = None) -> None:
        self._session = session
        self._provider = provider

    def save_order(self, payment_id: int, order: dict[str, object]) -> None:
        self._session.execute(
            update(Payment).where(Payment.payment_id == payment_id).values(lte_order=order)
        )

    def add(
        self,
        *,
        public_id: str,
        line_id: int,
        provider: str,
        provider_ref: str,
        idempotency_key: str,
        amount_kobo: int,
    ) -> StoredPayment:
        row = Payment(
            public_id=public_id,
            line_id=line_id,
            provider=provider,
            provider_ref=provider_ref,
            idempotency_key=idempotency_key,
            amount_kobo=amount_kobo,
            status="pending",
        )
        try:
            # A savepoint: if the key is already used, only this insert is undone.
            with self._session.begin_nested():
                self._session.add(row)
                self._session.flush()
        except IntegrityError as exc:
            if self.by_idempotency_key(idempotency_key) is None:
                raise  # some other rule failed: do not call it a retry
            raise DuplicateKey from exc
        self._session.refresh(row)  # the database's created_at
        return _stored_payment(row)

    def _one(self, *conditions: object, lock: bool = False) -> StoredPayment | None:
        statement = select(Payment).where(*conditions)  # type: ignore[arg-type]
        if lock:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        row = self._session.execute(statement).scalar_one_or_none()
        return None if row is None else _stored_payment(row)

    def by_idempotency_key(self, key: str) -> StoredPayment | None:
        return self._one(Payment.idempotency_key == key)

    def by_public_id(self, public_id: str) -> StoredPayment | None:
        return self._one(Payment.public_id == public_id)

    def by_reference(self, provider_ref: str, *, lock: bool = False) -> StoredPayment | None:
        return self._one(Payment.provider_ref == provider_ref, lock=lock)

    def set_checkout(self, payment_id: int, url: str) -> None:
        self._session.execute(
            update(Payment).where(Payment.payment_id == payment_id).values(checkout_url=url)
        )

    def mark_succeeded(self, payment_id: int, provider_txn_id: str | None, at: datetime) -> None:
        self._session.execute(
            update(Payment)
            .where(Payment.payment_id == payment_id)
            .values(status="succeeded", provider_txn_id=provider_txn_id, credited_at=at)
        )

    def mark_failed(self, payment_id: int, provider_txn_id: str | None) -> None:
        self._session.execute(
            update(Payment)
            .where(Payment.payment_id == payment_id, Payment.status == "pending")
            .values(status="failed", provider_txn_id=provider_txn_id)
        )

    def pending_references(self, older_than: datetime, limit: int) -> list[str]:
        rows = self._session.execute(
            select(Payment.provider_ref)
            .where(Payment.status == "pending", Payment.created_at < older_than)
            .where(Payment.provider == self._provider if self._provider else true())
            .order_by(Payment.created_at)
            .limit(limit)
        )
        return list(rows.scalars())


def _plan_offer(plan: PlanRow) -> Plan:
    return Plan(
        plan_id=plan.plan_id,
        name=plan.name,
        price_kobo=plan.price_kobo,
        validity_days=plan.validity_days,
        data_bytes=plan.data_bytes,
        speed_ul_mbps=plan.speed_ul_mbps,
        speed_dl_mbps=plan.speed_dl_mbps,
        channels=tuple(c for c in plan.channels.split(",") if c),
        on_exhaustion=OnExhaustion(plan.on_exhaustion),
        slow_ul_mbps=plan.slow_ul_mbps,
        slow_dl_mbps=plan.slow_dl_mbps,
    )


class SqlPurchaseRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def lock_line(self, line_id: int) -> RatedLine | None:
        # The same lock the rating job takes: a purchase and a rating run for one line take turns.
        line = self._session.execute(
            select(Line)
            .where(Line.line_id == line_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if line is None:
            return None
        return RatedLine(
            line_id=line.line_id,
            imsi=line.imsi,
            state=LineState(line.state),
            plan=_plan_offer(line.plan),
            renewal_price_kobo=line.renewal_price_kobo,
        )

    def get_offer(self, kind: OfferKind, offer_id: int) -> Plan | BundleOffer | None:
        if kind is OfferKind.PLAN:
            # Keep the sale terms stable until the line change and debit commit.
            plan = self._session.get(
                PlanRow, offer_id, with_for_update={"read": True}, populate_existing=True
            )
            if plan is None or plan.state != "on_sale":
                return None
            return _plan_offer(plan)
        bundle = self._session.get(
            BundleRow, offer_id, with_for_update={"read": True}, populate_existing=True
        )
        if bundle is None or bundle.state != "on_sale":
            return None
        return _bundle_offer(bundle)

    def buckets(self, line_id: int) -> list[Bucket]:
        return SqlRatingRepository(self._session).buckets(line_id)

    def held_kobo(self, line_id: int, now: datetime) -> int:
        return SqlPrepaidRepository(self._session).held_kobo(line_id, now)

    def receipt_offer(self, entry_id: int) -> tuple[OfferKind, int] | None:
        row = self._session.execute(
            select(AllowanceBucket.source_kind, AllowanceBucket.source_id)
            .join(AllowanceReceipt, AllowanceReceipt.bucket_id == AllowanceBucket.bucket_id)
            .where(AllowanceReceipt.entry_id == entry_id)
        ).one_or_none()
        return None if row is None else (OfferKind(row[0]), row[1])

    def defer_welcome(self, line_id: int, plan: Plan, entry_id: int, now: datetime) -> None:
        self._session.add(
            WelcomeWindow(
                line_id=line_id,
                plan_id=plan.plan_id,
                entry_id=entry_id,
                armed_at=now,
                offer_name=plan.name,
                data_bytes=plan.data_bytes,
                validity_days=plan.validity_days,
            )
        )
        self._session.flush()

    def confirm_attach(self, imsi: str, at: datetime) -> None:
        # Lock in the same order as purchases and rating. Never trust a line number, price
        # or duration from the observer. Replays and events from a previous owner are inert.
        line = self._session.scalar(
            select(Line)
            .join(WelcomeWindow, WelcomeWindow.line_id == Line.line_id)
            .where(
                Line.imsi == imsi,
                Line.state.in_(_IN_SERVICE),
                WelcomeWindow.armed_at <= at,
                WelcomeWindow.started_at.is_(None),
            )
            .with_for_update(of=Line)
            .execution_options(populate_existing=True)
        )
        if line is None:
            return
        grant = self._session.get(
            WelcomeWindow, line.line_id, with_for_update=True, populate_existing=True
        )
        if grant is None or grant.started_at is not None or at < _utc(grant.armed_at):
            return
        row = AllowanceBucket(
            line_id=line.line_id,
            source_kind="plan",
            source_id=grant.plan_id,
            data_bytes_total=grant.data_bytes,
            data_bytes_used=0,
            valid_from=at,
            valid_to=at + timedelta(days=grant.validity_days),
        )
        self._session.add(row)
        self._session.flush()
        if grant.entry_id is not None:
            self._session.add(
                AllowanceReceipt(
                    entry_id=grant.entry_id, bucket_id=row.bucket_id, offer_name=grant.offer_name
                )
            )
        grant.bucket_id = row.bucket_id
        grant.started_at = at
        # Expired SIMs are already provisioned (ADR 0016). Only release the data gate.
        if line.state == LineState.EXPIRED.value:
            validate_transition(LineState.EXPIRED, LineState.ACTIVE)
            self._session.add(
                LineAudit(
                    line_id=line.line_id,
                    from_state=line.state,
                    to_state=LineState.ACTIVE.value,
                    actor="system:welcome",
                    reason="Welcome data started on network connection",
                )
            )
            line.state = LineState.ACTIVE.value
        self._session.flush()

    def add_bucket(self, line_id: int, bucket: Bucket, *, entry_id: int, offer_name: str) -> int:
        row = self._insert_bucket(line_id, bucket)
        self._session.add(
            AllowanceReceipt(entry_id=entry_id, bucket_id=row.bucket_id, offer_name=offer_name)
        )
        self._session.flush()
        return row.bucket_id

    def _insert_bucket(self, line_id: int, bucket: Bucket) -> AllowanceBucket:
        # A separate usable allowance lifts the pre-attach data hold without starting
        # the welcome clock. This historical flag has no financial effect.
        waiting = self._session.get(WelcomeWindow, line_id)
        if waiting is not None and waiting.started_at is None:
            waiting.paid_before_attach = True
        row = AllowanceBucket(
            line_id=line_id,
            source_kind=bucket.source_kind.value,
            source_id=bucket.source_id,
            data_bytes_total=bucket.data_bytes_total,
            data_bytes_used=bucket.data_bytes_used,
            valid_from=bucket.valid_from,
            valid_to=bucket.valid_to,
        )
        self._session.add(row)
        self._session.flush()
        return row


class SqlGrantRepository(SqlPurchaseRepository):
    def lock_bundle(self, bundle_id: int) -> BundleOffer | None:
        bundle = self._session.get(BundleRow, bundle_id, with_for_update={"read": True})
        return _bundle_offer(bundle) if bundle and bundle.state == "on_sale" else None

    def find_grant(self, key: str) -> Grant | None:
        prior = self._session.get(ComplimentaryGrant, key)
        if prior is None:
            return None
        row = self._session.get_one(AllowanceBucket, prior.bucket_id)
        request = GrantRequest(
            prior.staff_id,
            row.line_id,
            row.source_id,
            prior.offer_name,
            row.data_bytes_total,
            (_utc(row.valid_to) - _utc(row.valid_from)).days,
            GrantReason(prior.reason),
        )
        return Grant(request, row.bucket_id, _utc(row.valid_to))

    def issue(self, key: str, request: GrantRequest, bucket: Bucket) -> int:
        line = self._session.get_one(Line, request.line_id)
        row = self._insert_bucket(request.line_id, bucket)
        self._session.add(
            ComplimentaryGrant(
                request_key=key,
                staff_id=request.staff_id,
                bucket_id=row.bucket_id,
                offer_name=request.name,
                reason=request.reason.value,
            )
        )
        # Cross-line races on the same key must roll back the whole transaction.
        try:
            self._session.flush()
        except IntegrityError as exc:
            if "complimentary_grant.request_key" in str(exc.orig) or getattr(
                getattr(exc.orig, "diag", None), "constraint_name", None
            ) in ("pk_complimentary_grant", "complimentary_grant_pkey"):
                raise GrantConflict() from None
            raise
        sms = complimentary_sms(
            bucket_id=row.bucket_id,
            offer_name=request.name,
            data_bytes=row.data_bytes_total,
            valid_to=bucket.valid_to,
        )
        SqlCustomerSmsRepository(self._session).add(
            line_id=line.line_id, kind=sms.kind.value, dedupe_key=sms.dedupe_key, text=sms.text
        )
        reason = request.reason.value.replace("_", " ")
        self._session.add(
            LineAudit(
                line_id=line.line_id,
                from_state=line.state,
                to_state=line.state,
                actor=f"staff:{request.staff_id}",
                reason=(
                    f"Complimentary data · {request.name} · {reason} · "
                    f"expires {bucket.valid_to:%Y-%m-%d %H:%M UTC} · #{row.bucket_id}"
                ),
            )
        )
        self._session.flush()
        return row.bucket_id


def _bundle_offer(bundle: BundleRow) -> BundleOffer:
    return BundleOffer(
        bundle_id=bundle.bundle_id,
        name=bundle.name,
        price_kobo=bundle.price_kobo,
        validity_days=bundle.validity_days,
        data_bytes=bundle.data_bytes,
        channels=tuple(c for c in bundle.channels.split(",") if c),
    )


class SqlBundleCatalog:
    def __init__(self, session: Session) -> None:
        self._session = session

    def bundles_on_sale(self) -> list[BundleOffer]:
        rows = self._session.scalars(
            select(BundleRow).where(BundleRow.state == "on_sale").order_by(BundleRow.bundle_id)
        )
        return [_bundle_offer(row) for row in rows]


class SqlMoneyReadRepository:
    """Read-only views for RatelDesk: wallets, the ledger and a line's usage."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def line_imsi(self, line_id: int) -> str | None:
        return self._session.scalar(select(Line.imsi).where(Line.line_id == line_id))

    def line_allowance(
        self, line_id: int, *, active_at: datetime | None = None
    ) -> list[AllowanceRow]:
        name = case(
            (AllowanceBucket.source_kind == "plan", PlanRow.name),
            else_=BundleRow.name,
        )
        # For phone balances use the name at sale, with the catalogue for older grants.
        display_name = (
            func.coalesce(AllowanceReceipt.offer_name, ComplimentaryGrant.offer_name, name)
            if active_at is not None
            else func.coalesce(ComplimentaryGrant.offer_name, name)
        )
        query = (
            select(AllowanceBucket, display_name)
            .outerjoin(
                ComplimentaryGrant, ComplimentaryGrant.bucket_id == AllowanceBucket.bucket_id
            )
            .outerjoin(
                PlanRow,
                and_(
                    AllowanceBucket.source_kind == "plan",
                    PlanRow.plan_id == AllowanceBucket.source_id,
                ),
            )
            .outerjoin(
                BundleRow,
                and_(
                    AllowanceBucket.source_kind == "bundle",
                    BundleRow.bundle_id == AllowanceBucket.source_id,
                ),
            )
            .where(AllowanceBucket.line_id == line_id)
            .order_by(AllowanceBucket.valid_to, AllowanceBucket.bucket_id)
        )
        if active_at is not None:
            query = query.outerjoin(
                AllowanceReceipt, AllowanceReceipt.bucket_id == AllowanceBucket.bucket_id
            ).where(
                AllowanceBucket.valid_from <= active_at,
                AllowanceBucket.valid_to > active_at,
                AllowanceBucket.data_bytes_used < AllowanceBucket.data_bytes_total,
            )
        rows = self._session.execute(query)
        return [
            AllowanceRow(
                bucket=Bucket(
                    bucket_id=row.bucket_id,
                    source_kind=SourceKind(row.source_kind),
                    source_id=row.source_id,
                    data_bytes_total=row.data_bytes_total,
                    data_bytes_used=row.data_bytes_used,
                    valid_from=_utc(row.valid_from),
                    valid_to=_utc(row.valid_to),
                ),
                name=label,
            )
            for row, label in rows.all()
        ]

    def line_msisdn(self, line_id: int) -> str | None:
        return self._session.scalar(select(Line.msisdn).where(Line.line_id == line_id))

    def line_calls(
        self,
        msisdn: str,
        *,
        start: datetime,
        end: datetime,
        before: tuple[datetime, str] | None,
        limit: int,
        prefixes: tuple[str, ...],
    ) -> list[LineCallRow]:
        statement = select(CallRecordModel, _network(prefixes), _wrong_number(prefixes)).where(
            or_(CallRecordModel.from_msisdn == msisdn, CallRecordModel.to_msisdn == msisdn),
            CallRecordModel.started_at >= start,
            CallRecordModel.started_at <= end,
        )
        if before is not None:
            when, call_id = before
            statement = statement.where(
                or_(
                    CallRecordModel.started_at < when,
                    and_(CallRecordModel.started_at == when, CallRecordModel.call_id < call_id),
                )
            )
        rows = self._session.execute(
            statement.order_by(
                CallRecordModel.started_at.desc(), CallRecordModel.call_id.desc()
            ).limit(limit)
        )
        return [
            LineCallRow(
                call_id=r.call_id,
                from_msisdn=r.caller,
                to_msisdn=r.to_msisdn,
                started_at=_utc(r.started_at),
                answered_at=None if r.answered_at is None else _utc(r.answered_at),
                ended_at=_utc(r.ended_at),
                end_reason=r.end_reason,
                network=_named(network),
                wrong_number=None if wrong is None else WrongNumber(wrong),
            )
            for r, network, wrong in rows
        ]

    def receipts(
        self,
        line_id: int,
        *,
        kind: str,
        start: datetime | None,
        end: datetime | None,
        search: str,
        before: int | None,
        limit: int,
    ) -> list[ReceiptRow]:
        # Compute running balances across the entire line before any date, kind or
        # cursor filter. Calls, SMS and corrections still change the airtime shown.
        e = LedgerEntry
        history = (
            select(
                e.entry_id,
                e.reference,
                e.kind,
                e.created_at,
                e.amount_kobo,
                func.sum(e.amount_kobo).over(order_by=e.entry_id).label("running"),
            )
            .where(e.line_id == line_id)
            .subquery()
        )
        h = history.c
        tax = aliased(LedgerEntry)
        b = AllowanceBucket
        r = AllowanceReceipt
        renewal = and_(h.kind == "purchase", h.reference.startswith("auto-renew-"))
        channel = case(
            (h.kind == "welcome", "First activation"),
            (and_(h.kind == "top_up", h.reference.startswith("voucher-")), "Voucher"),
            (and_(h.kind == "top_up", h.reference.startswith("payment-")), "Online payment"),
            (h.kind == "top_up", "Recharge"),
            (renewal, "Automatic renewal"),
            (h.reference.startswith("ussd:"), "USSD"),
            (h.reference.startswith("sms:"), "SMS"),
            (h.reference.startswith("desk:"), "RatelDesk"),
            (h.reference.startswith("manual:"), "Manual"),
            else_="Unknown",
        )
        stmt = (
            select(
                h.entry_id,
                h.kind,
                h.created_at,
                h.amount_kobo,
                h.running,
                tax.amount_kobo.label("tax"),
                channel.label("channel"),
                func.coalesce(r.offer_name, WelcomeWindow.offer_name).label("offer_name"),
                case((WelcomeWindow.line_id.is_not(None), "plan"), else_=b.source_kind).label(
                    "source_kind"
                ),
                func.coalesce(b.data_bytes_total, WelcomeWindow.data_bytes).label(
                    "data_bytes_total"
                ),
                b.data_bytes_used,
                b.valid_from,
                b.valid_to,
            )
            .select_from(history)
            .outerjoin(
                tax,
                and_(
                    h.kind == "purchase",
                    tax.line_id == line_id,
                    tax.kind == "vat",
                    tax.reference == h.reference,
                ),
            )
            .outerjoin(
                WelcomeWindow,
                and_(WelcomeWindow.entry_id == h.entry_id, WelcomeWindow.line_id == line_id),
            )
            .outerjoin(r, r.entry_id == h.entry_id)
            .outerjoin(b, and_(b.bucket_id == r.bucket_id, b.line_id == line_id))
            .where(h.kind.in_(("top_up", "purchase", "welcome")))
        )
        if kind == "renewal":
            stmt = stmt.where(renewal)
        elif kind != "all":
            stmt = stmt.where(h.kind == kind)
        if before is not None:
            stmt = stmt.where(h.entry_id < before)
        if start is not None:
            stmt = stmt.where(h.created_at >= start)
        if end is not None:
            stmt = stmt.where(h.created_at < end)
        if search:
            # Search only values the agent sees, never the private idempotency reference.
            ref = literal("RD-") + cast(h.entry_id, String)
            name = case(
                (h.kind == "welcome", "SIM welcome package"),
                (h.kind == "top_up", "Airtime recharge"),
                else_=func.coalesce(r.offer_name, "Plan or bundle"),
            )
            stmt = stmt.where(
                or_(*(field.icontains(search, autoescape=True) for field in (name, channel, ref)))
            )
        rows = self._session.execute(stmt.order_by(h.entry_id.desc()).limit(limit))
        return [
            ReceiptRow(
                entry_id=row.entry_id,
                kind=row.kind,
                channel=row.channel,
                created_at=_utc(row.created_at),
                amount_kobo=row.amount_kobo + (row.tax or 0),
                vat_kobo=-(row.tax or 0),
                balance_after_kobo=int(row.running) + (row.tax or 0),
                offer_name=row.offer_name if row.source_kind is not None else None,
                source_kind=row.source_kind,
                data_bytes=row.data_bytes_total,
                used_bytes=row.data_bytes_used,
                valid_from=_utc_or_none(row.valid_from),
                valid_to=_utc_or_none(row.valid_to),
            )
            for row in rows
        ]

    def wallet_figures(self, line_id: int) -> tuple[int, int]:
        balance = self._session.scalar(select(Wallet.balance_kobo).where(Wallet.line_id == line_id))
        total = self._session.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0)).where(
                LedgerEntry.line_id == line_id
            )
        )
        return int(balance or 0), int(total or 0)

    def ledger_page(
        self, *, line_id: int | None, kind: str | None, offset: int, limit: int
    ) -> tuple[list[LedgerRow], int]:
        conditions = []
        if line_id is not None:
            conditions.append(LedgerEntry.line_id == line_id)
        if kind:
            conditions.append(LedgerEntry.kind == kind)
        total = self._session.scalar(
            select(func.count()).select_from(LedgerEntry).where(*conditions)
        )
        rows = self._session.execute(
            select(LedgerEntry, Line.msisdn)
            .join(Line, Line.line_id == LedgerEntry.line_id)
            .where(*conditions)
            .order_by(LedgerEntry.entry_id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        return (
            [
                LedgerRow(
                    entry_id=e.entry_id,
                    line_id=e.line_id,
                    msisdn=msisdn,
                    amount_kobo=e.amount_kobo,
                    kind=e.kind,
                    reference=e.reference,
                    created_at=_utc(e.created_at),
                )
                for e, msisdn in rows
            ],
            int(total or 0),
        )

    def ledger_kind_counts(self, line_id: int | None) -> dict[str, int]:
        statement = select(LedgerEntry.kind, func.count()).group_by(LedgerEntry.kind)
        if line_id is not None:
            statement = statement.where(LedgerEntry.line_id == line_id)
        return {kind: int(n) for kind, n in self._session.execute(statement)}

    def wallet_totals(self) -> tuple[int, int]:
        total, holding = self._session.execute(
            select(
                func.coalesce(func.sum(Wallet.balance_kobo), 0),
                func.count(case((Wallet.balance_kobo > 0, 1))),
            )
        ).one()
        return int(total), int(holding)

    def moved_between(self, start: datetime, end: datetime) -> MoneyMoved:
        money_in, money_out, entries = self._session.execute(
            select(
                func.coalesce(
                    func.sum(
                        case(
                            (
                                and_(
                                    LedgerEntry.amount_kobo > 0,
                                    LedgerEntry.kind != EntryKind.WELCOME.value,
                                ),
                                LedgerEntry.amount_kobo,
                            ),
                            else_=0,
                        )
                    ),
                    0,
                ),
                func.coalesce(
                    func.sum(
                        case((LedgerEntry.amount_kobo < 0, -LedgerEntry.amount_kobo), else_=0)
                    ),
                    0,
                ),
                func.count(),
            ).where(LedgerEntry.created_at >= start, LedgerEntry.created_at < end)
        ).one()
        return MoneyMoved(int(money_in), int(money_out), int(entries))

    def topped_up_between(self, start: datetime, end: datetime) -> int:
        return int(
            self._session.scalar(
                select(func.coalesce(func.sum(LedgerEntry.amount_kobo), 0)).where(
                    LedgerEntry.kind == EntryKind.TOP_UP.value,
                    LedgerEntry.created_at >= start,
                    LedgerEntry.created_at < end,
                )
            )
            or 0
        )

    def line_usage(
        self,
        imsi: str,
        *,
        start: datetime,
        end: datetime,
        before: datetime | None,
        limit: int,
    ) -> list[LineUsageRow]:
        rated = exists().where(UsageRating.usage_record_id == UsageRecordModel.id)
        statement = select(UsageRecordModel, rated).where(
            UsageRecordModel.imsi == imsi,
            UsageRecordModel.period_start >= start,
            UsageRecordModel.period_start <= end,
        )
        if before is not None:
            statement = statement.where(UsageRecordModel.period_start < before)
        rows = self._session.execute(
            statement.order_by(UsageRecordModel.period_start.desc()).limit(limit)
        ).all()
        return [
            LineUsageRow(
                period_start=_utc(r.period_start),
                period_end=_utc(r.period_end),
                bytes_up=r.bytes_up,
                bytes_down=r.bytes_down,
                rated=bool(is_rated),
            )
            for r, is_rated in rows
        ]


class SqlPaidPlanCheck:
    """Answers BSS: lines' question "has this line paid for data?" from the allowance buckets."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def has_paid_allowance(self, line_id: int, now: datetime) -> bool:
        return bool(
            self._session.scalar(
                select(
                    exists().where(
                        AllowanceBucket.line_id == line_id,
                        AllowanceBucket.data_bytes_used < AllowanceBucket.data_bytes_total,
                        AllowanceBucket.valid_to > now,
                    )
                )
            )
        )


# The catalogue and call charging (docs/catalogue.md).

ON_SALE = "on_sale"
RETIRED = "retired"


def _utc_or_none(moment: datetime | None) -> datetime | None:
    return None if moment is None else _utc(moment)


def _event(row: VoiceTariffEvent) -> TariffEvent:
    return TariffEvent(
        row.revision,
        type_cast(Action, row.action),
        row.onnet,
        row.offnet,
        row.effective_at,
        row.approval_ref,
        row.actor,
        row.reason,
        row.recorded_at,
    )


class SqlCatalogueRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def tariff_history(self, limit: int) -> list[TariffEvent]:
        rows = self._session.scalars(
            select(VoiceTariffEvent).order_by(VoiceTariffEvent.revision.desc()).limit(limit)
        )
        return [_event(row) for row in rows]

    def tariff_at(self, at: int) -> TariffEvent | None:
        # Only the last event may be withdrawn, and only before it takes effect.
        # A withdrawal therefore always targets the immediately preceding revision.
        event = VoiceTariffEvent
        following = aliased(event)
        withdrawn = exists().where(
            following.revision == event.revision + 1, following.action == "withdraw"
        )
        row = self._session.scalar(
            select(event)
            .where(event.action == "approve", event.effective_at <= at, ~withdrawn)
            .order_by(event.effective_at.desc(), event.revision.desc())
            .limit(1)
        )
        return _event(row) if row else None

    def append_tariff(self, event: TariffEvent) -> None:
        # A unique revision serialises competing editors even on the first ever change.
        dialect = postgresql if self._session.get_bind().dialect.name == "postgresql" else sqlite
        insert = dialect.insert(VoiceTariffEvent).values(**asdict(event))
        result = self._session.scalar(
            insert.on_conflict_do_nothing(index_elements=["revision"]).returning(
                VoiceTariffEvent.revision
            )
        )
        if result is None:
            raise RevisionConflict

    def offers(self) -> list[OfferView]:
        plans = self._session.scalars(select(PlanRow).order_by(PlanRow.plan_id))
        bundles = self._session.scalars(select(BundleRow).order_by(BundleRow.bundle_id))
        result = [
            OfferView(
                kind=OfferKind.PLAN,
                offer_id=p.plan_id,
                name=p.name,
                price_kobo=p.price_kobo,
                data_bytes=p.data_bytes,
                validity_days=p.validity_days,
                channels=channels_to_list(p.channels),
                state=p.state,
                speed_dl_mbps=p.speed_dl_mbps,
                speed_ul_mbps=p.speed_ul_mbps,
                on_exhaustion=p.on_exhaustion,
                slow_dl_mbps=p.slow_dl_mbps,
                slow_ul_mbps=p.slow_ul_mbps,
            )
            for p in plans
        ]
        result += [
            OfferView(
                kind=OfferKind.BUNDLE,
                offer_id=b.bundle_id,
                name=b.name,
                price_kobo=b.price_kobo,
                data_bytes=b.data_bytes,
                validity_days=b.validity_days,
                channels=channels_to_list(b.channels),
                state=b.state,
            )
            for b in bundles
        ]
        return result

    def add_offer(self, offer: NewOffer) -> int:
        if offer.kind is OfferKind.PLAN:
            if offer.speed_dl_mbps is None or offer.speed_ul_mbps is None:
                raise ValueError("a plan needs its speeds")
            if offer.on_exhaustion is None:
                raise ValueError("a plan needs on_exhaustion")
            plan = PlanRow(
                name=offer.name,
                price_kobo=offer.price_kobo,
                validity_days=offer.validity_days,
                data_bytes=offer.data_bytes,
                speed_ul_mbps=offer.speed_ul_mbps,
                speed_dl_mbps=offer.speed_dl_mbps,
                slow_ul_mbps=offer.slow_ul_mbps,
                slow_dl_mbps=offer.slow_dl_mbps,
                channels=offer.channels,
                on_exhaustion=offer.on_exhaustion,
                state=ON_SALE,
            )
            self._session.add(plan)
            self._session.flush()
            return plan.plan_id
        bundle = BundleRow(
            name=offer.name,
            price_kobo=offer.price_kobo,
            validity_days=offer.validity_days,
            data_bytes=offer.data_bytes,
            channels=offer.channels,
            state=ON_SALE,
        )
        self._session.add(bundle)
        self._session.flush()
        return bundle.bundle_id

    def lock_offer_state(self, kind: OfferKind, offer_id: int) -> str | None:
        row = self._row(kind, offer_id, lock=True)
        return None if row is None else row.state

    def retire(self, kind: OfferKind, offer_id: int) -> None:
        row = self._row(kind, offer_id, lock=False)
        if row is not None:
            row.state = RETIRED
            self._session.flush()

    def _row(self, kind: OfferKind, offer_id: int, *, lock: bool) -> PlanRow | BundleRow | None:
        if kind is OfferKind.PLAN:
            plans = select(PlanRow).where(PlanRow.plan_id == offer_id)
            return self._session.execute(
                plans.with_for_update() if lock else plans
            ).scalar_one_or_none()
        bundles = select(BundleRow).where(BundleRow.bundle_id == offer_id)
        return self._session.execute(
            bundles.with_for_update() if lock else bundles
        ).scalar_one_or_none()

    def settings(self) -> CatalogueSettings | None:
        row = self._session.get(CatalogueSetting, 1)
        if row is None:
            return None
        return CatalogueSettings(
            airtime_min_kobo=row.airtime_min_kobo,
            card_min_kobo=row.card_min_kobo,
            card_max_kobo=row.card_max_kobo,
            airtime_presets_kobo=tuple(int(p) for p in row.airtime_presets.split(",") if p.strip()),
            voice_onnet_kobo_per_min=row.voice_onnet_kobo_per_min,
            voice_offnet_kobo_per_min=row.voice_offnet_kobo_per_min,
            sms_onnet_kobo=row.sms_onnet_kobo,
            voucher_values_kobo=tuple(int(v) for v in row.voucher_values.split(",") if v.strip()),
        )

    def save_settings(self, settings: CatalogueSettings) -> None:
        row = self._session.get(CatalogueSetting, 1)
        if row is None:
            row = CatalogueSetting(id=1)
            self._session.add(row)
        row.airtime_min_kobo = settings.airtime_min_kobo
        row.card_min_kobo = settings.card_min_kobo
        row.card_max_kobo = settings.card_max_kobo
        row.airtime_presets = ",".join(str(p) for p in settings.airtime_presets_kobo)
        row.voice_onnet_kobo_per_min = settings.voice_onnet_kobo_per_min
        row.voice_offnet_kobo_per_min = settings.voice_offnet_kobo_per_min
        row.sms_onnet_kobo = settings.sms_onnet_kobo
        row.voucher_values = ",".join(str(v) for v in settings.voucher_values_kobo)
        self._session.flush()

    def audit_for_key(self, idempotency_key: str) -> AuditRow | None:
        row = self._session.scalar(
            select(CatalogueAudit).where(CatalogueAudit.idempotency_key == idempotency_key)
        )
        return None if row is None else _audit(row)

    def add_audit(
        self,
        *,
        actor: str,
        action: str,
        offer_kind: str | None,
        offer_id: int | None,
        idempotency_key: str | None,
        reason: str,
        detail: str,
    ) -> int:
        row = CatalogueAudit(
            actor=actor,
            action=action,
            offer_kind=offer_kind,
            offer_id=offer_id,
            idempotency_key=idempotency_key,
            reason=reason,
            detail=detail[:500],
        )
        self._session.add(row)
        self._session.flush()
        return row.id

    def audit_page(self, limit: int, before_id: int | None) -> list[AuditRow]:
        statement = select(CatalogueAudit)
        if before_id is not None:
            statement = statement.where(CatalogueAudit.id < before_id)
        rows = self._session.scalars(statement.order_by(CatalogueAudit.id.desc()).limit(limit))
        return [_audit(r) for r in rows]


def _audit(row: CatalogueAudit) -> AuditRow:
    return AuditRow(
        audit_id=row.id,
        actor=row.actor,
        action=row.action,
        offer_kind=row.offer_kind,
        offer_id=row.offer_id,
        reason=row.reason,
        detail=row.detail,
        created_at=_utc_or_none(row.created_at),
    )


class SqlCallChargeRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def uncharged_calls(self, limit: int) -> list[CallToCharge]:
        charged = exists().where(CallCharge.call_record_id == CallRecordModel.id)
        rows = self._session.scalars(
            select(CallRecordModel).where(~charged).order_by(CallRecordModel.id).limit(limit)
        )
        return [
            CallToCharge(
                record_id=r.id,
                call_id=r.call_id,
                from_msisdn=r.from_msisdn,
                to_msisdn=r.to_msisdn,
                started_at=_utc(r.started_at),
                answered_at=_utc_or_none(r.answered_at),
                ended_at=_utc(r.ended_at),
            )
            for r in rows
        ]

    def lock_line_for_msisdn(self, msisdn: str) -> int | None:
        return self._session.scalar(
            select(Line.line_id)
            .where(Line.msisdn == msisdn, Line.state != LineState.TERMINATED.value)
            .with_for_update()
        )

    def is_ratel_number(self, msisdn: str) -> bool:
        found = self._session.scalar(
            select(Line.line_id).where(
                Line.msisdn == msisdn, Line.state != LineState.TERMINATED.value
            )
        )
        return found is not None

    def save_charge(
        self,
        *,
        record_id: int,
        line_id: int | None,
        seconds: int,
        on_net: bool,
        rate_kobo_per_min: int,
        charged_kobo: int,
        uncovered_kobo: int,
    ) -> None:
        self._session.add(
            CallCharge(
                call_record_id=record_id,
                line_id=line_id,
                seconds=seconds,
                on_net=on_net,
                rate_kobo_per_min=rate_kobo_per_min,
                charged_kobo=charged_kobo,
                uncovered_kobo=uncovered_kobo,
            )
        )
        self._session.flush()

    def reserved_price(self, call_id: str, line_id: int) -> tuple[int, bool | None] | None:
        row = self._session.execute(
            select(CallReservation.rate_kobo_per_min, CallReservation.on_net).where(
                CallReservation.call_id == call_id, CallReservation.line_id == line_id
            )
        ).first()
        return (row[0], row[1]) if row else None

    def settle_reservation(self, call_id: str) -> None:
        self._session.execute(
            update(CallReservation)
            .where(CallReservation.call_id == call_id, CallReservation.state != "settled")
            .values(state="settled")
        )


class SqlPrepaidRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def lock_line(self, msisdn: str) -> PrepaidLine | None:
        row = self._session.execute(
            select(Line.line_id, Line.state)
            .where(Line.msisdn == msisdn, Line.state != LineState.TERMINATED.value)
            .with_for_update()
        ).first()
        return None if row is None else PrepaidLine(line_id=row.line_id, state=LineState(row.state))

    def is_ratel_number(self, msisdn: str) -> bool:
        found = self._session.scalar(
            select(Line.line_id).where(
                Line.msisdn == msisdn, Line.state != LineState.TERMINATED.value
            )
        )
        return found is not None

    def held_kobo(self, line_id: int, now: datetime) -> int:
        held = self._session.scalar(
            select(func.coalesce(func.sum(CallReservation.reserved_kobo), 0)).where(
                CallReservation.line_id == line_id,
                CallReservation.state.in_(("open", "ended")),
                CallReservation.expires_at > now,
            )
        )
        return int(held or 0)

    def reservation(self, call_id: str) -> ReservationView | None:
        row = self._session.scalar(
            select(CallReservation).where(CallReservation.call_id == call_id).with_for_update()
        )
        if row is None:
            return None
        return ReservationView(
            call_id=row.call_id,
            line_id=row.line_id,
            rate_kobo_per_min=row.rate_kobo_per_min,
            max_seconds=row.max_seconds,
            reserved_kobo=row.reserved_kobo,
            state=row.state,
        )

    def add_reservation(
        self,
        *,
        call_id: str,
        line_id: int,
        rate_kobo_per_min: int,
        on_net: bool,
        max_seconds: int,
        reserved_kobo: int,
        expires_at: datetime,
    ) -> None:
        self._session.add(
            CallReservation(
                call_id=call_id,
                line_id=line_id,
                rate_kobo_per_min=rate_kobo_per_min,
                on_net=on_net,
                max_seconds=max_seconds,
                reserved_kobo=reserved_kobo,
                state="open",
                expires_at=expires_at,
            )
        )
        self._session.flush()

    def end_reservation(self, call_id: str, used_seconds: int, reserved_kobo: int) -> None:
        self._session.execute(
            update(CallReservation)
            .where(CallReservation.call_id == call_id, CallReservation.state == "open")
            .values(state="ended", used_seconds=used_seconds, reserved_kobo=reserved_kobo)
        )

    def sms_charge(self, message_id: str) -> SmsChargeView | None:
        row = self._session.scalar(select(SmsCharge).where(SmsCharge.message_id == message_id))
        return None if row is None else SmsChargeView(row.outcome, row.charged_kobo)

    def add_sms_charge(
        self, *, message_id: str, line_id: int | None, outcome: str, charged_kobo: int
    ) -> None:
        self._session.add(
            SmsCharge(
                message_id=message_id,
                line_id=line_id,
                outcome=outcome,
                charged_kobo=charged_kobo,
            )
        )
        self._session.flush()


_AuditModel = (
    type[DeskAudit]
    | type[CustomerAudit]
    | type[LineAudit]
    | type[CatalogueAudit]
    | type[VoucherEvent]
)
_AUDIT_MODELS: dict[AuditArea, _AuditModel] = {
    AuditArea.STAFF: DeskAudit,
    AuditArea.STOCK: DeskAudit,
    AuditArea.REPORT: DeskAudit,
    AuditArea.CUSTOMER: CustomerAudit,
    AuditArea.LINE: LineAudit,
    AuditArea.CATALOGUE: CatalogueAudit,
    AuditArea.VOUCHER: VoucherEvent,
}


class SqlAuditLogRepository:
    """The audit log (ADR 0020): the histories of every module, read by time. Writes nothing."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def staff(self) -> list[tuple[int, str, str]]:
        rows = self._session.execute(select(StaffUser.staff_id, StaffUser.email, StaffUser.name))
        return [(staff_id, email, name) for staff_id, email, name in rows]

    def rows(
        self, area: AuditArea, wanted: AuditFilter, before: AuditPlace | None, limit: int
    ) -> list[AuditLogRow]:
        model = _AUDIT_MODELS[area]
        row_id = model.event_id if model is VoucherEvent else model.id  # type: ignore[union-attr]
        at = model.created_at
        where: list[ColumnElement[bool]] = []
        if model is DeskAudit:
            where.append(DeskAudit.area == area.value)
        if wanted.actors is not None:
            where.append(model.actor.in_(wanted.actors))
        if wanted.actor_kind is not None:
            where.append(_made_by(model, wanted.actor_kind))
        if wanted.start is not None:
            where.append(at >= wanted.start)
        if wanted.end is not None:
            where.append(at < wanted.end)
        if before is not None:
            if before.below_id is None:
                where.append(at < before.at)
            elif before.below_id == 0:
                where.append(at <= before.at)
            else:
                where.append(or_(at < before.at, and_(at == before.at, row_id < before.below_id)))
        found = self._session.scalars(
            select(model).where(*where).order_by(at.desc(), row_id.desc()).limit(limit)
        )
        return [_audit_log_row(area, row) for row in found]  # type: ignore[arg-type]


def _made_by(model: _AuditModel, kind: ActorKind) -> ColumnElement[bool]:
    """The same rule as domain/audit_log.py actor_kind, in SQL."""
    customer = model.actor.startswith(CUSTOMER_PREFIX)
    staff = and_(~customer, or_(model.actor.startswith(STAFF_PREFIX), model.actor.contains("@")))
    if kind is ActorKind.CUSTOMER:
        return customer
    return staff if kind is ActorKind.STAFF else and_(~customer, ~staff)


def _audit_log_row(
    area: AuditArea,
    row: DeskAudit | CustomerAudit | LineAudit | CatalogueAudit | VoucherEvent,
) -> AuditLogRow:
    row_id = row.event_id if isinstance(row, VoucherEvent) else row.id
    action, detail = "", ""
    target: tuple[str, int | None] = (area.value, None)
    if isinstance(row, DeskAudit):
        action, detail = row.action, row.detail
        target = (area.value, row.staff_id)
    elif isinstance(row, CustomerAudit):
        action, target = row.action, ("customer", row.customer_id)
    elif isinstance(row, LineAudit):
        # A plan change, a renewal and interconnect are recorded with the state unchanged.
        moved = row.from_state != row.to_state
        action = "state_changed" if moved else "line_changed"
        detail = f"{row.from_state} to {row.to_state}" if moved else ""
        target = ("line", row.line_id)
    elif isinstance(row, CatalogueAudit):
        action, detail = row.action, row.detail
        target = (row.offer_kind or "settings", row.offer_id)
    else:
        action, detail = row.action, row.detail
        target = (
            ("voucher", row.voucher_id)
            if row.voucher_id is not None
            else ("voucher_batch", row.batch_id)
        )
    at = row.created_at if row.created_at.tzinfo else row.created_at.replace(tzinfo=UTC)
    return AuditLogRow(row_id, area, at, action, row.actor, *target, row.reason, detail)


class SqlCallHealthRepository:
    """The NOC's Calls page (ADR 0021). Counts in the database and writes nothing."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def counts(self, window: Window, end: datetime, prefixes: tuple[str, ...]) -> list[CallCount]:
        r = CallRecordModel
        since = _seconds_since(window.start, r.started_at)
        # Whole numbers on purpose: the remainder is taken away first, so no division rounds.
        step = int(window.step.total_seconds())
        inner = (
            select(
                (since - since % step).label("offset_seconds"),
                _call_type(prefixes).label("call_type"),
                _network(prefixes).label("network"),
                r.end_reason,
                r.sip_code,
            )
            .where(r.started_at >= window.start, r.started_at <= end)
            .subquery()
        )
        c = inner.c
        keys = (c.offset_seconds, c.call_type, c.end_reason, c.sip_code, c.network)
        rows = self._session.execute(select(*keys, func.count()).group_by(*keys))
        return [
            CallCount(int(offset) // step, CallType(kind), reason, code, calls, _named(network))
            for offset, kind, reason, code, network, calls in rows
        ]

    def calls(
        self,
        wanted: CallSearch,
        prefixes: tuple[str, ...],
        before: tuple[datetime, str] | None,
        limit: int,
    ) -> list[NetworkCallRow]:
        r = CallRecordModel
        kind = _call_type(prefixes)
        network = _network(prefixes)
        query = select(r, kind, network, _wrong_number(prefixes)).where(
            r.started_at >= wanted.start, r.started_at <= wanted.end
        )
        if wanted.end_reasons:
            query = query.where(r.end_reason.in_(wanted.end_reasons))
        if wanted.call_type is not None:
            query = query.where(kind == wanted.call_type.value)
        if wanted.network is not None:
            query = query.where(network == wanted.network.value)
        if wanted.number is not None:
            query = query.where(or_(r.caller == wanted.number, r.to_msisdn == wanted.number))
        elif wanted.number_end is not None:
            query = query.where(
                or_(
                    r.caller.endswith(wanted.number_end, autoescape=True),
                    r.to_msisdn.endswith(wanted.number_end, autoescape=True),
                )
            )
        if before is not None:
            when, call_id = before
            query = query.where(
                or_(r.started_at < when, and_(r.started_at == when, r.call_id < call_id))
            )
        rows = self._session.execute(
            query.order_by(r.started_at.desc(), r.call_id.desc()).limit(limit)
        )
        return [
            NetworkCallRow(
                call_id=c.call_id,
                from_msisdn=c.caller,
                to_msisdn=c.to_msisdn,
                type=CallType(found),
                started_at=_utc(c.started_at),
                answered_at=None if c.answered_at is None else _utc(c.answered_at),
                ended_at=_utc(c.ended_at),
                end_reason=c.end_reason,
                sip_code=c.sip_code,
                network=_named(other),
                wrong_number=None if wrong is None else WrongNumber(wrong),
            )
            for c, found, other, wrong in rows
        ]

    def live_received(self) -> datetime | None:
        at = self._session.scalar(select(LiveCallReportModel.received_at))
        return None if at is None else _utc(at)

    def live_calls(self, prefixes: tuple[str, ...]) -> list[LiveCallRow]:
        c = LiveCallModel
        rows = self._session.execute(
            select(c, _call_type(prefixes, c), _network(prefixes, c))
            .where(_not_ended())
            .order_by(c.answered_at.desc(), c.call_id.desc())
        )
        return [
            LiveCallRow(
                call_id=call.call_id,
                from_msisdn=call.caller,
                to_msisdn=call.to_msisdn,
                type=CallType(found),
                started_at=_utc(call.started_at),
                answered_at=_utc(call.answered_at),
                network=_named(other),
            )
            for call, found, other in rows
        ]

    def most_at_once(
        self, window: Window, end: datetime, prefixes: tuple[str, ...], *, with_live: bool
    ) -> MostAtOnce:
        """Counts up at each answer and down at each hang-up, in time order, in the database."""
        r, live = CallRecordModel, LiveCallModel
        step = int(window.step.total_seconds())
        talks = [
            select(
                _call_type(prefixes).label("call_type"),
                _seconds_since(window.start, r.answered_at).label("began"),
                _seconds_since(window.start, r.ended_at).label("ended"),
            ).where(
                r.started_at >= window.start - LONGEST_CALL,
                r.answered_at <= end,
                r.ended_at > window.start,
                r.ended_at > r.answered_at,
            )
        ]
        if with_live:
            talks.append(
                select(
                    _call_type(prefixes, live),
                    _seconds_since(window.start, live.answered_at),
                    cast(null(), BigInteger),
                ).where(live.answered_at <= end, _not_ended())
            )
        talk = union_all(*talks).cte("talk")
        # Already talking when the period began: counted from its first second.
        began = case((talk.c.began < 0, 0), else_=talk.c.began)
        last = int(end.timestamp()) - int(window.start.timestamp())
        event = union_all(
            select(
                began.label("at"), talk.c.call_type.label("call_type"), literal(1).label("change")
            ),
            select(talk.c.ended, talk.c.call_type, literal(-1)).where(talk.c.ended <= last),
            # Nothing changes at a bar's edge, but the calls going on then belong to that bar too.
            *(
                select(literal(n * step, BigInteger), cast(null(), String), literal(0))
                for n in range(window.bars)
            ),
        ).cte("event")
        # At the same second hang-ups come first: one call after another is not two at once.
        order = (event.c.at, event.c.change)
        running = select(
            (event.c.at - event.c.at % step).label("offset_seconds"),
            event.c.call_type,
            func.sum(event.c.change).over(order_by=order).label("going"),
            func.sum(event.c.change)
            .over(partition_by=event.c.call_type, order_by=order)
            .label("going_of_type"),
        ).subquery()
        keys = (running.c.offset_seconds, running.c.call_type)
        rows = self._session.execute(
            select(*keys, func.max(running.c.going), func.max(running.c.going_of_type)).group_by(
                *keys
            )
        )
        bars = [0] * window.bars
        by_type = dict.fromkeys(CallType, 0)
        for offset, kind, going, going_of_type in rows:
            bar = int(offset) // step
            bars[bar] = max(bars[bar], int(going))
            if kind is not None:
                by_type[CallType(kind)] = max(by_type[CallType(kind)], int(going_of_type))
        return MostAtOnce(tuple(bars), by_type)

    def last_received(self) -> datetime | None:
        r = CallRecordModel
        at = self._session.scalar(select(r.created_at).order_by(r.id.desc()).limit(1))
        return None if at is None else _utc(at)


def _seconds_since(start: datetime, at: InstrumentedAttribute[Any]) -> ColumnElement[int]:
    return cast(func.extract("epoch", at), BigInteger) - int(start.timestamp())


def _not_ended() -> ColumnElement[bool]:
    """A live call whose finished record has not arrived since the voice VM listed it."""
    return ~exists().where(CallRecordModel.call_id == LiveCallModel.call_id)


def _ours(number: InstrumentedAttribute[str], prefixes: tuple[str, ...]) -> ColumnElement[bool]:
    """In our ranges, or a live line's."""
    lines = select(Line.msisdn).where(
        Line.msisdn.is_not(None), Line.state != LineState.TERMINATED.value
    )
    return or_(*(number.startswith(p, autoescape=True) for p in prefixes), number.in_(lines))


def _wrong_number(prefixes: tuple[str, ...]) -> ColumnElement[str | None]:
    """What one of our customers got wrong in the number they dialled (WRONG_FORMS). Null for every
    other call. An answered call, or one a carrier was offered, was not a wrong number, however
    its digits look. Calls from before the route was kept have only their digits to go by."""
    r = CallRecordModel
    return case(
        (or_(r.end_reason == "completed", r.route.is_not(None)), None),
        # A whole number is never one. Most calls stop here: the patterns below are slow.
        (and_(func.length(r.to_msisdn) == 13, r.to_msisdn.startswith("234")), None),
        *(
            (and_(r.to_msisdn.regexp_match(form), _ours(r.from_msisdn, prefixes)), wrong.value)
            for wrong, form in WRONG_FORMS.items()
        ),
        else_=None,
    )


def _call_type(
    prefixes: tuple[str, ...],
    call: type[CallRecordModel] | type[LiveCallModel] = CallRecordModel,
) -> ColumnElement[str]:
    """Which networks a call joined, from its two numbers."""
    caller, callee = _ours(call.from_msisdn, prefixes), _ours(call.to_msisdn, prefixes)
    # First, as a number of ours with a digit missing is still in our range. A live call was
    # answered, so it is never one.
    wrong = (
        [(_wrong_number(prefixes).is_not(None), CallType.WRONG_NUMBER.value)]
        if call is CallRecordModel
        else []
    )
    return case(
        *wrong,
        (and_(caller, callee), CallType.ON_NET.value),
        (callee, CallType.INCOMING.value),
        # Shorter than a phone number: a short code such as 112 or 555, not another network.
        (and_(caller, func.length(call.to_msisdn) >= 7), CallType.OUTGOING.value),
        else_=CallType.OTHER.value,
    )


def _network(
    prefixes: tuple[str, ...],
    call: type[CallRecordModel] | type[LiveCallModel] = CallRecordModel,
) -> ColumnElement[str | None]:
    """The network the other side's number was given to (domain/networks.py). Null when a call
    joined no other network: both numbers are ours, it went to a short code, or a wrong number."""

    def given_to(number: InstrumentedAttribute[str]) -> ColumnElement[str]:
        # The agent writes every whole Nigerian number as 234 and ten digits.
        named = case(
            *(
                (func.substr(number, 1, 3 + size).in_(starts), network.value)
                for network, size, starts in _STARTS
            ),
            else_=Network.UNKNOWN.value,
        )
        return case(
            (and_(func.length(number) == 13, number.startswith("234")), named),
            (or_(number.startswith("+234"), number.startswith("00234")), Network.UNKNOWN.value),
            (or_(number.startswith("+"), number.startswith("00")), Network.INTERNATIONAL.value),
            else_=Network.UNKNOWN.value,
        )

    return case(
        (_call_type(prefixes, call) == CallType.OUTGOING.value, given_to(call.to_msisdn)),
        (_call_type(prefixes, call) == CallType.INCOMING.value, given_to(call.caller)),
        else_=None,
    )


# PREFIXES in the stored form, those of one length together: (network, length, beginnings).
_STARTS = [
    (network, size, [f"234{p}" for p in prefixes if len(p) == size])
    for network, prefixes in PREFIXES.items()
    for size in sorted({len(p) for p in prefixes})
]


def _named(network: str | None) -> Network | None:
    return None if network is None else Network(network)


class SqlCallRecordsRepository:
    """The Call records page (ADR 0023). Reads, and writes only the audit line of an export."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def page(
        self,
        wanted: CallRecordSearch,
        prefixes: tuple[str, ...],
        before: tuple[datetime, str] | None,
        limit: int,
    ) -> list[CallLine]:
        r = CallRecordModel
        query = _call_lines(prefixes).where(*_wanted_calls(wanted, prefixes))
        if before is not None:
            when, call_id = before
            query = query.where(
                or_(r.started_at < when, and_(r.started_at == when, r.call_id < call_id))
            )
        rows = self._session.execute(
            query.order_by(r.started_at.desc(), r.call_id.desc()).limit(limit)
        )
        return [_call_line(*row) for row in rows]

    def by_route(self, wanted: CallRecordSearch, prefixes: tuple[str, ...]) -> list[RouteCount]:
        r, rating = CallRecordModel, CallRating
        answered = case((r.end_reason == "completed", 1), else_=0)
        # The rated seconds when there are any; until the job has rated a call, its own times.
        talk = func.coalesce(
            rating.seconds,
            case((r.answered_at.is_not(None), _epoch(r.ended_at) - _epoch(r.answered_at)), else_=0),
        )
        rows = self._session.execute(
            select(
                r.route,
                func.count(),
                func.sum(answered),
                func.sum(talk),
                func.sum(func.coalesce(rating.rated_kobo, 0)),
                func.sum(case((rating.call_record_id.is_(None), 1), else_=0)),
            )
            .select_from(r)
            .outerjoin(rating, rating.call_record_id == r.id)
            .where(*_wanted_calls(wanted, prefixes))
            .group_by(r.route)
        )
        return [
            RouteCount(route, int(calls), int(answered), int(seconds), int(rated), int(unrated))
            for route, calls, answered, seconds, rated, unrated in rows
        ]

    def not_answered(
        self, wanted: CallRecordSearch, prefixes: tuple[str, ...]
    ) -> list[RouteOutcome]:
        r = CallRecordModel
        keys = (r.route, r.route_attempts, r.end_reason, r.sip_code)
        rows = self._session.execute(
            select(*keys, func.count())
            .where(*_wanted_calls(wanted, prefixes), r.end_reason != "completed")
            .group_by(*keys)
        )
        return [RouteOutcome(*row) for row in rows]

    def count(self, wanted: CallRecordSearch, prefixes: tuple[str, ...]) -> int:
        found = self._session.scalar(
            select(func.count())
            .select_from(CallRecordModel)
            .where(*_wanted_calls(wanted, prefixes))
        )
        return int(found or 0)

    def each(
        self, wanted: CallRecordSearch, prefixes: tuple[str, ...], batch: int
    ) -> Iterator[CallLine]:
        r = CallRecordModel
        query = _call_lines(prefixes).where(*_wanted_calls(wanted, prefixes))
        after: tuple[datetime, str] | None = None
        while True:
            step = query
            if after is not None:
                when, call_id = after
                step = step.where(
                    or_(r.started_at > when, and_(r.started_at == when, r.call_id > call_id))
                )
            rows = self._session.execute(step.order_by(r.started_at, r.call_id).limit(batch)).all()
            for row in rows:
                yield _call_line(*row)
            if len(rows) < batch:
                return
            after = (rows[-1][0].started_at, rows[-1][0].call_id)

    def record_export(self, *, actor: str, reason: str, detail: str) -> None:
        self._session.add(
            DeskAudit(
                area=AuditArea.REPORT.value,
                action="call_records_exported",
                actor=actor,
                staff_id=None,
                reason=reason,
                detail=detail,
            )
        )
        self._session.flush()


class SqlCallRatingRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def unrated_calls(self, limit: int) -> list[CallToRate]:
        rated = exists().where(CallRating.call_record_id == CallRecordModel.id)
        rows = self._session.scalars(
            select(CallRecordModel).where(~rated).order_by(CallRecordModel.id).limit(limit)
        )
        return [
            CallToRate(
                record_id=r.id,
                from_msisdn=r.from_msisdn,
                to_msisdn=r.to_msisdn,
                started_at=_utc(r.started_at),
                answered_at=_utc_or_none(r.answered_at),
                ended_at=_utc(r.ended_at),
            )
            for r in rows
        ]

    def is_ratel_number(self, msisdn: str) -> bool:
        found = self._session.scalar(
            select(Line.line_id).where(
                Line.msisdn == msisdn, Line.state != LineState.TERMINATED.value
            )
        )
        return found is not None

    def first_tariff(self) -> TariffEvent | None:
        event = VoiceTariffEvent
        following = aliased(event)
        withdrawn = exists().where(
            following.revision == event.revision + 1, following.action == "withdraw"
        )
        row = self._session.scalar(
            select(event)
            .where(event.action == "approve", event.effective_at.is_not(None), ~withdrawn)
            .order_by(event.effective_at, event.revision)
            .limit(1)
        )
        return _event(row) if row else None

    def save_rating(self, record_id: int, rated: Rated) -> None:
        self._session.add(
            CallRating(
                call_record_id=record_id,
                seconds=rated.seconds,
                rate_kobo_per_min=rated.rate_kobo_per_min,
                rated_kobo=rated.rated_kobo,
                tariff_revision=rated.tariff_revision,
            )
        )
        self._session.flush()


class SqlCallRouteRepository:
    """Names the carrier of calls made before the route was kept (ADR 0023)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def without_route(
        self, start: datetime, end: datetime, prefixes: tuple[str, ...]
    ) -> RouteBackfill:
        r = CallRecordModel
        rows = self._session.execute(
            select(r.end_reason, func.count())
            .where(*_old_outgoing(start, end, prefixes))
            .group_by(r.end_reason)
        )
        return RouteBackfill({reason: int(calls) for reason, calls in rows})

    def name_route(
        self, start: datetime, end: datetime, prefixes: tuple[str, ...], route: str
    ) -> int:
        r = CallRecordModel
        ids = select(r.id).where(*_old_outgoing(start, end, prefixes)).scalar_subquery()
        changed = self._session.execute(
            update(r)
            .where(r.id.in_(ids))
            .values(route_attempts=route, route=route)
            .execution_options(synchronize_session=False)
        )
        return int(type_cast(Any, changed).rowcount or 0)


def _epoch(at: InstrumentedAttribute[Any]) -> ColumnElement[int]:
    return cast(func.extract("epoch", at), BigInteger)


def _old_outgoing(
    start: datetime, end: datetime, prefixes: tuple[str, ...]
) -> list[ColumnElement[bool]]:
    """What the S-CSCF hands to the trunk gateway: from one of ours to a whole Nigerian number of
    another network. A misdialled number never left the IMS, so it names no carrier."""
    r = CallRecordModel
    return [
        r.started_at >= start,
        r.started_at < end,
        r.route.is_(None),
        _call_type(prefixes) == CallType.OUTGOING.value,
        func.length(r.to_msisdn) == 13,
        r.to_msisdn.startswith("234", autoescape=True),
    ]


def _wanted_calls(wanted: CallRecordSearch, prefixes: tuple[str, ...]) -> list[ColumnElement[bool]]:
    r = CallRecordModel
    where: list[ColumnElement[bool]] = [r.started_at >= wanted.start, r.started_at < wanted.end]
    if wanted.end_reasons:
        where.append(r.end_reason.in_(wanted.end_reasons))
    if wanted.call_type is not None:
        where.append(_call_type(prefixes) == wanted.call_type.value)
    if wanted.network is not None:
        where.append(_network(prefixes) == wanted.network.value)
    if wanted.no_route:
        where.append(r.route.is_(None))
    elif wanted.route is not None:
        where.append(r.route == wanted.route)
    if wanted.number is not None:
        where.append(or_(r.caller == wanted.number, r.to_msisdn == wanted.number))
    elif wanted.number_end is not None:
        where.append(
            or_(
                r.caller.endswith(wanted.number_end, autoescape=True),
                r.to_msisdn.endswith(wanted.number_end, autoescape=True),
            )
        )
    elif wanted.number_start is not None:
        where.append(
            or_(
                r.caller.startswith(wanted.number_start, autoescape=True),
                r.to_msisdn.startswith(wanted.number_start, autoescape=True),
            )
        )
    return where


def _call_lines(prefixes: tuple[str, ...]) -> Any:
    """Each call with its type, its rating and the money taken for it, where there is any."""
    r, rating, charge = CallRecordModel, CallRating, CallCharge
    return (
        select(
            r,
            _call_type(prefixes),
            _network(prefixes),
            _wrong_number(prefixes),
            rating.seconds,
            rating.rate_kobo_per_min,
            rating.rated_kobo,
            rating.tariff_revision,
            charge.charged_kobo,
        )
        .select_from(r)
        .outerjoin(rating, rating.call_record_id == r.id)
        .outerjoin(charge, charge.call_record_id == r.id)
    )


def _call_line(
    c: CallRecordModel,
    kind: str,
    network: str | None,
    wrong: str | None,
    seconds: int | None,
    rate: int | None,
    rated: int | None,
    revision: int | None,
    charged: int | None,
) -> CallLine:
    answered = _utc_or_none(c.answered_at)
    ended = _utc(c.ended_at)
    return CallLine(
        call_id=c.call_id,
        from_msisdn=c.caller,
        to_msisdn=c.to_msisdn,
        type=CallType(kind),
        started_at=_utc(c.started_at),
        answered_at=answered,
        ended_at=ended,
        end_reason=c.end_reason,
        sip_code=c.sip_code,
        route=c.route,
        route_attempts=c.route_attempts,
        seconds=answered_seconds(answered, ended) if seconds is None else seconds,
        rate_kobo_per_min=rate,
        rated_kobo=rated,
        tariff_revision=revision,
        charged_kobo=charged,
        network=_named(network),
        wrong_number=None if wrong is None else WrongNumber(wrong),
    )
