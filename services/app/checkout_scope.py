"""Shared sale transaction for the website, the rating worker, 555 and USSD."""

import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime

from sqlalchemy.orm import Session

from app.bss_lines.repositories.sql import SqlLinesRepository
from app.bss_lines.services import plan_change
from app.bss_lines.services.ratel_link_client import RatelLinkError
from app.bss_money.repositories.ports import PaymentRepositories, PurchaseRepositories
from app.bss_money.repositories.sql import (
    SqlCustomerSmsRepository,
    SqlLedgerRepository,
    SqlLineLookup,
    SqlPaymentRepository,
    SqlPurchaseRepository,
)
from common.logging import log_event


@contextmanager
def sale_session(
    sessions: Callable[[], Session], client: plan_change.SpeedClient | None
) -> Iterator[tuple[Session, PurchaseRepositories]]:
    attempted: tuple[int, str] | None = None

    try:
        with sessions() as session, session.begin():
            lines = SqlLinesRepository(session, request_commits=True)

            def apply_plan_sale(
                line_id: int, plan_id: int, actor: str, bucket_id: int, auto_renew: bool
            ) -> None:
                nonlocal attempted
                send = plan_change.stage_plan_sale(lines, line_id, plan_id, actor, auto_renew)
                # Validate all writes locally before making the only external change.
                session.flush()
                if send:
                    key = f"phone-plan-{line_id}-{bucket_id}"
                    if client is not None:
                        attempted = (line_id, key)
                    plan_change.sync_active_speed(lines, client, line_id, key)

            yield (
                session,
                PurchaseRepositories(
                    purchases=SqlPurchaseRepository(session),
                    ledger=SqlLedgerRepository(session),
                    sms=SqlCustomerSmsRepository(session),
                    apply_plan_sale=apply_plan_sale,
                ),
            )
    except Exception as exc:
        # A lost RatelLink reply or failed DB commit can leave the network ahead.
        # Re-lock after rollback and send the actual committed profile, never a stale one.
        refused = isinstance(exc, RatelLinkError) and exc.status in (
            400,
            401,
            403,
            404,
            409,
            422,
        )
        if attempted is not None and not refused:
            repair_line, repair_key = attempted
            try:
                with sessions() as repair, repair.begin():
                    plan_change.sync_active_speed(
                        SqlLinesRepository(repair), client, repair_line, repair_key + "-sync"
                    )
            except Exception:
                log_event(
                    logging.getLogger("ratel.bss.lines"),
                    logging.ERROR,
                    "line.plan.speed_sync_failed",
                    line_id=repair_line,
                )
        raise


@contextmanager
def payment_session(
    sessions: Callable[[], Session],
    client: plan_change.SpeedClient | None,
    vat_rate_bps: int,
    provider: str | None = None,
    after_sale: Callable[[int, datetime], bool] | None = None,
) -> Iterator[PaymentRepositories]:
    with sale_session(sessions, client) as (session, purchase):
        payments = SqlPaymentRepository(session, provider)
        yield PaymentRepositories(
            payments=payments,
            ledger=purchase.ledger,
            lines=SqlLineLookup(session),
            sms=purchase.sms,
            purchase=purchase,
            save_order=payments.save_order,
            vat_rate_bps=vat_rate_bps,
            after_sale=after_sale,
        )
