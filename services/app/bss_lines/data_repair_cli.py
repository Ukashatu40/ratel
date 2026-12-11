"""Give back the data APN that the old expiry rule removed (ADR 0016, rollout step 5).

Run by a person on bss-app, once, after the data gate on core-up is in `enforce` mode and the
release that stops removing the APN is deployed. Never by a timer.

    python -m app.bss_lines.data_repair_cli            what it would do (counts only)
    python -m app.bss_lines.data_repair_cli --apply    do it

Every line in service (active, out of data, expired) gets RatelLink `/data` with its plan's speeds:
`slow` for a line out of data on a plan that slows, `full` for the rest. RatelLink puts the data
session back where it is missing and changes nothing where it is right, so the command is safe to
repeat. Expired lines and lines out of data on a plan that stops get the APN back but no internet:
the data gate blocks them. Do not run it while the gate is `off` or `report`, or those lines browse
free. Lines not in service are left alone; a line deleted from the HSS (suspended or terminated by
the old rules) comes back when a plan is bought.

Prints counts and line ids, never an IMSI or a number. Exit 0: done (or nothing to do). Exit 1: at
least one line was refused by RatelLink (listed; run again after looking). Exit 2: could not run.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol, TextIO

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.bss_lines.domain.data_gate import REPAIRABLE_STATES, repair_mode
from app.bss_lines.domain.state_machine import DataMode
from app.bss_lines.models.lines import Line, Plan
from app.bss_lines.services.ratel_link_client import RatelLinkClient, RatelLinkError
from app.config import Settings
from app.db import make_engine, session_factory
from common.logging import configure_logging, log_event

log = logging.getLogger("ratel.bss.lines.data_repair")


class DataClient(Protocol):
    def data(
        self,
        imsi: str,
        *,
        mode: str,
        speed_ul_mbps: float | None,
        speed_dl_mbps: float | None,
        idempotency_key: str,
    ) -> None: ...


@dataclass(frozen=True)
class RepairTarget:
    line_id: int
    imsi: str
    state: str
    mode: DataMode
    speed_ul_mbps: float
    speed_dl_mbps: float


def read_targets(session: Session) -> list[RepairTarget]:
    rows = session.execute(
        select(
            Line.line_id,
            Line.imsi,
            Line.state,
            Plan.on_exhaustion,
            Plan.speed_ul_mbps,
            Plan.speed_dl_mbps,
            Plan.slow_ul_mbps,
            Plan.slow_dl_mbps,
        )
        .join(Plan, Plan.plan_id == Line.plan_id)
        .where(Line.state.in_(REPAIRABLE_STATES))
        .order_by(Line.line_id)
    ).all()
    targets: list[RepairTarget] = []
    for line_id, imsi, state, on_exhaustion, ul, dl, slow_ul, slow_dl in rows:
        mode = repair_mode(state, on_exhaustion)
        if mode is None:
            continue
        if mode is DataMode.SLOW:
            if slow_ul is None or slow_dl is None:
                # A plan that slows with no slow speeds: give it full speeds rather than nothing.
                mode = DataMode.FULL
            else:
                ul, dl = slow_ul, slow_dl
        targets.append(RepairTarget(line_id, imsi, state, mode, ul, dl))
    return targets


def repair(
    targets: Iterable[RepairTarget],
    client: DataClient,
    *,
    apply: bool,
    stamp: str,
    out: TextIO,
) -> int:
    targets = list(targets)
    plan = Counter((t.state, t.mode.value) for t in targets)
    for (state, mode), count in sorted(plan.items()):
        out.write(f"{state:<12} -> /data {mode:<4}  {count} line(s)\n")
    if not targets:
        out.write("nothing to do\n")
        return 0
    if not apply:
        out.write("dry run: nothing sent. Run again with --apply (gate must be in enforce).\n")
        return 0
    done = 0
    refused: list[tuple[int, str]] = []
    for t in targets:
        try:
            client.data(
                t.imsi,
                mode=t.mode.value,
                speed_ul_mbps=t.speed_ul_mbps,
                speed_dl_mbps=t.speed_dl_mbps,
                idempotency_key=f"data-repair-{t.line_id}-{stamp}",
            )
        except RatelLinkError as exc:
            refused.append((t.line_id, str(exc.status) if exc.status else "no answer"))
            continue
        done += 1
    out.write(f"done: {done} line(s)\n")
    for line_id, status in refused:
        out.write(f"refused: line {line_id} (RatelLink {status})\n")
    log_event(log, logging.INFO, "data_repair.finished", done=done, refused=len(refused))
    return 1 if refused else 0


def main(argv: Sequence[str] | None = None, *, client: DataClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="data_repair_cli")
    parser.add_argument("--apply", action="store_true", help="send the changes (default: count)")
    args = parser.parse_args(argv)
    settings = Settings()
    configure_logging(settings.log_level, stream=sys.stderr)
    if client is None:
        key = settings.ratel_link_api_key
        if key is None:
            sys.stderr.write("could not run: RATEL_LINK_API_KEY is not set\n")
            return 2
        client = RatelLinkClient(settings.ratel_link_base_url, key.get_secret_value())
    engine = make_engine(settings.database_url.get_secret_value())
    try:
        with session_factory(engine)() as session:
            targets = read_targets(session)
    except SQLAlchemyError as exc:
        # Type only: a driver message can carry the database host and user.
        sys.stderr.write(f"could not run: database error ({type(exc).__name__})\n")
        return 2
    finally:
        engine.dispose()
    stamp = datetime.now(UTC).strftime("%Y%m%d%H%M%S")
    return repair(targets, client, apply=args.apply, stamp=stamp, out=sys.stdout)


if __name__ == "__main__":
    sys.exit(main())
