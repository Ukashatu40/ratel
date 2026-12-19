"""Switch a line's router mode on or off (POST /v1/lines/{imsi}/router-mode), ADR 0019.

Some fixed wireless routers (desk phones with WiFi) attach without naming an APN and then ask for
the data APN again for their WiFi. The core refuses a second session on one APN, so their WiFi
never gets internet. On a router line the subscriber document starts with an attach-only session
(its own address from RATEL_LINK_ATTACH_POOL, no internet: core-up drops it), so the attach lands
there and the router's own request opens the data session on the line's usual address. Metering
and the data gate see only that address, as for any line.

On an active line the change is written to the subscriber document at once and reaches the phone at
its next attach. On a provisioned line only the flag is recorded: activation writes the session.
Repeated calls change nothing but still repair the document. Only a real change is audited.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from common.logging import log_event
from common.timeutil import utc_now
from ratel_link.domain.line_state import LineState
from ratel_link.domain.subscriber import ATTACH_APN, attach_session
from ratel_link.repositories.ports import (
    LineStateRepository,
    SimKeyRepository,
    SubscriberRepository,
)
from ratel_link.services.audit_log import AuditLog
from ratel_link.services.data_mode import SubscriberMissingError
from ratel_link.services.ip_allocation import IpAllocator
from ratel_link.services.line_activation import RouterModeUnavailableError, UnknownSimError
from ratel_link.services.line_audit import audit_view

log = logging.getLogger("ratel.link.lines")


class RouterModeService:
    def __init__(
        self,
        sims: SimKeyRepository,
        subscribers: SubscriberRepository,
        lines: LineStateRepository,
        attach_allocator: IpAllocator | None,
        audit: AuditLog,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._sims = sims
        self._subscribers = subscribers
        self._lines = lines
        self._attach_allocator = attach_allocator
        self._audit = audit
        self._now = now

    def set_router_mode(self, imsi: str, enabled: bool, api_key_id: str) -> None:
        """Raises UnknownSimError, RouterModeUnavailableError (no attach pool configured) and
        SubscriberMissingError (an active line whose document is gone: activate it again)."""
        if self._attach_allocator is None:
            raise RouterModeUnavailableError
        state = self._lines.get(imsi)
        if state is None:
            if not self._sims.exists(imsi):
                raise UnknownSimError
            state = LineState(imsi=imsi, status="provisioned", updated_at=self._now())

        if state.status == "active":
            if enabled:
                attach_ip = self._attach_allocator.allocate(imsi)
                if not self._subscribers.set_attach_session(imsi, attach_session(attach_ip)):
                    raise SubscriberMissingError
                rest = tuple(apn for apn in state.apns if apn != ATTACH_APN)
                new = replace(
                    state, router_mode=True, attach_ip=attach_ip, apns=(ATTACH_APN, *rest)
                )
            else:
                if not self._subscribers.remove_attach(imsi):
                    raise SubscriberMissingError
                self._attach_allocator.release(imsi)
                rest = tuple(apn for apn in state.apns if apn != ATTACH_APN)
                new = replace(state, router_mode=False, attach_ip=None, apns=rest)
        else:
            if not enabled:
                self._attach_allocator.release(imsi)
            new = replace(state, router_mode=enabled, attach_ip=None)

        if replace(new, updated_at=state.updated_at) == state and self._lines.get(imsi) is not None:
            log_event(log, logging.INFO, "line.router_mode.unchanged", api_key_id=api_key_id)
            return
        new = replace(new, updated_at=self._now())
        before = self._lines.get(imsi)
        self._lines.put(new)
        self._audit.append(
            "line.router_mode", imsi, audit_view(before), audit_view(new), api_key_id
        )
        log_event(
            log, logging.INFO, "line.router_mode.changed", api_key_id=api_key_id, enabled=enabled
        )
