"""A wake-up only asks the existing gate writer to reconcile its authoritative inputs."""

from unittest.mock import Mock

import httpx
import pytest

from services.meter_agent.gate.watch import GateWatch, refresh_loop

BASE = "https://meter.example.test"
CURSOR = "b" * 32 + "-1"


def test_watch_tracks_cursor_across_timeouts_purchases_and_restarts() -> None:
    watcher = GateWatch(BASE, "example")
    cursors = [CURSOR, CURSOR, "b" * 32 + "-3", "a" * 32 + "-0"]
    seen = []

    def response(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/data-blocks"
        assert request.headers["Authorization"] == "Bearer example"
        seen.append(request.url.params["watch"])
        return httpx.Response(204, headers={"X-Ratel-Gate-Cursor": cursors[len(seen) - 1]})

    with httpx.Client(transport=httpx.MockTransport(response)) as client:
        for expected in [True, False, True, True]:
            assert watcher.poll(client)
            assert watcher.wake.is_set() == expected
            watcher.wake.clear()
    assert seen == ["start", *cursors[:-1]]


@pytest.mark.parametrize("status", [200, 204, 401, 503])
def test_old_server_errors_and_malformed_cursors_do_not_wake(status: int) -> None:
    watcher = GateWatch(BASE, "example")
    client = Mock()
    client.get.return_value = httpx.Response(status, headers={"X-Ratel-Gate-Cursor": "bad"})
    assert not watcher.poll(client)
    assert not watcher.wake.is_set()


def test_early_refresh_preserves_deadline_and_wake_during_a_failed_tick(monkeypatch) -> None:
    clock = 0.0
    times = []
    watcher = GateWatch(BASE, "example")
    monkeypatch.setattr("services.meter_agent.gate.watch.time.monotonic", lambda: clock)

    def wait(timeout: float) -> bool:
        nonlocal clock
        if not watcher.wake.is_set():
            clock += timeout
        if clock == 8:
            watcher.wake.set()
        return watcher.wake.is_set()

    def refresh() -> None:
        times.append(clock)
        if len(times) == 2:
            watcher.wake.set()
            watcher.wake.set()
            raise RuntimeError("temporary failure")

    monkeypatch.setattr(watcher.wake, "wait", wait)
    refresh_loop(refresh, 30, watcher, lambda: len(times) < 5 and clock <= 61)
    assert times == [0, 8, 8, 30, 60]
