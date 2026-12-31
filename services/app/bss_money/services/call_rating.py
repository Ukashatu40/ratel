"""What each call costs under the tariff of its start (ADR 0023). No money moves here.

Run every minute by the call job (calls_cli), whether call charging is on or off. Each call record
is rated once, in its own transaction, and the row's key (the call record) makes a second rating
impossible. The sum is the charging job's own (`call_cost`), at the rates `voice_settings` gives
for the moment the call started, so the two cannot drift apart: once charging is on, a call whose
`call_charge` differs from its `call_rating` is a finding.

Unlike charging, this rates the calls made before charging started: that is its purpose. The page
shows the figure as "rated", never as money taken.

A call made before the first approved tariff is rated at that first tariff, and names its
revision. There was no approved price then, and the settings' built-in rates were never anyone's
decision; the first tariff is the price the business has since approved (project lead, 2026-12-31).
Only when no tariff has ever been approved does it fall back to the settings, as charging does.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from app.bss_money.domain.call_records import rate_call
from app.bss_money.domain.prepaid import in_own_range, is_free_number
from app.bss_money.domain.voice import national_msisdn
from app.bss_money.repositories.ports import CallRatingRepository, CallRatingScope, CallToRate
from app.bss_money.services.catalogue import settings_or_default, with_rates
from common.logging import log_event
from common.timeutil import to_epoch

log = logging.getLogger("ratel.bss.money.calls")


@dataclass(frozen=True)
class CallRatingRun:
    handled: int
    failed: int


def rate_calls(
    scope: CallRatingScope,
    *,
    batch_size: int = 500,
    own_prefixes: tuple[str, ...] = (),
    free_numbers: frozenset[str] = frozenset({"112", "199"}),
) -> CallRatingRun:
    with scope() as repositories:
        calls = repositories.calls.unrated_calls(batch_size)
    handled = failed = 0
    for call in calls:
        try:
            _rate_one(scope, call, own_prefixes, free_numbers)
        except Exception as exc:  # one bad record must not stop the others; the next run retries it
            failed += 1
            log_event(
                log,
                logging.ERROR,
                "calls.rating_failed",
                record_id=call.record_id,
                error=type(exc).__name__,
            )
            continue
        handled += 1
    if calls:
        log_event(log, logging.INFO, "calls.rating_run", handled=handled, failed=failed)
    return CallRatingRun(handled, failed)


def _ours(calls: CallRatingRepository, number: str | None, prefixes: tuple[str, ...]) -> bool:
    """A Ratelplus number: in Ratelplus's own ranges, or a live line's (as the charging job)."""
    return number is not None and (in_own_range(number, prefixes) or calls.is_ratel_number(number))


def _rate_one(
    scope: CallRatingScope,
    call: CallToRate,
    own_prefixes: tuple[str, ...],
    free_numbers: frozenset[str],
) -> None:
    with scope() as repositories:
        tariff = repositories.catalogue.tariff_at(to_epoch(call.started_at))
        if tariff is None:
            tariff = repositories.calls.first_tariff()
        rates = with_rates(settings_or_default(repositories.catalogue), tariff)
        rated = rate_call(
            answered_at=call.answered_at,
            ended_at=call.ended_at,
            caller_ours=_ours(repositories.calls, national_msisdn(call.from_msisdn), own_prefixes),
            callee_ours=_ours(repositories.calls, national_msisdn(call.to_msisdn), own_prefixes),
            free=is_free_number(call.to_msisdn, free_numbers),
            onnet_kobo_per_min=rates.voice_onnet_kobo_per_min,
            offnet_kobo_per_min=rates.voice_offnet_kobo_per_min,
            tariff_revision=None if tariff is None else tariff.revision,
        )
        repositories.calls.save_rating(call.record_id, rated)
