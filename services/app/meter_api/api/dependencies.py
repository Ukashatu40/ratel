"""FastAPI dependencies for the meter_api module."""

from __future__ import annotations

import hmac
import logging
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from common.errors import ApiError

from ..repositories.ports import CallRepository, UsageRepository
from ..repositories.sql import SqlCallRepository, SqlUsageRepository

log = logging.getLogger("ratel.meter.auth")


def require_api_key(
    request: Request,
    authorization: Annotated[str | None, Header(alias="Authorization")] = None,
) -> str:
    """Validate Bearer API key according to contracts/openapi.yaml."""
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(
            401,
            "unauthorized",
            "Invalid or missing API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise ApiError(
            401,
            "unauthorized",
            "Invalid or missing API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings = getattr(request.app.state, "settings", None)
    expected_key = getattr(settings, "meter_api_key_value", None)
    if expected_key is None:
        # No key is configured, so no caller can be right. Never fall back to a built-in key.
        log.error("meter_api.key_not_configured")
        raise ApiError(
            401,
            "unauthorized",
            "Invalid or missing API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Constant-time comparison. The only accepted token is the configured key.
    is_valid = hmac.compare_digest(token.encode(), expected_key.encode())

    if not is_valid:
        raise ApiError(
            401,
            "unauthorized",
            "Invalid or missing API key.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return token


def now_utc(request: Request) -> datetime:
    """The time for this request. Tests set `app.state.clock`; they never sleep."""
    clock = getattr(request.app.state, "clock", None)
    return clock() if clock is not None else datetime.now(UTC)


def get_db_session(request: Request) -> Iterator[Session]:
    """Yield a database session from app.state.session_factory."""
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        raise RuntimeError("Database session factory is not configured on app.state")
    with factory() as session, session.begin():
        yield session


def get_usage_repository(
    session: Annotated[Session, Depends(get_db_session)],
) -> UsageRepository:
    """Provide a UsageRepository instance bound to the active session."""
    return SqlUsageRepository(session)


def get_call_repository(
    session: Annotated[Session, Depends(get_db_session)],
) -> CallRepository:
    """Provide a CallRepository instance bound to the active session."""
    return SqlCallRepository(session)


def single_valued_query(request: Request) -> None:
    """Refuse a query parameter given more than once (422).

    FastAPI reads a scalar query parameter from the last of its values and ignores the others, so
    `?from=1&from=2` would be answered as if only `from=2` had been sent. Every parameter of these
    routes is a single value; a repeated one is a malformed request (found by Schemathesis on
    2026-12-05: `GET /v1/calls` answered 200 to five `from` values).
    """
    seen: set[str] = set()
    for key, _ in request.query_params.multi_items():
        if key in seen:
            raise ApiError(
                422, "validation_error", f"Query parameter '{key}' is given more than once."
            )
        seen.add(key)
