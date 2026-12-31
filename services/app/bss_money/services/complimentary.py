"""A staff grant adds a separate allowance, leaving all purchases and preferences alone."""

import logging
from dataclasses import replace
from datetime import datetime

from app.bss_lines.domain.state_machine import LineState
from app.bss_money.domain.allowance import bucket_for
from app.bss_money.domain.complimentary import Grant, GrantConflict, GrantRequest
from app.bss_money.repositories.ports import GrantScope
from app.bss_money.services.purchase import LineCannotBuy, LineNotFound, OfferNotAvailable
from common.logging import log_event

log = logging.getLogger(__name__)


def grant_bundle(scope: GrantScope, request: GrantRequest, key: str, now: datetime) -> Grant:
    with scope() as repo:
        # Use the same line lock as purchases, usage rating and the first connection.
        line = repo.lock_line(request.line_id)
        if line is None:
            raise LineNotFound()
        previous = repo.find_grant(key)
        if previous is not None:
            if previous.request != request:
                raise GrantConflict()
            return replace(previous, replayed=True)
        if line.state not in (LineState.ACTIVE, LineState.OUT_OF_DATA, LineState.EXPIRED):
            raise LineCannotBuy()
        offer = repo.lock_bundle(request.bundle_id)
        if (
            not offer
            or offer.data_bytes <= 0
            or (offer.name, offer.data_bytes, offer.validity_days)
            != (request.name, request.data_bytes, request.validity_days)
        ):
            raise OfferNotAvailable()
        # Only the server's locked catalogue row supplies the quantity and expiry.
        bucket = bucket_for(offer, 0, now)
        bucket_id = repo.issue(key, request, bucket)
    log_event(
        log,
        logging.INFO,
        "data.complimentary_granted",
        staff_id=request.staff_id,
        line_id=request.line_id,
        bundle_id=request.bundle_id,
        bucket_id=bucket_id,
    )
    return Grant(request, bucket_id, bucket.valid_to)
