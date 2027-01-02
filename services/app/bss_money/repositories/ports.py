"""What the money services need from storage, as an interface. No database code here.

The SQL implementation is in sql.py; tests use the in-memory fake in tests/app/bss_money/fakes.py.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.bss_lines.domain.state_machine import LineState
from app.bss_lines.repositories.desk_ports import DeskReadRepository
from app.bss_money.domain.allowance import Bucket
from app.bss_money.domain.audit_log import ActorKind, AuditArea
from app.bss_money.domain.call_health import (
    CallCount,
    CallType,
    MostAtOnce,
    Window,
    WrongNumber,
)
from app.bss_money.domain.call_records import CallLine, Rated
from app.bss_money.domain.catalogue import CatalogueSettings
from app.bss_money.domain.complimentary import Grant, GrantRequest
from app.bss_money.domain.data_warnings import Renewal
from app.bss_money.domain.entries import Posting
from app.bss_money.domain.networks import Network
from app.bss_money.domain.plans import Bundle, Plan
from app.bss_money.domain.purchase import OfferKind
from app.bss_money.domain.rating import RatingResult, UsageRecord
from app.bss_money.domain.voice_tariffs import TariffEvent
from app.bss_money.domain.vouchers import VoucherState
from app.bss_money.domain.wallets import WalletMismatch


class DuplicateEntry(Exception):
    """An entry with this (line, kind, reference) already exists. Nothing was changed."""


class BalanceOutOfRange(Exception):
    """The wallet balance would not fit the column. Nothing was changed."""


@dataclass(frozen=True)
class StoredEntry:
    entry_id: int
    line_id: int
    amount_kobo: int
    kind: str
    reference: str
    created_at: datetime | None


class LedgerRepository(Protocol):
    def append(self, posting: Posting) -> tuple[StoredEntry, int]:
        """Append the entry and move the line's wallet by its amount, all or nothing.

        Creates the wallet on a line's first posting. Returns the stored entry and the new
        balance. Raises `DuplicateEntry` if (line, kind, reference) was already posted, and
        `BalanceOutOfRange` if the balance would not fit; in both cases nothing is kept and the
        caller's transaction stays usable.
        """
        ...

    def find(self, line_id: int, kind: str, reference: str) -> StoredEntry | None: ...

    def balance(self, line_id: int) -> int | None:
        """The wallet's balance, or None if the line has no wallet."""
        ...

    def mismatches(self) -> list[WalletMismatch]:
        """Every wallet whose balance is not the sum of its entries."""
        ...


@dataclass(frozen=True)
class RatedLine:
    """What the rating job needs to know about one line."""

    line_id: int
    imsi: str
    state: LineState
    plan: Plan
    renewal_price_kobo: int | None = None


class RatingRepository(Protocol):
    """Storage for the rating job. Works inside the caller's transaction and never commits."""

    def lines_with_unrated_usage(self) -> list[int]:
        """Lines that own a usage record nobody has rated yet, lowest id first."""
        ...

    def lines_with_allowance(self) -> list[int]:
        """Active, out-of-data or expired lines that hold at least one bucket, lowest id first."""
        ...

    def lock_line(self, line_id: int) -> RatedLine | None:
        """Take the line for this transaction; another run waits here until this one ends.

        None if there is no such line.
        """
        ...

    def unrated_records(self, line: RatedLine, limit: int) -> list[UsageRecord]:
        """The line's oldest unrated usage records, at most `limit`."""
        ...

    def buckets(self, line_id: int) -> list[Bucket]: ...

    def renewal_terms(self, line_id: int) -> Renewal | None: ...

    def save_rating(self, line_id: int, result: RatingResult) -> None:
        """Store the new bucket totals and mark every rated record, all or nothing."""
        ...


@dataclass(frozen=True)
class StoredVoucher:
    """A card as the redemption needs it. The card number is not carried: callers have it."""

    voucher_id: int
    pin_hash: str
    face_value_kobo: int
    state: VoucherState
    expires_at: datetime | None
    used_by_line_id: int | None


@dataclass(frozen=True)
class NewVoucher:
    card_number: str
    pin_hash: str
    face_value_kobo: int
    batch: str
    expires_at: datetime | None
    pin_lookup: str | None = None  # set for a PIN typed alone (ADR 0015)


class VoucherNotRedeemable(Exception):
    """The card was not `on_sale` when it was marked used. Nothing was changed."""


class VoucherRepository(Protocol):
    """Storage for prepaid cards. Works inside the caller's transaction and never commits."""

    def add_all(self, vouchers: Sequence[NewVoucher]) -> list[int]:
        """Store new cards in the `requested` state; return their ids in the same order."""
        ...

    def lock_card(self, card_number: str) -> StoredVoucher | None:
        """Serialise everything done with this card number until the transaction ends.

        Takes the lock even when no card has the number, so that guessing at numbers that exist
        and numbers that do not behave alike. Returns the card, or None if there is none.
        """
        ...

    def failed_attempts_since(self, card_number: str, since: datetime) -> int: ...

    def record_failed_attempt(self, card_number: str, at: datetime) -> None: ...

    # A PIN typed alone (ADR 0015): the limit is per phone number, and the card is found by the
    # PIN's lookup value.
    def lock_msisdn(self, msisdn: str) -> None:
        """Serialise every PIN-alone attempt from this phone number until the transaction ends."""
        ...

    def lock_card_by_lookup(self, pin_lookup: str) -> StoredVoucher | None: ...

    def pin_failures_since(self, msisdn: str, since: datetime) -> int: ...

    def record_pin_failure(self, msisdn: str, at: datetime) -> None: ...

    def mark_used(self, voucher_id: int, line_id: int, at: datetime) -> None:
        """Move the card from `on_sale` to `used`. Raises `VoucherNotRedeemable` if it is not."""
        ...

    def state_of(self, voucher_id: int) -> VoucherState | None: ...

    def batch_cards(self, batch: str) -> list[tuple[int, VoucherState]]:
        """Every card of the batch with its state, lowest id first."""
        ...

    def set_state(self, voucher_id: int, state: VoucherState) -> None: ...


class LineLookup(Protocol):
    def line_id_for_msisdn(self, msisdn: str) -> int | None:
        """The line that has this phone number, or None. A terminated line does not count."""
        ...


@dataclass(frozen=True)
class PendingSms:
    sms_id: int
    line_id: int
    msisdn: str
    kind: str
    text: str


class CustomerSmsRepository(Protocol):
    """SMS to customers, sent from 555 by the voice VM (`customer_sms`, docs/customer-sms.md)."""

    def add(self, *, line_id: int, kind: str, dedupe_key: str, text: str) -> None:
        """Queue one, once per `dedupe_key`: a second add with the same key changes nothing."""
        ...

    def pending(self, limit: int, *, now: datetime, auto_renew: bool) -> list[PendingSms]:
        """Unsent SMS of lines in service (active, out of data, expired), oldest first."""
        ...

    def mark_sent(self, sms_id: int, at: datetime) -> datetime | None:
        """Record it sent (the first time only) and return when; None if there is no such SMS."""
        ...


@dataclass(frozen=True)
class WarningRepositories:
    """The rating job's warning step (services/rating_job.py): one line and the SMS queue."""

    rating: RatingRepository
    sms: CustomerSmsRepository


@dataclass(frozen=True)
class BatchView:
    """A voucher batch as RatelDesk shows it (domain/voucher_batches.py)."""

    batch_id: int
    name: str
    face_value_kobo: int
    card_count: int
    state: str
    requested_by: str
    requested_at: datetime | None
    approved_by: str | None
    printed_by: str | None
    printed_at: datetime | None
    cards_used: int


@dataclass(frozen=True)
class CardView:
    """One card as staff may see it: never its PIN or PIN hash."""

    voucher_id: int
    card_number: str
    batch: str
    face_value_kobo: int
    state: VoucherState
    used_by_msisdn: str | None
    used_at: datetime | None


class VoucherAdminRepository(Protocol):
    """Voucher batches and cards as staff manage them. Inside the caller's transaction."""

    def batches(self, limit: int) -> list[BatchView]:
        """Newest first."""
        ...

    def batch(self, batch_id: int, *, lock: bool = False) -> BatchView | None: ...

    def batch_for_key(self, idempotency_key: str) -> BatchView | None: ...

    def add_batch(
        self, *, face_value_kobo: int, card_count: int, requested_by: str, idempotency_key: str
    ) -> BatchView:
        """A new batch in `requested`, named from its id (V-00007)."""
        ...

    def set_batch(
        self,
        batch_id: int,
        *,
        state: str,
        approved_by: str | None = None,
        printed_by: str | None = None,
        printed_at: datetime | None = None,
    ) -> None:
        """Move the batch; the who and when given are recorded, the others left as they are."""
        ...

    def add_cards(self, cards: Sequence[NewVoucher], state: VoucherState) -> list[int]: ...

    def cards_of(self, batch: str) -> list[tuple[int, VoucherState]]:
        """Every card of the batch with its state, lowest id first."""
        ...

    def set_card_states(self, voucher_ids: Sequence[int], state: VoucherState) -> None: ...

    def card(self, card_number: str) -> CardView | None: ...

    def card_by_id(self, voucher_id: int, *, lock: bool = False) -> CardView | None: ...

    def add_event(
        self,
        *,
        actor: str,
        action: str,
        reason: str,
        detail: str,
        batch_id: int | None = None,
        voucher_id: int | None = None,
    ) -> None: ...


@dataclass(frozen=True)
class VoucherAdminRepositories:
    admin: VoucherAdminRepository
    vouchers: VoucherRepository  # for the failed redemption attempts
    catalogue: CatalogueRepository


VoucherAdminScope = Callable[[], AbstractContextManager[VoucherAdminRepositories]]
"""Opens one transaction and yields the repositories on it: commit on exit, rollback on error."""


@dataclass(frozen=True)
class RedemptionRepositories:
    """Everything one redemption touches, all on the same transaction."""

    vouchers: VoucherRepository
    ledger: LedgerRepository
    lines: LineLookup
    sms: CustomerSmsRepository  # the top-up SMS, queued with the credit (domain/money_sms.py)


RedemptionScope = Callable[[], AbstractContextManager[RedemptionRepositories]]
"""Opens one transaction and yields the repositories on it: commit on exit, rollback on error."""


@dataclass(frozen=True)
class StoredPayment:
    payment_id: int
    public_id: str
    line_id: int
    provider: str
    provider_ref: str
    amount_kobo: int
    status: str
    checkout_url: str | None
    created_at: datetime
    lte_order: dict[str, object] | None = None


class DuplicateKey(Exception):
    """A payment with this Idempotency-Key already exists (a retry that raced the first call)."""


class PaymentRepository(Protocol):
    """Storage for gateway payments. Works in the caller's transaction and never commits."""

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
        """Store a new `pending` payment. Raises `DuplicateKey` if the key is already used."""
        ...

    def by_idempotency_key(self, key: str) -> StoredPayment | None: ...

    def by_public_id(self, public_id: str) -> StoredPayment | None: ...

    def by_reference(self, provider_ref: str, *, lock: bool = False) -> StoredPayment | None:
        """The payment for this provider reference. `lock` holds it until the transaction ends."""
        ...

    def set_checkout(self, payment_id: int, url: str) -> None: ...

    def mark_succeeded(
        self, payment_id: int, provider_txn_id: str | None, at: datetime
    ) -> None: ...

    def mark_failed(self, payment_id: int, provider_txn_id: str | None) -> None: ...

    def pending_references(self, older_than: datetime, limit: int) -> list[str]:
        """References of payments still pending that were started before `older_than`."""
        ...


@dataclass(frozen=True)
class PaymentRepositories:
    """Everything one payment step touches, all on the same transaction."""

    payments: PaymentRepository
    ledger: LedgerRepository
    lines: LineLookup
    sms: CustomerSmsRepository  # the top-up SMS, queued with the credit (domain/money_sms.py)
    purchase: PurchaseRepositories | None = None
    save_order: Callable[[int, dict[str, object]], None] | None = None
    vat_rate_bps: int = 750
    after_sale: Callable[[int, datetime], bool] | None = None


PaymentScope = Callable[[], AbstractContextManager[PaymentRepositories]]
"""Opens one transaction and yields the repositories on it: commit on exit, rollback on error."""


class GrantRepository(Protocol):
    def lock_line(self, line_id: int) -> RatedLine | None: ...
    def find_grant(self, key: str) -> Grant | None: ...
    def lock_bundle(self, bundle_id: int) -> Bundle | None: ...
    def issue(self, key: str, request: GrantRequest, bucket: Bucket) -> int: ...


GrantScope = Callable[[], AbstractContextManager[GrantRepository]]


class PurchaseRepository(Protocol):
    """Storage for buying a plan or a bundle. Works in the caller's transaction, never commits."""

    def lock_line(self, line_id: int) -> RatedLine | None:
        """Take the line for this transaction, so two purchases cannot overdraw its wallet."""
        ...

    def get_offer(self, kind: OfferKind, offer_id: int) -> Plan | Bundle | None:
        """The offer, or None if there is none or it is not on sale."""
        ...

    def buckets(self, line_id: int) -> list[Bucket]: ...

    def held_kobo(self, line_id: int, now: datetime) -> int: ...

    def receipt_offer(self, entry_id: int) -> tuple[OfferKind, int] | None:
        """The exact item for an existing debit, if a receipt exists."""
        ...

    def add_bucket(self, line_id: int, bucket: Bucket, *, entry_id: int, offer_name: str) -> int:
        """Store a new bucket for the line and return its id (the id in `bucket` is ignored)."""
        ...


class WelcomeRepository(PurchaseRepository, Protocol):
    def defer_welcome(self, line_id: int, plan: Plan, entry_id: int, now: datetime) -> None: ...


@dataclass(frozen=True)
class PurchaseRepositories:
    """Everything one purchase touches, all on the same transaction."""

    purchases: PurchaseRepository
    ledger: LedgerRepository
    sms: CustomerSmsRepository  # the purchase SMS, queued with the bucket (domain/money_sms.py)
    # Desk and phone purchases save consent. Only phone purchases can switch plans here.
    apply_plan_sale: Callable[[int, int, str, int, bool], None] | None = None


PurchaseScope = Callable[[], AbstractContextManager[PurchaseRepositories]]
"""Opens one transaction and yields the repositories on it: commit on exit, rollback on error."""


class BundleCatalog(Protocol):
    """Read-only storage for the list of bundles RatelPay shows."""

    def bundles_on_sale(self) -> list[Bundle]:
        """Every bundle that can be bought now, in `bundle_id` order."""
        ...


CatalogScope = Callable[[], AbstractContextManager[BundleCatalog]]
"""Opens one read-only transaction and yields the catalog."""


@dataclass(frozen=True)
class ReceiptRow:
    entry_id: int
    kind: str
    channel: str
    created_at: datetime
    amount_kobo: int
    vat_kobo: int
    balance_after_kobo: int
    offer_name: str | None
    source_kind: str | None
    data_bytes: int | None
    used_bytes: int | None
    valid_from: datetime | None
    valid_to: datetime | None


@dataclass(frozen=True)
class LedgerRow:
    entry_id: int
    line_id: int
    msisdn: str
    amount_kobo: int
    kind: str
    reference: str
    created_at: datetime


@dataclass(frozen=True)
class LineUsageRow:
    period_start: datetime
    period_end: datetime
    bytes_up: int
    bytes_down: int
    rated: bool


@dataclass(frozen=True)
class LineCallRow:
    """One call record, as RatelDesk's line page shows it. Personal data: never logged."""

    call_id: str
    from_msisdn: str
    to_msisdn: str
    started_at: datetime
    answered_at: datetime | None
    ended_at: datetime
    end_reason: str
    network: Network | None = None  # as in NetworkCallRow
    wrong_number: WrongNumber | None = None  # as in NetworkCallRow


@dataclass(frozen=True)
class MoneyMoved:
    """Money that moved in a stretch of time. Both figures are positive kobo."""

    in_kobo: int
    out_kobo: int
    entries: int


@dataclass(frozen=True)
class AllowanceRow:
    """One allowance bucket as RatelDesk shows it, named after the plan or bundle it came from."""

    bucket: Bucket
    name: str | None  # None when the plan or bundle row is gone (never deleted today)


class MoneyReadRepository(Protocol):
    """Read-only views of the wallets, the ledger and usage, for RatelDesk. Never writes."""

    def line_allowance(self, line_id: int) -> list[AllowanceRow]:
        """Every bucket the line ever had, soonest end first. Read only: no row lock."""
        ...

    def line_msisdn(self, line_id: int) -> str | None:
        """The line's number, or None if there is no such line."""
        ...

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
        """Calls the number made or received with `start <= started_at <= end`, newest first.

        With `before`, only those that sort after (started_at, call_id) in that order.
        `prefixes`: Ratelplus's own number ranges, whose calls have no other network.
        """
        ...

    def line_imsi(self, line_id: int) -> str | None:
        """The line's IMSI, or None if there is no such line."""
        ...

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
        """Newest postings first, after filters. Balances include every ledger movement."""
        ...

    def wallet_figures(self, line_id: int) -> tuple[int, int]:
        """The wallet's balance and the sum of the line's entries. Zero for both if none."""
        ...

    def ledger_page(
        self, *, line_id: int | None, kind: str | None, offset: int, limit: int
    ) -> tuple[list[LedgerRow], int]:
        """Newest first, with the total matching."""
        ...

    def ledger_kind_counts(self, line_id: int | None) -> dict[str, int]:
        """Entries per kind for the line (or all lines), ignoring any kind filter."""
        ...

    def wallet_totals(self) -> tuple[int, int]:
        """The sum of every balance and the number of wallets holding more than zero."""
        ...

    def moved_between(self, start: datetime, end: datetime) -> MoneyMoved:
        """Entries made at or after `start` and before `end`."""
        ...

    def topped_up_between(self, start: datetime, end: datetime) -> int:
        """Kobo of `top_up` entries made at or after `start` and before `end`."""
        ...

    def line_usage(
        self,
        imsi: str,
        *,
        start: datetime,
        end: datetime,
        before: datetime | None,
        limit: int,
    ) -> list[LineUsageRow]:
        """Records with `start <= period_start <= end` (and before `before`), newest first."""
        ...


@dataclass(frozen=True)
class DeskReads:
    """What RatelDesk's read-only money screens use, on one transaction."""

    money: MoneyReadRepository
    lines: DeskReadRepository


DeskReadScope = Callable[[], AbstractContextManager[DeskReads]]
"""Opens one read-only transaction and yields the views."""


# The audit log (ADR 0020): one list over the histories every module keeps.


@dataclass(frozen=True)
class AuditPlace:
    """Where a page of one history starts: before `at`, and at `at` itself only these rows.

    `below_id` None means none of them, 0 means all of them, otherwise those with a smaller id.
    """

    at: datetime
    below_id: int | None


@dataclass(frozen=True)
class AuditFilter:
    actor_kind: ActorKind | None = None
    # A staff member as the histories name them: `staff:<id>` in some, the email in others.
    actors: tuple[str, ...] | None = None
    start: datetime | None = None
    end: datetime | None = None


@dataclass(frozen=True)
class AuditLogRow:
    row_id: int
    area: AuditArea
    at: datetime
    action: str
    actor: str
    target_type: str
    target_id: int | None
    reason: str
    detail: str


class AuditLogRepository(Protocol):
    """Read-only."""

    def staff(self) -> list[tuple[int, str, str]]:
        """Every staff account's id, email and name."""
        ...

    def rows(
        self, area: AuditArea, wanted: AuditFilter, before: AuditPlace | None, limit: int
    ) -> list[AuditLogRow]:
        """One history, newest first (the larger id first within the same moment)."""
        ...


AuditLogScope = Callable[[], AbstractContextManager[AuditLogRepository]]


# The NOC's Calls page (ADR 0021).


@dataclass(frozen=True)
class NetworkCallRow:
    """One call of anyone's, with its type and code. Personal data: never logged."""

    call_id: str
    from_msisdn: str
    to_msisdn: str
    type: CallType
    started_at: datetime
    answered_at: datetime | None
    ended_at: datetime
    end_reason: str
    sip_code: int | None
    network: Network | None  # the other side's, by its digits; None: it joined no other network
    wrong_number: WrongNumber | None  # what was wrong with it; None: not a WRONG_NUMBER call


@dataclass(frozen=True)
class LiveCallRow:
    """One call going on now (ADR 0022). Personal data: never logged."""

    call_id: str
    from_msisdn: str
    to_msisdn: str
    type: CallType
    started_at: datetime
    answered_at: datetime
    network: Network | None  # as in NetworkCallRow


@dataclass(frozen=True)
class CallSearch:
    start: datetime  # included
    end: datetime  # included
    end_reasons: tuple[str, ...]  # empty: any
    call_type: CallType | None
    number: str | None  # the caller's or the callee's whole number
    number_end: str | None  # or the last digits of either
    network: Network | None = None


class CallHealthRepository(Protocol):
    """Read-only. `prefixes`: Ratelplus's own number ranges; a number of a live line is ours too."""

    def counts(self, window: Window, end: datetime, prefixes: tuple[str, ...]) -> list[CallCount]:
        """The calls that started in the window, counted by bar, type, result and code."""
        ...

    def calls(
        self,
        wanted: CallSearch,
        prefixes: tuple[str, ...],
        before: tuple[datetime, str] | None,
        limit: int,
    ) -> list[NetworkCallRow]:
        """Newest first (the larger call id first within the same second)."""
        ...

    def live_received(self) -> datetime | None:
        """When the voice VM's last list of the calls going on reached us. None: never."""
        ...

    def live_calls(self, prefixes: tuple[str, ...]) -> list[LiveCallRow]:
        """The calls in that list that have not ended since, latest answered first."""
        ...

    def most_at_once(
        self, window: Window, end: datetime, prefixes: tuple[str, ...], *, with_live: bool
    ) -> MostAtOnce:
        """The most calls being talked on at one moment, in each bar and for each type.
        `with_live`: count the calls still going on too."""
        ...

    def last_received(self) -> datetime | None:
        """When the newest call record reached us."""
        ...


CallHealthScope = Callable[[], AbstractContextManager[CallHealthRepository]]


# The Call records page, its export and the cost of each call (ADR 0023).
@dataclass(frozen=True)
class CallRecordSearch:
    start: datetime  # included
    end: datetime  # not included
    end_reasons: tuple[str, ...] = ()  # empty: any
    call_type: CallType | None = None
    route: str | None = None  # calls this carrier carried or ended
    no_route: bool = False  # or calls with no carrier at all
    number: str | None = None  # the caller's or the callee's whole number
    number_end: str | None = None  # or the last digits of either
    number_start: str | None = None  # or the first digits of either, in the 234 form
    network: Network | None = None


@dataclass(frozen=True)
class RouteCount:
    """The calls of one carrier in a search. `route` None: no carrier."""

    route: str | None
    calls: int
    answered: int
    seconds: int  # answered time
    rated_kobo: int  # of the calls rated so far
    unrated: int  # calls the job has not rated yet: `rated_kobo` leaves them out


@dataclass(frozen=True)
class RouteOutcome:
    """Calls of one carrier that were not answered and share an ending."""

    route: str | None
    route_attempts: str | None
    end_reason: str
    sip_code: int | None
    calls: int


class CallRecordsRepository(Protocol):
    """Read-only, but for the one line an export leaves in the audit log. `prefixes`: Ratelplus's
    own number ranges; a number of a live line is ours too."""

    def page(
        self,
        wanted: CallRecordSearch,
        prefixes: tuple[str, ...],
        before: tuple[datetime, str] | None,
        limit: int,
    ) -> list[CallLine]:
        """Newest first (the larger call id first within the same second)."""
        ...

    def by_route(self, wanted: CallRecordSearch, prefixes: tuple[str, ...]) -> list[RouteCount]: ...

    def not_answered(
        self, wanted: CallRecordSearch, prefixes: tuple[str, ...]
    ) -> list[RouteOutcome]: ...

    def count(self, wanted: CallRecordSearch, prefixes: tuple[str, ...]) -> int: ...

    def each(
        self, wanted: CallRecordSearch, prefixes: tuple[str, ...], batch: int
    ) -> Iterator[CallLine]:
        """Every call of the search, oldest first, read `batch` at a time."""
        ...

    def record_export(self, *, actor: str, reason: str, detail: str) -> None:
        """One line in the staff audit log, in the caller's transaction. `reason` is what the
        member of staff typed; `detail` never holds a number."""
        ...


CallRecordsScope = Callable[[], AbstractContextManager[CallRecordsRepository]]


@dataclass(frozen=True)
class CallToRate:
    record_id: int
    from_msisdn: str
    to_msisdn: str
    started_at: datetime
    answered_at: datetime | None
    ended_at: datetime


class CallRatingRepository(Protocol):
    """Works inside the caller's transaction and never commits."""

    def unrated_calls(self, limit: int) -> list[CallToRate]:
        """Call records with no rating row yet, oldest first."""
        ...

    def is_ratel_number(self, msisdn: str) -> bool:
        """Whether a live line has this number."""
        ...

    def first_tariff(self) -> TariffEvent | None:
        """The earliest approved voice tariff that was not withdrawn. None: there has never been
        one."""
        ...

    def save_rating(self, record_id: int, rated: Rated) -> None: ...


@dataclass(frozen=True)
class RouteBackfill:
    """Old outgoing calls with no carrier, counted by how they ended."""

    by_end_reason: dict[str, int]

    @property
    def calls(self) -> int:
        return sum(self.by_end_reason.values())


class CallRouteRepository(Protocol):
    """Names the carrier of calls made before the route was kept. Never commits."""

    def without_route(
        self, start: datetime, end: datetime, prefixes: tuple[str, ...]
    ) -> RouteBackfill:
        """Calls from a Ratelplus number to a whole Nigerian number of another network that started
        in [start, end) and name no carrier."""
        ...

    def name_route(
        self, start: datetime, end: datetime, prefixes: tuple[str, ...], route: str
    ) -> int:
        """Give those calls the carrier, with no code. Returns how many."""
        ...


# The catalogue and call charging (docs/catalogue.md).


@dataclass(frozen=True)
class OfferView:
    """A plan or a bundle as the catalogue screen shows it, whatever its state."""

    kind: OfferKind
    offer_id: int
    name: str
    price_kobo: int
    data_bytes: int
    validity_days: int
    channels: list[str]
    state: str
    # Plans only (None for a bundle).
    speed_dl_mbps: float | None = None
    speed_ul_mbps: float | None = None
    on_exhaustion: str | None = None
    slow_dl_mbps: float | None = None
    slow_ul_mbps: float | None = None


@dataclass(frozen=True)
class NewOffer:
    kind: OfferKind
    name: str
    price_kobo: int
    data_bytes: int
    validity_days: int
    channels: str  # stored form, already checked
    speed_dl_mbps: float | None = None
    speed_ul_mbps: float | None = None
    on_exhaustion: str | None = None
    slow_dl_mbps: float | None = None
    slow_ul_mbps: float | None = None


@dataclass(frozen=True)
class AuditRow:
    audit_id: int
    actor: str
    action: str
    offer_kind: str | None
    offer_id: int | None
    reason: str
    detail: str
    created_at: datetime | None


class CatalogueRepository(Protocol):
    """Works inside the caller's transaction and never commits."""

    def tariff_history(self, limit: int) -> list[TariffEvent]: ...

    def tariff_at(self, at: int) -> TariffEvent | None: ...

    def append_tariff(self, event: TariffEvent) -> None: ...

    def offers(self) -> list[OfferView]:
        """Every plan and bundle, on sale or retired, plans first, oldest first."""
        ...

    def add_offer(self, offer: NewOffer) -> int:
        """Store a new offer, on sale. Returns its id."""
        ...

    def lock_offer_state(self, kind: OfferKind, offer_id: int) -> str | None:
        """The offer's state, locked until the transaction ends, or None if there is no offer."""
        ...

    def retire(self, kind: OfferKind, offer_id: int) -> None: ...

    def settings(self) -> CatalogueSettings | None:
        """What an admin saved, or None if nothing was ever saved."""
        ...

    def save_settings(self, settings: CatalogueSettings) -> None: ...

    def audit_for_key(self, idempotency_key: str) -> AuditRow | None: ...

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
    ) -> int: ...

    def audit_page(self, limit: int, before_id: int | None) -> list[AuditRow]:
        """Newest first."""
        ...


CatalogueScope = Callable[[], AbstractContextManager[CatalogueRepository]]


@dataclass(frozen=True)
class CallToCharge:
    record_id: int
    call_id: str  # the SIP Call-ID: settles the call's reservation (ADR 0013)
    from_msisdn: str
    to_msisdn: str
    started_at: datetime
    answered_at: datetime | None
    ended_at: datetime


class CallChargeRepository(Protocol):
    """Works inside the caller's transaction and never commits."""

    def uncharged_calls(self, limit: int) -> list[CallToCharge]:
        """Call records with no charge row yet, oldest first."""
        ...

    def lock_line_for_msisdn(self, msisdn: str) -> int | None:
        """The live (not terminated) line with this number, locked, or None."""
        ...

    def is_ratel_number(self, msisdn: str) -> bool:
        """Whether the number belongs to a live Ratelplus line (an on-net call)."""
        ...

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
    ) -> None: ...

    def reserved_price(self, call_id: str, line_id: int) -> tuple[int, bool | None] | None: ...

    def settle_reservation(self, call_id: str) -> None:
        """The call's reservation, if any, is settled: its record has been charged."""
        ...


@dataclass(frozen=True)
class CallChargeRepositories:
    calls: CallChargeRepository
    ledger: LedgerRepository
    catalogue: CatalogueRepository
    sms: CustomerSmsRepository


CallChargeScope = Callable[[], AbstractContextManager[CallChargeRepositories]]


@dataclass(frozen=True)
class CallRatingRepositories:
    calls: CallRatingRepository
    catalogue: CatalogueRepository


CallRatingScope = Callable[[], AbstractContextManager[CallRatingRepositories]]


@dataclass(frozen=True)
class PrepaidLine:
    line_id: int
    state: LineState


@dataclass(frozen=True)
class ReservationView:
    call_id: str
    line_id: int
    rate_kobo_per_min: int
    max_seconds: int
    reserved_kobo: int
    state: str  # open, ended, settled


@dataclass(frozen=True)
class SmsChargeView:
    outcome: str
    charged_kobo: int


class PrepaidRepository(Protocol):
    """Call reservations and SMS charges (ADR 0013). Works inside the caller's transaction."""

    def lock_line(self, msisdn: str) -> PrepaidLine | None:
        """The line with this number (not terminated), locked until the transaction ends, so two
        calls or texts from one line take turns over its balance."""
        ...

    def is_ratel_number(self, msisdn: str) -> bool: ...

    def held_kobo(self, line_id: int, now: datetime) -> int:
        """Kobo set aside by the line's open and ended reservations that have not expired."""
        ...

    def reservation(self, call_id: str) -> ReservationView | None: ...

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
    ) -> None: ...

    def end_reservation(self, call_id: str, used_seconds: int, reserved_kobo: int) -> None:
        """An open reservation becomes ended, holding `reserved_kobo` (the call's cost)."""
        ...

    def sms_charge(self, message_id: str) -> SmsChargeView | None: ...

    def add_sms_charge(
        self, *, message_id: str, line_id: int | None, outcome: str, charged_kobo: int
    ) -> None: ...


@dataclass(frozen=True)
class PrepaidRepositories:
    prepaid: PrepaidRepository
    ledger: LedgerRepository
    catalogue: CatalogueRepository


PrepaidScope = Callable[[], AbstractContextManager[PrepaidRepositories]]
