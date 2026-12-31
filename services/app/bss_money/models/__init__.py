"""Models: the SQLAlchemy tables of RatelBSS: money. Used only by the repositories and by Alembic.

May import: SQLAlchemy and `app.db`. Must not import: any other bss_money layer, FastAPI. Importing
this package registers every table with `app.db.Base`, which is how `app/models.py` lets Alembic see
them. Money is BIGINT kobo.
"""

from app.bss_money.models.allowance import AllowanceBucket, AllowanceReceipt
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

__all__ = [
    "AllowanceBucket",
    "AllowanceReceipt",
    "CallCharge",
    "CallRating",
    "CallReservation",
    "CatalogueAudit",
    "CatalogueSetting",
    "LedgerEntry",
    "Payment",
    "SmsCharge",
    "UsageRating",
    "VoiceTariffEvent",
    "Voucher",
    "VoucherAttempt",
    "VoucherBatch",
    "VoucherEvent",
    "VoucherPinAttempt",
    "Wallet",
]
