"""Authenticated purchase notifications on the existing outbound data-blocks route."""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from threading import Event, Thread

import httpx

from common.logging import log_event

log = logging.getLogger("ratel.meter.gate")


class GateWatch:
    """One background long poll. Only the normal gate loop can write the firewall."""

    def __init__(self, base_url: str, api_key: str) -> None:
        self._url = f"{base_url.rstrip('/')}/v1/data-blocks"
        self._key = api_key
        self._cursor = "start"
        self.wake = Event()
        self.stop = Event()

    def poll(self, client: httpx.Client) -> bool:
        response = client.get(
            self._url,
            params={"watch": self._cursor},
            headers={"Authorization": f"Bearer {self._key}"},
            timeout=httpx.Timeout(20, connect=3),
        )
        cursor = response.headers.get("X-Ratel-Gate-Cursor", "")
        if response.status_code != 204 or not re.fullmatch(r"[0-9a-f]{32}-[0-9]+", cursor):
            # Older servers return a normal snapshot. Never treat it as a wake-up.
            return False
        if cursor != self._cursor:
            # Also reconcile on first contact and after server restarts. A purchase
            # may have landed between the initial full fetch and the first watch.
            self._cursor = cursor
            self.wake.set()
        return True

    def run(self) -> None:
        delay = 1
        with httpx.Client() as client:
            while not self.stop.is_set():
                try:
                    ok = self.poll(client)
                except httpx.HTTPError:
                    ok = False
                if not ok:
                    log_event(log, logging.WARNING, "meter.gate.watch_unavailable", retry=delay)
                    self.stop.wait(delay)
                    delay = min(30, delay * 2)
                    continue
                delay = 1
                # Coalesce a burst of purchases. Cap retries even if a proxy misbehaves.
                self.stop.wait(0.25)


def refresh_loop(
    refresh: Callable[[], None], interval: int, watch: GateWatch, running: Callable[[], bool]
) -> None:
    """Serialize refreshes. An early wake-up cannot postpone the next scheduled poll."""
    deadline = time.monotonic()
    while running():
        remaining = deadline - time.monotonic()
        if remaining > 0 and not watch.wake.wait(min(remaining, 0.5)):
            continue
        watch.wake.clear()
        if time.monotonic() >= deadline:
            deadline = time.monotonic() + interval
        else:
            log_event(log, logging.INFO, "meter.gate.refresh_requested")
        try:
            refresh()
        except Exception as exc:
            log_event(log, logging.ERROR, "meter.agent.tick_error", error_type=type(exc).__name__)


def watch_gate(
    refresh: Callable[[], None], interval: int, watch: GateWatch, running: Callable[[], bool]
) -> None:
    thread = Thread(target=watch.run, name="gate-watch", daemon=True)
    thread.start()
    try:
        refresh_loop(refresh, interval, watch, running)
    finally:
        watch.stop.set()
