import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any, cast

from fastapi import Depends, FastAPI, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from app import readiness
from app.bss_lines.api.data_gate import GateChanges
from app.bss_lines.api.data_gate import router as data_gate_router
from app.bss_lines.api.desk import router as desk_router
from app.bss_lines.api.desk_reads import router as desk_reads_router
from app.bss_lines.api.interconnect import desk as interconnect_desk
from app.bss_lines.api.interconnect import gateway as interconnect_gateway
from app.bss_lines.api.kyc import router as kyc_router
from app.bss_lines.api.lines import router as bss_lines_router
from app.bss_lines.api.nin_check import router as nin_check_router
from app.bss_lines.api.reports import router as reports_router
from app.bss_lines.api.staff import router as staff_router
from app.bss_lines.api.staff_accounts import router as staff_accounts_router
from app.bss_lines.api.stock import router as stock_router
from app.bss_lines.repositories.desk_sql import SqlDeskReadRepository
from app.bss_lines.repositories.sql import SqlLinesRepository
from app.bss_lines.services import plan_change
from app.bss_lines.services.bia_client import BiaClient
from app.bss_lines.services.ratel_link_client import RatelLinkClient, RatelLinkError
from app.bss_money.api.attachments import router as attachment_router
from app.bss_money.api.audit_log import router as audit_log_router
from app.bss_money.api.bundles import router as bundles_router
from app.bss_money.api.catalogue import router as catalogue_router
from app.bss_money.api.complimentary import router as grants_router
from app.bss_money.api.dependencies import require_pay_key
from app.bss_money.api.desk import router as money_desk_router
from app.bss_money.api.pay_lines import router as pay_lines_router
from app.bss_money.api.payments import router as payments_router
from app.bss_money.api.purchases import router as purchases_router
from app.bss_money.api.voucher_batches import router as voucher_batches_router
from app.bss_money.api.vouchers import router as bss_money_router
from app.bss_money.gateways.paystack import PaystackGateway
from app.bss_money.repositories.ports import (
    BundleCatalog,
    DeskReads,
    PaymentRepositories,
    PrepaidRepositories,
    PurchaseRepositories,
    RedemptionRepositories,
    VoucherAdminRepositories,
)
from app.bss_money.repositories.sql import (
    SqlAuditLogRepository,
    SqlBundleCatalog,
    SqlCatalogueRepository,
    SqlCustomerSmsRepository,
    SqlGrantRepository,
    SqlLedgerRepository,
    SqlLineLookup,
    SqlMoneyReadRepository,
    SqlPaidPlanCheck,
    SqlPaymentRepository,
    SqlPrepaidRepository,
    SqlPurchaseRepository,
    SqlRatingRepository,
    SqlVoucherAdminRepository,
    SqlVoucherRepository,
)
from app.bss_money.services.line_control import LifecycleLineControl
from app.bss_money.services.pay_lines import PayLineRepositories
from app.bss_money.services.rating_job import restore_after_purchase
from app.bss_money.services.welcome import grant_welcome
from app.config import Settings
from app.db import make_engine, session_factory
from app.meter_api.api import router as meter_api_router
from app.network_watch.api.routes import router as network_router
from app.network_watch.domain.reports import parse_sites
from app.network_watch.repositories.sql import SqlNetworkRepository
from common.errors import install_error_handlers
from common.http import install_request_context
from common.logging import configure_logging, log_event


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level)
    if settings.ratel_env not in ("local", "test") and settings.meter_api_key_value is None:
        # Fail closed: a deployed app must not come up with the usage API unprotected or unusable.
        raise RuntimeError("METER_API_KEY is not set: refusing to start outside local and test")
    if settings.ratel_env not in ("local", "test") and settings.pay_api_key_value is None:
        # Fail closed, the same way: no key means the redemption route would answer nobody.
        raise RuntimeError("PAY_API_KEY is not set: refusing to start outside local and test")
    app = FastAPI(
        title="Ratel app", version="0.0.0", docs_url=None, redoc_url=None, openapi_url=None
    )
    install_error_handlers(app)
    install_request_context(app)

    app.state.settings = settings
    db_url = settings.database_url.get_secret_value()
    if db_url.startswith("sqlite"):
        from sqlalchemy import create_engine
        from sqlalchemy.pool import StaticPool

        engine = create_engine(
            db_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
    else:
        engine = make_engine(db_url)
    app.state.engine = engine
    app.state.session_factory = session_factory(engine)

    @contextmanager
    def redemption_scope() -> Iterator[RedemptionRepositories]:
        # One transaction per redemption, committed even when the card is refused: the failed
        # attempt must stay on record (services/vouchers.py).
        with app.state.session_factory() as session, session.begin():
            yield RedemptionRepositories(
                vouchers=SqlVoucherRepository(session),
                ledger=SqlLedgerRepository(session),
                lines=SqlLineLookup(session),
                sms=SqlCustomerSmsRepository(session),
            )

    app.state.redemption_scope = redemption_scope

    # Idempotency-Key store (M-26). In local and test a per-process dict is
    # enough; everywhere else it must be Redis, so a restart does not turn a
    # repeat into a new operation.
    from app.bss_lines.repositories.idempotency import (
        InMemoryIdempotencyStore,
        RedisIdempotencyStore,
    )

    app.state.redis = None  # the client, where Redis is used (for /readyz)
    if settings.ratel_env in ("local", "test"):
        app.state.idempotency_store = InMemoryIdempotencyStore()
    else:
        import redis

        app.state.redis = redis.Redis.from_url(settings.redis_url.get_secret_value())
        app.state.idempotency_store = RedisIdempotencyStore(app.state.redis)

    @contextmanager
    def catalog_scope() -> Iterator[BundleCatalog]:
        with app.state.session_factory() as session, session.begin():
            yield SqlBundleCatalog(session)

    app.state.catalog_scope = catalog_scope

    @contextmanager
    def grant_scope() -> Iterator[SqlGrantRepository]:
        with app.state.session_factory() as session, session.begin():
            yield SqlGrantRepository(session)

    app.state.grant_scope = grant_scope

    @contextmanager
    def catalogue_scope() -> Iterator[SqlCatalogueRepository]:
        # One transaction per catalogue change: the offer or settings and the audit row go together.
        with app.state.session_factory() as session, session.begin():
            yield SqlCatalogueRepository(session)

    app.state.catalogue_scope = catalogue_scope

    @contextmanager
    def pay_line_scope() -> Iterator[PayLineRepositories]:
        with app.state.session_factory() as session, session.begin():
            yield PayLineRepositories(
                lines=SqlLineLookup(session),
                ledger=SqlLedgerRepository(session),
                buckets=SqlMoneyReadRepository(session),
                sms=SqlCustomerSmsRepository(session),
            )

    app.state.pay_line_scope = pay_line_scope

    @contextmanager
    def desk_read_scope() -> Iterator[DeskReads]:
        with app.state.session_factory() as session, session.begin():
            yield DeskReads(
                money=SqlMoneyReadRepository(session), lines=SqlDeskReadRepository(session)
            )

    app.state.desk_read_scope = desk_read_scope

    @contextmanager
    def audit_log_scope() -> Iterator[SqlAuditLogRepository]:
        with app.state.session_factory() as session, session.begin():
            yield SqlAuditLogRepository(session)

    app.state.audit_log_scope = audit_log_scope

    # BSS: lines asks BSS: money whether a line has paid for data, and may not import it, so the
    # answer is wired here. Given a session, it returns the checker (services/activation.py).
    app.state.paid_plan_check = SqlPaidPlanCheck

    def welcome_grant(session: Session, line_id: int, plan_id: int, now: datetime) -> bool:
        # Share the request's transaction. Never commit money independently of activation.
        return grant_welcome(
            SqlPurchaseRepository(session), SqlLedgerRepository(session), line_id, plan_id, now
        )

    app.state.welcome_grant = welcome_grant

    def confirm_connections(events: list[tuple[str, datetime]]) -> None:
        with app.state.session_factory() as session, session.begin():
            repo = SqlPurchaseRepository(session)
            for imsi, at in events:
                repo.confirm_attach(imsi, at)

    app.state.confirm_connections = confirm_connections

    # A data speed write shares the line lock with prepaid checks. Keep its deadline short.
    link_key = settings.ratel_link_api_key
    app.state.phone_speed_client = (
        RatelLinkClient(settings.ratel_link_base_url, link_key.get_secret_value(), timeout=0.5)
        if link_key is not None
        else None
    )

    @contextmanager
    def purchase_scope() -> Iterator[PurchaseRepositories]:
        attempted: tuple[int, str] | None = None
        client = app.state.phone_speed_client
        try:
            with app.state.session_factory() as session, session.begin():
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

                yield PurchaseRepositories(
                    purchases=SqlPurchaseRepository(session),
                    ledger=SqlLedgerRepository(session),
                    sms=SqlCustomerSmsRepository(session),
                    apply_plan_sale=apply_plan_sale,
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
                    with app.state.session_factory() as repair, repair.begin():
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

    app.state.purchase_scope = purchase_scope

    # Data back right after a purchase, not at the next rating run (services/rating_job.py). Off
    # (a no-op) where RatelLink is not configured; the rating job then restores the line as before.
    def restore_line_now(line_id: int, now: datetime) -> bool:
        key = settings.ratel_link_api_key
        if key is None:
            return False

        @contextmanager
        def rating_scope() -> Iterator[SqlRatingRepository]:
            with app.state.session_factory() as session, session.begin():
                yield SqlRatingRepository(session)

        @contextmanager
        def lines_scope() -> Iterator[SqlLinesRepository]:
            with app.state.session_factory() as session:
                yield SqlLinesRepository(session)

        client = RatelLinkClient(settings.ratel_link_base_url, key.get_secret_value())
        control = LifecycleLineControl(lines_scope, client)
        return restore_after_purchase(rating_scope, control, line_id, now)

    changes = GateChanges()
    app.state.gate_changes = changes

    def after_purchase(line_id: int, now: datetime) -> bool:
        # Both purchase handlers call this only for a newly committed sale. Wait for
        # restoration to commit before waking the gate. A wake-up never grants data.
        restored = restore_line_now(line_id, now)
        changes.purchased()
        return restored

    app.state.restore_line_now = after_purchase

    # The NIN check (services/nin_check.py): off (None) until BIA_API_KEY is set.
    bia_key = settings.bia_api_key_value
    app.state.nin_lookup = None if bia_key is None else BiaClient(settings.bia_base_url, bia_key)

    @contextmanager
    def prepaid_scope() -> Iterator[PrepaidRepositories]:
        # One transaction per call or text decision: the line is locked, so two calls or texts from
        # one line take turns over its balance (ADR 0013).
        with app.state.session_factory() as session, session.begin():
            yield PrepaidRepositories(
                prepaid=SqlPrepaidRepository(session),
                ledger=SqlLedgerRepository(session),
                catalogue=SqlCatalogueRepository(session),
            )

    app.state.prepaid_scope = prepaid_scope

    @contextmanager
    def voucher_admin_scope() -> Iterator[VoucherAdminRepositories]:
        with app.state.session_factory() as session, session.begin():
            yield VoucherAdminRepositories(
                admin=SqlVoucherAdminRepository(session),
                vouchers=SqlVoucherRepository(session),
                catalogue=SqlCatalogueRepository(session),
            )

    app.state.voucher_admin_scope = voucher_admin_scope

    # The network page (ADR 0014). A typo in NETWORK_SITES stops the app here, not on the page.
    parse_sites(settings.network_sites)

    @contextmanager
    def network_scope() -> Iterator[SqlNetworkRepository]:
        # One transaction per report: the report and the eNB states it changes go together.
        with app.state.session_factory() as session, session.begin():
            yield SqlNetworkRepository(session)

    app.state.network_scope = network_scope

    @contextmanager
    def payment_scope() -> Iterator[PaymentRepositories]:
        # One transaction per step; the step commits on a normal return (refusals included).
        with app.state.session_factory() as session, session.begin():
            yield PaymentRepositories(
                payments=SqlPaymentRepository(session),
                ledger=SqlLedgerRepository(session),
                lines=SqlLineLookup(session),
                sms=SqlCustomerSmsRepository(session),
            )

    app.state.payment_scope = payment_scope
    secret = settings.paystack_secret_key_value
    app.state.payment_gateway = (
        PaystackGateway(secret, base_url=settings.paystack_base_url) if secret else None
    )

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict[str, str]:
        # Liveness only: the process is up. Whether it can do its job is /readyz.
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    async def readyz() -> JSONResponse:
        # Readiness (app/readiness.py): database, migrations, Redis, the RatelLink key. It says
        # only ready or not; the reason is in the log. The proxy does not forward this route.
        result = await run_in_threadpool(
            readiness.check, app.state.settings, app.state.engine, app.state.redis
        )
        return JSONResponse(
            status_code=200 if result.ready else 503,
            content={"status": "ready" if result.ready else "unavailable"},
            headers={"Cache-Control": "no-store"},
        )

    @app.middleware("http")
    async def _handle_options(request: Request, call_next: Any) -> Response:
        if request.method == "OPTIONS" and request.url.path == "/v1/network/reports":
            return Response(status_code=200, headers={"Allow": "POST, PUT, OPTIONS"})
        # The two RatelMeter paths that take both a GET and a POST list both in `Allow`.
        if request.method == "OPTIONS" and request.url.path in ("/v1/usage", "/v1/calls"):
            return Response(status_code=200, headers={"Allow": "GET, POST, OPTIONS"})
        return cast(Response, await call_next(request))

    # Network access rules (RatelDesk and API only over the WireGuard VPN; RatelPay and the
    # payment webhook are the only public paths) are enforced at the reverse proxy and
    # documented in deploy/bss-app/README.md.
    app.include_router(staff_router)
    app.include_router(staff_accounts_router)
    app.include_router(audit_log_router)
    # Before the desk router: /v1/lines/lookup must be tried before /v1/lines/{line_id}.
    app.include_router(bss_lines_router)
    app.include_router(desk_router)
    app.include_router(desk_reads_router)
    app.include_router(interconnect_desk)
    app.include_router(interconnect_gateway, dependencies=[Depends(require_pay_key)])
    app.include_router(stock_router)
    app.include_router(kyc_router)
    app.include_router(nin_check_router)
    app.include_router(reports_router)
    app.include_router(bss_money_router)
    app.include_router(money_desk_router)
    app.include_router(voucher_batches_router)
    app.include_router(purchases_router)
    app.include_router(grants_router)
    app.include_router(payments_router)
    app.include_router(bundles_router)
    app.include_router(pay_lines_router)
    app.include_router(catalogue_router)
    app.include_router(meter_api_router)
    app.include_router(data_gate_router)
    app.include_router(network_router)
    app.include_router(attachment_router)
    return app
