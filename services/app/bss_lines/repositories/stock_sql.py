"""Put SIMs and numbers into stock, count them, and read them for RatelDesk's Stock tab.

Used by the stock command on bss-app and by the Stock tab's routes (api/stock.py), which share the
same rules: loading is all or nothing, and what is already in stock exactly as given is skipped.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import and_, case, func, select, true, type_coerce
from sqlalchemy.orm import Session

from app.bss_lines.domain.stock import SimEntry
from app.bss_lines.models.lines import Number, Sim


class StockConflict(Exception):
    """A SIM in the file clashes with one in stock (an ICCID with another IMSI, or the reverse).

    Carries no value: the identifiers stay out of messages. Nothing was loaded.
    """


@dataclass(frozen=True)
class Loaded:
    added: int
    skipped: int  # already in stock exactly as in the file

    @property
    def detail(self) -> str:
        """For the audit log: counts, never an identifier."""
        return f"{self.added} added, {self.skipped} already in stock"


class SqlStockLoader:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add_sims(self, entries: list[SimEntry]) -> Loaded:
        iccids = [e.iccid for e in entries]
        imsis = [e.imsi for e in entries]
        by_iccid = {
            s.iccid: s for s in self._session.scalars(select(Sim).where(Sim.iccid.in_(iccids)))
        }
        by_imsi = {s.imsi: s for s in self._session.scalars(select(Sim).where(Sim.imsi.in_(imsis)))}
        added = skipped = 0
        for e in entries:
            same_iccid, same_imsi = by_iccid.get(e.iccid), by_imsi.get(e.imsi)
            if same_iccid is not None and same_iccid.imsi == e.imsi:
                skipped += 1
                continue
            if same_iccid is not None or same_imsi is not None:
                raise StockConflict
            self._session.add(Sim(iccid=e.iccid, imsi=e.imsi, batch=e.batch, state="in_stock"))
            added += 1
        return Loaded(added, skipped)

    def add_numbers(self, msisdns: list[str]) -> Loaded:
        have = set(self._session.scalars(select(Number.msisdn).where(Number.msisdn.in_(msisdns))))
        fresh = [m for m in msisdns if m not in have]
        self._session.add_all(Number(msisdn=m, state="available") for m in fresh)
        return Loaded(len(fresh), len(have))

    def summary(self) -> dict[str, dict[str, int]]:
        def count(model: type[Sim] | type[Number]) -> dict[str, int]:
            rows = self._session.execute(
                select(model.state, func.count()).group_by(model.state)
            ).all()
            return {state: n for state, n in rows}

        return {"sims": count(Sim), "numbers": count(Number)}


@dataclass(frozen=True)
class SimBatchRow:
    batch: str
    first_added: datetime
    total: int
    in_stock: int
    in_use: int


@dataclass(frozen=True)
class NumbersPage:
    items: list[tuple[str, str]]  # (msisdn, state)
    total: int  # matching numbers in the state asked for
    counts: dict[str, int]  # matching numbers per state, and "all"


NUMBER_STATES = ("available", "in_use", "quarantined")


class SqlStockReads:
    def __init__(self, session: Session) -> None:
        self._session = session

    def sim_counts(self) -> dict[str, int]:
        rows = self._session.execute(select(Sim.state, func.count()).group_by(Sim.state)).all()
        return {state: n for state, n in rows}

    def sim_batches(self, limit: int) -> list[SimBatchRow]:
        """Batches by when their first SIM came in, newest first."""
        # Typed, so SQLite gives a datetime back from an aggregate too (PostgreSQL does anyway).
        first = type_coerce(func.min(Sim.created_at), Sim.created_at.type)
        rows = self._session.execute(
            select(
                Sim.batch,
                first,
                func.count(),
                func.sum(case((Sim.state == "in_stock", 1), else_=0)),
                func.sum(case((Sim.state == "in_use", 1), else_=0)),
            )
            .group_by(Sim.batch)
            .order_by(first.desc(), Sim.batch)
            .limit(limit)
        ).all()
        return [SimBatchRow(b, _utc(at), n, int(s or 0), int(u or 0)) for b, at, n, s, u in rows]

    def numbers_page(self, contains: str, state: str | None, page: int, size: int) -> NumbersPage:
        """Numbers whose stored form contains `contains` (digits), by number, one page of them."""
        match = Number.msisdn.contains(contains, autoescape=True) if contains else true()
        per_state = dict(
            self._session.execute(
                select(Number.state, func.count()).where(match).group_by(Number.state)
            ).all()
        )
        counts = {s: int(per_state.get(s, 0)) for s in NUMBER_STATES}
        counts["all"] = sum(int(n) for n in per_state.values())
        where = match if state is None else and_(match, Number.state == state)
        items = self._session.execute(
            select(Number.msisdn, Number.state)
            .where(where)
            .order_by(Number.msisdn)
            .offset((page - 1) * size)
            .limit(size)
        ).all()
        total = counts["all"] if state is None else counts.get(state, 0)
        return NumbersPage([(m, s) for m, s in items], total, counts)


def _utc(moment: datetime) -> datetime:
    """SQLite gives back naive times; they were written in UTC."""
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
