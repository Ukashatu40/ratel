"""Every /v1 route of the app needs a credential: a staff session, an API key, or a network
VM's collector key (ADR 0014).

This walks the real app's routes, so a route added later without protection fails the build,
whoever adds it and however. (RatelLink has the same test for its own app.)
"""

from __future__ import annotations

from fastapi.dependencies.models import Dependant

from app.bss_lines.api.data_gate import require_meter_key
from app.bss_lines.api.deps import current_staff
from app.bss_money.api.attachments import require_connection_key
from app.bss_money.api.dependencies import require_pay_key
from app.main import create_app
from app.meter_api.api.dependencies import require_api_key
from app.network_watch.api.routes import require_collector_key
from tests.route_walk import effective_routes

PROTECTION = {
    current_staff,
    require_pay_key,
    require_connection_key,
    require_api_key,
    require_collector_key,
    require_meter_key,  # the RatelMeter key, for core-up's data gate list (ADR 0016)
}
# Public on purpose: liveness; readiness (a monitor has no key; it answers only ready or not, and
# the proxy does not forward it); sign-in (it is how a session starts); sign-out (ends one, and is
# harmless without one); choosing a password (the one-time setup code is the credential, ADR 0020).
ALLOWLIST = {"/healthz", "/readyz", "/v1/auth/login", "/v1/auth/logout", "/v1/auth/password"}


def _protected(dependant: Dependant) -> bool:
    return any(d.call in PROTECTION or _protected(d) for d in dependant.dependencies)


def test_every_route_is_protected_or_allowlisted() -> None:
    problems = []
    for route in effective_routes(create_app()):
        where = f"{sorted(route.methods)} {route.path}"
        if route.path in ALLOWLIST:
            continue
        if not route.is_api_route or route.dependant is None or not _protected(route.dependant):
            problems.append(where)
    assert problems == []


def test_the_allowlist_names_only_routes_that_exist() -> None:
    assert ALLOWLIST <= {r.path for r in effective_routes(create_app())}
