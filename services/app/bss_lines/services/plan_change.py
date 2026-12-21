"""Move a line to another plan (POST /v1/lines/{line_id}/plan).

A line's plan was fixed when the SIM was sold: "Renew plan" could only buy the same plan again, so
a customer could never move up or down, and a line whose plan was retired could never renew. This
changes which plan the line is on. It moves no money and gives no data: buying the new plan is the
ordinary purchase that follows.

What the plan decides, and so what changes with it:
- the plan "Renew plan" and automatic renewal buy;
- the line's speeds. RatelLink is told now when the line's state has speeds of its own (active, or
  out of data on a plan that slows); the phone gets them at its next attach, like every other
  change. In the other states nothing is sent: bringing the line back (restore, reinstate,
  activate) already sends the plan's speeds, which are then the new plan's;
- what happens when the data runs out (stop or slow), from now on. A line that is out of data on a
  plan that slows and moves to a plan that stops loses the slow data at once: the data gate reads
  the line's plan.

RatelLink is told first: if it refuses, nothing changes here. Only a plan on sale can be chosen.
Every real change is in the line's history (from and to are the line's own state, the reason names
both plans).
"""

from __future__ import annotations

import logging
from typing import Protocol

from app.bss_lines.domain.state_machine import DataMode, LineState
from app.bss_lines.models.lines import Line, Plan
from app.bss_lines.services.ratel_link_client import RatelLinkError
from common.logging import log_event

log = logging.getLogger("ratel.bss.lines")


class PlanChangeLines(Protocol):
    def get(self, line_id: int) -> Line | None: ...

    def get_plan(self, plan_id: int) -> Plan | None: ...

    def save(self, line: Line) -> None: ...

    def add_audit(
        self, *, line_id: int, from_state: str, to_state: str, actor: str, reason: str
    ) -> None: ...

    def commit(self) -> None: ...


class SpeedClient(Protocol):
    def data(
        self,
        imsi: str,
        *,
        mode: str,
        speed_ul_mbps: float | None,
        speed_dl_mbps: float | None,
        idempotency_key: str,
    ) -> None: ...


class LineNotFound(Exception):
    """No such line."""


class LineTerminated(Exception):
    """A terminated line is over; there is no plan to move it to."""


class PlanNotFound(Exception):
    """No such plan."""


class PlanNotOnSale(Exception):
    """The plan is retired. Nothing was changed."""


class PlanHasNoSlowSpeeds(Exception):
    """The plan says data slows when it runs out but holds no slow speeds (bad stored data)."""


def speeds_to_send(state: str, plan: Plan) -> tuple[DataMode, float, float] | None:
    """What RatelLink must hold for a line in `state` on `plan`. None: nothing to send now."""
    if state == LineState.ACTIVE.value:
        return DataMode.FULL, plan.speed_ul_mbps, plan.speed_dl_mbps
    if state == LineState.OUT_OF_DATA.value and plan.on_exhaustion == "slow":
        if plan.slow_ul_mbps is None or plan.slow_dl_mbps is None:
            raise PlanHasNoSlowSpeeds
        return DataMode.SLOW, plan.slow_ul_mbps, plan.slow_dl_mbps
    return None


def change_plan(
    lines: PlanChangeLines,
    client: SpeedClient,
    line_id: int,
    *,
    plan_id: int,
    actor: str,
    idempotency_key: str,
) -> bool:
    """True if the line moved to another plan. A line already on the plan is left as it is.

    Raises LineNotFound, LineTerminated, PlanNotFound, PlanNotOnSale, PlanHasNoSlowSpeeds and the
    client's error.
    """
    line = lines.get(line_id)
    if line is None:
        raise LineNotFound
    if line.state == LineState.TERMINATED.value:
        raise LineTerminated
    if line.plan_id == plan_id:
        return False  # also the answer to a repeat of a change that was made
    plan = lines.get_plan(plan_id)
    if plan is None:
        raise PlanNotFound
    if plan.state != "on_sale":
        raise PlanNotOnSale

    to_send = speeds_to_send(line.state, plan)
    if to_send is not None:
        mode, up, down = to_send
        client.data(
            line.imsi,
            mode=mode.value,
            speed_ul_mbps=up,
            speed_dl_mbps=down,
            idempotency_key=idempotency_key,
        )

    _record_change(lines, line, plan, actor)
    record_renewal(lines, line, plan, actor, False)
    lines.commit()
    log_event(
        log,
        logging.INFO,
        "line.plan.changed",
        plan_id=plan.plan_id,
        told_network=to_send is not None,
    )
    return True


def _record_change(lines: PlanChangeLines, line: Line, plan: Plan, actor: str) -> None:
    """Desk and phone sales share the same line update and history. The caller commits."""
    old_name = line.plan.name
    line.plan = plan
    lines.save(line)
    lines.add_audit(
        line_id=line.line_id,
        from_state=line.state,
        to_state=line.state,
        actor=actor,
        reason=f"plan changed from {old_name} to {plan.name}",
    )


def record_renewal(
    lines: PlanChangeLines, line: Line, plan: Plan, actor: str, enabled: bool
) -> None:
    """Invalidate old confirmations even for a same-plan purchase or a repeated STOP."""
    price = plan.price_kobo if enabled else None
    line.renewal_version = (line.renewal_version or 0) + 1
    if line.renewal_price_kobo != price:
        line.renewal_price_kobo = price
        choice = f"ON at {price} kobo" if enabled else "OFF"
        lines.add_audit(
            line_id=line.line_id,
            from_state=line.state,
            to_state=line.state,
            actor=actor,
            reason=f"Auto-renewal {choice} for {plan.name}",
        )
    lines.save(line)


def stage_plan_sale(
    lines: PlanChangeLines, line_id: int, plan_id: int, actor: str, auto_renew: bool
) -> bool:
    """Stage the already checked sale under the purchase lock. Return whether to push speeds.

    A depleted or expired line gets full speeds through the normal post-purchase restore.
    Applying a slow profile in between would be wrong. Never activate or detach an active SIM.
    """
    line = lines.get(line_id)
    plan = lines.get_plan(plan_id)
    if line is None or plan is None or plan.state != "on_sale":
        raise PlanNotOnSale
    if actor.startswith("staff:") and line.plan_id != plan_id:
        raise PlanNotOnSale
    record_renewal(lines, line, plan, actor, auto_renew)
    if line.plan_id == plan_id:
        return False
    send = line.state == LineState.ACTIVE and speeds_to_send(
        line.state, line.plan
    ) != speeds_to_send(line.state, plan)
    _record_change(lines, line, plan, actor)
    return send


def sync_active_speed(
    lines: PlanChangeLines, client: SpeedClient | None, line_id: int, key: str
) -> None:
    """Read the current plan under the line lock, including when repairing a lost reply."""
    line = lines.get(line_id)
    if line is None or line.state != LineState.ACTIVE:
        return
    if client is None:
        raise RatelLinkError("No data speed client configured", status=503)
    client.data(
        line.imsi,
        mode=DataMode.FULL.value,
        speed_ul_mbps=line.plan.speed_ul_mbps,
        speed_dl_mbps=line.plan.speed_dl_mbps,
        idempotency_key=key,
    )
