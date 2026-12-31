"""Charging voice calls to airtime, after they end (docs/catalogue.md).

Run every minute by its own job (calls_cli). Each call record is handled once, in its own
transaction: the `call_charge` row, the call's ledger entry and its VAT entry go together or not at
all, and the row's key (the call record) makes a second charge impossible.

- Only the caller pays, and only when the caller is a live Ratelplus line.
- Answered time only, per second, at the on-net rate when the other party is a Ratelplus line and
  the off-net rate otherwise (the rates an admin set in RatelDesk).
- The wallet never goes below zero: a wallet that cannot cover a call pays what it has and the rest
  is recorded as uncovered. Calls are not cut off at zero yet (needs online charging in the IMS).
- Calls that ended before charging started (CALL_CHARGING_FROM) are marked done and cost nothing:
  their row has rate 0, charged 0 and uncovered 0. Nobody was quoted a price for them.
- Every call that cost something queues an SMS to the caller in the same transaction: duration,
  cost, what was unpaid and the balance after (docs/customer-sms.md). Sent from 555 by the voice VM.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime

from app.bss_lines.domain.customer_sms import SmsKind
from app.bss_money.domain.entries import EntryKind, new_posting
from app.bss_money.domain.prepaid import in_own_range, is_free_number
from app.bss_money.domain.purchase import split_vat
from app.bss_money.domain.voice import (
    answered_seconds,
    call_cost,
    call_summary_text,
    national_msisdn,
)
from app.bss_money.repositories.ports import CallChargeRepository, CallChargeScope, CallToCharge
from app.bss_money.services.catalogue import voice_settings
from common.logging import log_event
from common.timeutil import to_epoch

log = logging.getLogger("ratel.bss.money.calls")


@dataclass(frozen=True)
class CallChargeRun:
    handled: int
    charged: int  # calls that took money
    kobo: int  # money taken, VAT included
    uncovered_kobo: int
    failed: int
    before_start: int = 0  # calls that ended before charging started: marked done, cost nothing


def charge_calls(
    scope: CallChargeScope,
    *,
    vat_rate_bps: int,
    charge_from: datetime,
    batch_size: int = 500,
    own_prefixes: tuple[str, ...] = (),
    free_numbers: frozenset[str] = frozenset({"112", "199"}),
) -> CallChargeRun:
    if charge_from.tzinfo is None:
        raise ValueError("charge_from must carry its UTC offset")
    with scope() as repositories:
        calls = repositories.calls.uncharged_calls(batch_size)
    handled = charged = kobo = uncovered = failed = before = 0
    for call in calls:
        try:
            if call.ended_at < charge_from or is_free_number(call.to_msisdn, free_numbers):
                _mark_free(scope, call, own_prefixes)
                handled += 1
                before += int(call.ended_at < charge_from)
                continue
            taken, short = _charge_one(scope, call, vat_rate_bps, own_prefixes)
        except Exception as exc:  # one bad record must not stop the others; the next run retries it
            failed += 1
            log_event(
                log,
                logging.ERROR,
                "calls.charge_failed",
                record_id=call.record_id,
                error=type(exc).__name__,
            )
            continue
        handled += 1
        charged += taken > 0
        kobo += taken
        uncovered += short
    run = CallChargeRun(handled, charged, kobo, uncovered, failed, before)
    log_event(
        log,
        logging.INFO,
        "calls.charge_run",
        handled=handled,
        before_start=before,
        charged=charged,
        kobo=kobo,
        uncovered_kobo=uncovered,
        failed=failed,
    )
    return run


def _on_net(calls: CallChargeRepository, callee: str | None, prefixes: tuple[str, ...]) -> bool:
    """A Ratelplus number: a live line, or in Ratelplus's own ranges (domain/prepaid.py)."""
    return callee is not None and (in_own_range(callee, prefixes) or calls.is_ratel_number(callee))


def _mark_free(
    scope: CallChargeScope, call: CallToCharge, own_prefixes: tuple[str, ...] = ()
) -> None:
    """Mark a free destination or pre-launch call as handled without an airtime debit."""
    with scope() as repositories:
        caller = national_msisdn(call.from_msisdn)
        line_id = repositories.calls.lock_line_for_msisdn(caller) if caller else None
        callee = national_msisdn(call.to_msisdn)
        repositories.calls.save_charge(
            record_id=call.record_id,
            line_id=line_id,
            seconds=answered_seconds(call.answered_at, call.ended_at),
            on_net=_on_net(repositories.calls, callee, own_prefixes),
            rate_kobo_per_min=0,
            charged_kobo=0,
            uncovered_kobo=0,
        )
        if call.call_id:
            repositories.calls.settle_reservation(call.call_id)


def _charge_one(
    scope: CallChargeScope,
    call: CallToCharge,
    vat_rate_bps: int,
    own_prefixes: tuple[str, ...] = (),
) -> tuple[int, int]:
    """(kobo taken, kobo uncovered) for one call, written in one transaction."""
    with scope() as repositories:
        caller = national_msisdn(call.from_msisdn)
        line_id = repositories.calls.lock_line_for_msisdn(caller) if caller else None
        callee = national_msisdn(call.to_msisdn)
        on_net = _on_net(repositories.calls, callee, own_prefixes)
        held = (
            repositories.calls.reserved_price(call.call_id, line_id)
            if call.call_id and line_id is not None
            else None
        )
        if held is None:
            # Delayed records, including calls made while authorisation was unavailable.
            settings = voice_settings(repositories.catalogue, to_epoch(call.started_at))
            rate = (
                settings.voice_onnet_kobo_per_min if on_net else settings.voice_offnet_kobo_per_min
            )
        else:
            rate, reserved_on_net = held
            if reserved_on_net is not None:
                on_net = reserved_on_net
        cost = call_cost(answered_seconds(call.answered_at, call.ended_at), rate, on_net=on_net)
        taken = 0
        if line_id is not None and cost.cost_kobo > 0:
            balance = repositories.ledger.balance(line_id) or 0
            taken = min(cost.cost_kobo, max(balance, 0))
            if taken > 0:
                net, vat = split_vat(taken, vat_rate_bps)
                reference = f"call:{call.record_id}"
                if net:
                    repositories.ledger.append(
                        new_posting(line_id, -net, EntryKind.CALL, reference)
                    )
                if vat:
                    repositories.ledger.append(new_posting(line_id, -vat, EntryKind.VAT, reference))
        short = cost.cost_kobo - taken if line_id is not None else 0
        repositories.calls.save_charge(
            record_id=call.record_id,
            line_id=line_id,
            seconds=cost.seconds,
            on_net=on_net,
            rate_kobo_per_min=rate,
            charged_kobo=taken,
            uncovered_kobo=short,
        )
        if call.call_id:  # its record is charged: the call's reservation stops holding money
            repositories.calls.settle_reservation(call.call_id)
        if line_id is not None and cost.cost_kobo > 0:
            repositories.sms.add(
                line_id=line_id,
                kind=SmsKind.CALL.value,
                dedupe_key=f"call:{call.record_id}",
                text=call_summary_text(
                    dialled=call.to_msisdn,
                    seconds=cost.seconds,
                    cost_kobo=cost.cost_kobo,
                    uncovered_kobo=short,
                    balance_kobo=max(repositories.ledger.balance(line_id) or 0, 0),
                ),
            )
    return taken, short
