"""The rating job (M-17): deduct usage from each line's allowance, then act on what is left.

Run every five minutes by a timer on bss-app (`python -m app.bss_money.rating_cli`).

1. Rate. For every line with usage records nobody has rated, in one transaction per line: take the
   line, load its oldest unrated records and its buckets, deduct soonest-expiry-first (the pure
   `rate()`), store the new bucket totals and mark every record rated. All or nothing, so a crash
   rates nothing twice and loses nothing: the records are still unrated and the next run takes them.
   One line failing is logged and counted and does not stop the others.
2. Settle (only when a payment gateway is configured). Payments still pending with the gateway are
   asked about and, if they went through, credited once, so the system works without a webhook.
3. Renew (only when the deployment turns it on). A line that is out of data or expired, whose
   wallet covers its plan, has the plan bought again (`renew`), so a top-up brings data back by
   itself.
4. Act. For every active, out-of-data or expired line that holds an allowance, judge it
   (`action_for()`): used up -> `out_of_data`, validity ended -> `expired`, allowance back (a
   purchase made the bucket) -> `active` again, all through the state machine. This pass does not
   depend on step 1 having had records, so a change that failed last time (RatelLink was down) is
   tried again now. A line already moved is judged NONE, so it is moved once.
5. Warn (only when the deployment wires it). For the same lines, queue the warning SMS that are due
   now: data low, data finished, plan ending, plan ended (`domain/data_warnings.py`). Each is queued
   once; the voice VM sends it from 555 (docs/customer-sms.md).

A purchase does not wait for the next run: `restore_after_purchase` makes the same judgement for the
one line right after the purchase is stored and, if the allowance is back, restores it at once.

Calls are not rated for the demo. Nothing here logs an IMSI or a byte count per line.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.bss_lines.domain.customer_sms import SmsKind, check_text
from app.bss_money.domain.data_warnings import renewal_warnings, warnings_for
from app.bss_money.domain.exhaustion import ServiceAction, action_for
from app.bss_money.domain.rating import rate
from app.bss_money.repositories.ports import RatingRepository, WarningRepositories
from common.logging import log_event

log = logging.getLogger("ratel.bss.money.rating")

# At most this many records per line per run; a bigger backlog is taken over the next runs.
BATCH_SIZE = 5000

Settle = Callable[[], int]
"""Settles payments still pending with the gateway; returns how many it credited."""

Renew = Callable[[int], bool]
"""Buys the line's plan again if its wallet covers it; True if it did (services/purchase.py)."""

Warn = Callable[[int], None]
"""Queues the warning SMS due now for the line (`queue_data_warnings`)."""

Scope = Callable[[], AbstractContextManager[RatingRepository]]
"""Opens one transaction and yields the repository inside it: commit on exit, rollback on error."""


class LineControl(Protocol):
    """The two changes the job makes to a line, through the state machine (BSS: lines)."""

    def mark_out_of_data(self, line_id: int, idempotency_key: str) -> None: ...

    def expire(self, line_id: int, idempotency_key: str) -> None: ...

    def restore(self, line_id: int, idempotency_key: str) -> None: ...


@dataclass(frozen=True)
class RatingRun:
    lines_rated: int = 0
    records_rated: int = 0
    bytes_deducted: int = 0
    bytes_uncovered: int = 0
    lines_out_of_data: int = 0
    lines_expired: int = 0
    payments_credited: int = 0
    lines_restored: int = 0
    lines_renewed: int = 0
    failures: int = 0


def run_rating(
    scope: Scope,
    control: LineControl,
    *,
    now: datetime,
    batch_size: int = BATCH_SIZE,
    settle: Settle | None = None,
    renew: Renew | None = None,
    warn: Warn | None = None,
) -> RatingRun:
    """One pass of the job at `now`. Never raises for one line's failure; see `failures`."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware (UTC)")
    run = _RunCounts()
    with scope() as repository:
        to_rate = repository.lines_with_unrated_usage()
    for line_id in to_rate:
        try:
            _rate_line(scope, line_id, now, batch_size, run)
        except Exception as exc:
            run.failures += 1
            log_event(
                log,
                logging.ERROR,
                "rating.line_failed",
                line_id=line_id,
                exc_type=type(exc).__name__,
            )
    if settle is not None:
        # Payments that went through but whose notification never came are credited here, so a
        # top-up reaches the wallet before the line is judged below.
        try:
            run.payments_credited += settle()
        except Exception as exc:
            run.failures += 1
            log_event(log, logging.ERROR, "rating.settle_failed", exc_type=type(exc).__name__)
    if renew is not None:
        with scope() as repository:
            to_renew = repository.lines_with_allowance()
        for line_id in to_renew:
            try:
                if renew(line_id):
                    run.lines_renewed += 1
            except Exception as exc:
                run.failures += 1
                log_event(
                    log,
                    logging.ERROR,
                    "rating.line_renew_failed",
                    line_id=line_id,
                    exc_type=type(exc).__name__,
                )
    with scope() as repository:
        to_judge = repository.lines_with_allowance()
    for line_id in to_judge:
        try:
            _judge_line(scope, control, line_id, now, run)
        except Exception as exc:
            run.failures += 1
            log_event(
                log,
                logging.ERROR,
                "rating.line_change_failed",
                line_id=line_id,
                exc_type=type(exc).__name__,
            )
    if warn is not None:
        for line_id in to_judge:
            try:
                warn(line_id)
            except Exception as exc:
                run.failures += 1
                log_event(
                    log,
                    logging.ERROR,
                    "rating.line_warn_failed",
                    line_id=line_id,
                    exc_type=type(exc).__name__,
                )
    result = run.freeze()
    log_event(
        log,
        logging.INFO,
        "rating.run",
        lines_rated=result.lines_rated,
        records_rated=result.records_rated,
        bytes_uncovered=result.bytes_uncovered,
        lines_out_of_data=result.lines_out_of_data,
        lines_expired=result.lines_expired,
        payments_credited=result.payments_credited,
        lines_restored=result.lines_restored,
        lines_renewed=result.lines_renewed,
        failures=result.failures,
    )
    return result


@dataclass
class _RunCounts:
    lines_rated: int = 0
    records_rated: int = 0
    bytes_deducted: int = 0
    bytes_uncovered: int = 0
    lines_out_of_data: int = 0
    lines_expired: int = 0
    payments_credited: int = 0
    lines_restored: int = 0
    lines_renewed: int = 0
    failures: int = 0

    def freeze(self) -> RatingRun:
        return RatingRun(**vars(self))


def _rate_line(scope: Scope, line_id: int, now: datetime, batch_size: int, run: _RunCounts) -> None:
    with scope() as repository:
        line = repository.lock_line(line_id)
        if line is None:
            return
        records = repository.unrated_records(line, batch_size)
        if not records:  # another run took them while this one waited for the line
            return
        result = rate(records, repository.buckets(line_id), line.plan, now)
        repository.save_rating(line_id, result)
    run.lines_rated += 1
    run.records_rated += len(result.ratings)
    run.bytes_deducted += sum(r.deducted_bytes for r in result.ratings)
    run.bytes_uncovered += result.uncovered_bytes


def _judge_line(
    scope: Scope, control: LineControl, line_id: int, now: datetime, run: _RunCounts
) -> None:
    with scope() as repository:
        line = repository.lock_line(line_id)
        if line is None:
            return
        action = action_for(line.state, repository.buckets(line_id), now)
    # This transaction ends before the change is made. The change (bss_lines' lifecycle) then
    # locks the line itself for the RatelLink call, so changes to one line take turns (ADR 0012).
    stamp = int(now.timestamp())
    if action is ServiceAction.OUT_OF_DATA:
        control.mark_out_of_data(line_id, f"rating-out-of-data-{line_id}-{stamp}")
        run.lines_out_of_data += 1
    elif action is ServiceAction.EXPIRE:
        control.expire(line_id, f"rating-expire-{line_id}-{stamp}")
        run.lines_expired += 1
    elif action is ServiceAction.RESTORE:
        control.restore(line_id, f"rating-restore-{line_id}-{stamp}")
        run.lines_restored += 1


def restore_after_purchase(scope: Scope, control: LineControl, line_id: int, now: datetime) -> bool:
    """Bring a line back right after a purchase, instead of at the next run (up to five minutes).

    Only a restore: a line the purchase did not bring back is left to the rating job. It never
    raises, because the purchase is already stored and must not fail for this: on any error it
    logs and returns False, and the next run makes the same change. If a rating run restored the
    line first, the state machine refuses a second restore, which lands here as a False.
    """
    try:
        with scope() as repository:
            line = repository.lock_line(line_id)
            if line is None:
                return False
            action = action_for(line.state, repository.buckets(line_id), now)
        if action is not ServiceAction.RESTORE:
            return False
        control.restore(line_id, f"rating-restore-{line_id}-{int(now.timestamp())}")
    except Exception as exc:
        log_event(
            log,
            logging.WARNING,
            "rating.restore_after_purchase_failed",
            line_id=line_id,
            exc_type=type(exc).__name__,
        )
        return False
    log_event(log, logging.INFO, "rating.restored_after_purchase", line_id=line_id)
    return True


WarningScope = Callable[[], AbstractContextManager[WarningRepositories]]
"""One transaction: the line, its buckets and the SMS queue."""


def queue_data_warnings(
    scope: WarningScope,
    line_id: int,
    now: datetime,
    *,
    auto_renew: bool = False,
    lte_portal: bool = False,
) -> None:
    """Queue the warning SMS due now for one line (`domain/data_warnings.py`), each only once."""
    with scope() as repositories:
        line = repositories.rating.lock_line(line_id)
        if line is None:
            return
        buckets = repositories.rating.buckets(line_id)
        renewal = (
            repositories.rating.renewal_terms(line_id)
            if auto_renew and line.renewal_price_kobo is not None
            else None
        )
        if renewal is not None:
            due = renewal_warnings(line_id, line.state, buckets, now, renewal)
        else:
            due = warnings_for(line_id, line.state, line.plan.on_exhaustion, buckets, now)
        for warning in due:
            text = warning.text
            if lte_portal and warning.kind in (SmsKind.DATA_FINISHED, SmsKind.PLAN_ENDED):
                text = check_text(text + " Recharge at https://pay.ratelplus.net.ng")
            repositories.sms.add(
                line_id=line_id,
                kind=warning.kind.value,
                dedupe_key=warning.dedupe_key,
                text=text,
            )
