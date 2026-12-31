"""Check a customer's NIN with BIA and verify them automatically on a match (2026-12-14).

Decided by the project lead: a match on name and date of birth (`domain/nin_match.py`) moves a
`pending` customer to `verified`, by the actor `bia`, so their lines can be activated. Anything
else leaves the KYC where it is for an admin to decide; a `rejected` customer is not taken back
by a match (an admin rejected them for a reason).

Every check is paid, so BIA is not asked when it cannot help: no 11-digit NIN, no date of birth
recorded, or a check of the same customer in the last `COOLDOWN`. BIA sometimes answers "no match"
for a valid NIN on a first try (its own test script says so), so a no match is asked once more.

The call to BIA is made outside any database transaction: the customer is read in one, the result
written in another. Every check, whatever its outcome, is in the customer's history with who
asked; the history says which part did not match, never what NIMC holds. On a match, NIMC's whole
record (names, date of birth, gender, phone, address, photo) is kept in `customer_nimc_record` for
the NCC monthly KYC report (decided 2026-12-14). A record that did not match is dropped.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from app.bss_lines.domain.nin_match import (
    DESCRIPTIONS,
    NimcIdentity,
    Outcome,
    is_nin,
    match,
)
from app.bss_lines.repositories.desk_ports import CustomerRepository
from app.bss_lines.services import customers
from app.bss_lines.services.bia_client import BiaError
from common.logging import log_event

log = logging.getLogger("ratel.bss.lines.nin_check")

COOLDOWN = timedelta(minutes=10)
ACTION = "nin_checked"
BIA_ACTOR = "bia"


class NinLookup(Protocol):
    def lookup(self, nin: str) -> NimcIdentity | None: ...


Scope = Callable[[], AbstractContextManager[CustomerRepository]]


class NoSuchCustomer(Exception):
    pass


@dataclass(frozen=True)
class NinCheckResult:
    outcome: Outcome
    kyc_status: str
    checked: bool  # whether BIA was asked (and paid)


def check_nin(
    scope: Scope, client: NinLookup, customer_id: int, *, actor: str, now: datetime
) -> NinCheckResult:
    with scope() as repo:
        customer = repo.get_customer(customer_id)
        if customer is None:
            raise NoSuchCustomer
        if not is_nin(customer.id_type, customer.id_number):
            return NinCheckResult(Outcome.NOT_A_NIN, customer.kyc_status, checked=False)
        if customer.date_of_birth is None:
            return NinCheckResult(Outcome.NO_DOB, customer.kyc_status, checked=False)
        last = repo.last_audit_at(customer_id, ACTION)
        if last is not None and now - last < COOLDOWN:
            return NinCheckResult(Outcome.TOO_SOON, customer.kyc_status, checked=False)
        nin, name, dob = customer.id_number, customer.name, customer.date_of_birth

    identity: NimcIdentity | None = None
    try:
        identity = client.lookup(nin)
        if identity is None:
            identity = client.lookup(nin)  # BIA sometimes says no match on a first try
        outcome = Outcome.NOT_FOUND if identity is None else match(name, dob, identity)
    except BiaError as exc:
        # The text names the HTTP status or a fixed word, never the NIN or BIA's reply.
        log_event(
            log,
            logging.WARNING,
            "nin_check.provider_error",
            customer_id=customer_id,
            detail=str(exc),
        )
        outcome = Outcome.PROVIDER_ERROR
    # Kept only when it is this customer's record: a mismatch may be a stranger's (a mistyped NIN).
    keep = identity if outcome is Outcome.MATCHED else None
    identity = None

    with scope() as repo:
        repo.add_audit(customer_id, action=ACTION, actor=actor, reason=DESCRIPTIONS[outcome])
        if keep is not None:
            # A match means NIMC's date equals the one typed, so the typed date is the record's.
            repo.save_nimc_record(customer_id, keep, date_of_birth=dob, matched_at=now)
        current = repo.get_customer(customer_id)
        kyc = current.kyc_status if current is not None else "pending"
        if outcome is Outcome.MATCHED and kyc == "pending":
            updated = customers.decide_kyc(
                repo,
                customer_id,
                status="verified",
                reason=DESCRIPTIONS[outcome],
                actor=BIA_ACTOR,
            )
            kyc = updated.kyc_status if updated is not None else kyc
    log_event(log, logging.INFO, "nin_check.done", customer_id=customer_id, outcome=outcome.value)
    return NinCheckResult(outcome, kyc, checked=True)
