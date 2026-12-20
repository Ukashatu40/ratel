"""One promotional grant inside the locked line's activation transaction."""

from datetime import datetime

from app.bss_lines.domain.welcome import AIRTIME_KOBO, DATA_BYTES, VALIDITY_DAYS
from app.bss_money.domain.allowance import bucket_for
from app.bss_money.domain.entries import EntryKind, new_posting
from app.bss_money.domain.plans import Plan
from app.bss_money.domain.purchase import OfferKind
from app.bss_money.repositories.ports import LedgerRepository, PurchaseRepository
from app.bss_money.services.ledger import post_entry


def grant_welcome(
    purchases: PurchaseRepository,
    ledger: LedgerRepository,
    line_id: int,
    plan_id: int,
    now: datetime,
) -> bool:
    """The caller holds the line lock and rolls back the request on refusal or network error."""
    plan = purchases.get_offer(OfferKind.PLAN, plan_id)
    if (
        not isinstance(plan, Plan)
        or plan.validity_days != VALIDITY_DAYS
        or plan.data_bytes != DATA_BYTES
        or purchases.buckets(line_id)
    ):
        return False
    reference = f"welcome:{line_id}"
    if ledger.find(line_id, EntryKind.WELCOME.value, reference) is not None:
        return False
    result = post_entry(ledger, new_posting(line_id, AIRTIME_KOBO, "welcome", reference))
    if result.replayed:
        return False
    purchases.add_bucket(
        line_id, bucket_for(plan, 0, now), entry_id=result.entry_id, offer_name=plan.name
    )
    return True
