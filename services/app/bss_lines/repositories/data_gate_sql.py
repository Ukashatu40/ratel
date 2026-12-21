"""The lines whose internet is stopped (ADR 0016), read from PostgreSQL."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.bss_lines.domain.data_gate import GATED_STATES, data_stopped
from app.bss_lines.models.lines import Line, Plan, WelcomeWindow


def stopped_imsis(session: Session) -> list[str]:
    """The IMSIs of every line whose data is stopped, sorted, each once."""
    rows = session.execute(
        select(Line.imsi, Line.state, Plan.on_exhaustion)
        .join(Plan, Plan.plan_id == Line.plan_id)
        .where(Line.state.in_(GATED_STATES))
    ).all()
    stopped = {imsi for imsi, state, on_exhaustion in rows if data_stopped(state, on_exhaustion)}
    # Waiting is a data-only hold. Neither HSS nor IMS provisioning changes.
    pending = session.scalars(
        select(Line.imsi)
        .join(WelcomeWindow)
        .where(
            WelcomeWindow.started_at.is_(None),
            Line.state == "active",
            WelcomeWindow.paid_before_attach.is_(False),
        )
    )
    return sorted(stopped.union(pending))
