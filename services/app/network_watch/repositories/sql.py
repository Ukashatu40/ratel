"""PostgreSQL (and SQLite in tests) storage for the network page."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.network_watch.domain.registrations import RegistrationWatch, from_json, to_json
from app.network_watch.domain.reports import EnbState, Host, Report, ServiceState
from app.network_watch.models.reports import NetworkEnb, NetworkReport
from app.network_watch.repositories.ports import StoredReport


def _utc(value: datetime) -> datetime:
    # SQLite gives naive datetimes back; they were written in UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _report(row: NetworkReport) -> StoredReport:
    body = json.loads(row.body)
    enbs = body.get("enbs")
    report = Report(
        host=Host(row.host),
        taken_at=_utc(row.taken_at),
        counters={str(k): (None if v is None else int(v)) for k, v in body["counters"].items()},
        services=tuple(ServiceState(s["name"], s["state"]) for s in body["services"]),
        enbs=None if enbs is None else frozenset(enbs),
    )
    return StoredReport(report, _utc(row.received_at), from_json(body.get("watch")))


class SqlNetworkRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def report_of(self, host: Host, lock: bool = False) -> StoredReport | None:
        query = select(NetworkReport).where(NetworkReport.host == host.value)
        if lock:
            query = query.with_for_update()
        row = self._session.scalars(query).one_or_none()
        return None if row is None else _report(row)

    def save_report(
        self, report: Report, received_at: datetime, watch: RegistrationWatch | None = None
    ) -> None:
        body = json.dumps(
            {
                "counters": report.counters,
                "services": [{"name": s.name, "state": s.state} for s in report.services],
                "enbs": None if report.enbs is None else sorted(report.enbs),
                "watch": to_json(watch),
            },
            sort_keys=True,
        )
        row = self._session.get(NetworkReport, report.host.value)
        if row is None:
            self._session.add(
                NetworkReport(
                    host=report.host.value,
                    taken_at=report.taken_at,
                    received_at=received_at,
                    body=body,
                )
            )
        else:
            row.taken_at, row.received_at, row.body = report.taken_at, received_at, body
        self._session.flush()

    def reports(self) -> Sequence[StoredReport]:
        return [_report(r) for r in self._session.scalars(select(NetworkReport))]

    def enbs(self, lock: bool = False) -> dict[str, EnbState]:
        query = select(NetworkEnb)
        if lock:
            query = query.with_for_update()
        return {
            r.address: EnbState(
                r.address, r.up, _utc(r.since), None if r.last_seen is None else _utc(r.last_seen)
            )
            for r in self._session.scalars(query)
        }

    def save_enbs(self, states: Sequence[EnbState]) -> None:
        for state in states:
            row = self._session.get(NetworkEnb, state.address)
            if row is None:
                self._session.add(
                    NetworkEnb(
                        address=state.address,
                        up=state.up,
                        since=state.since,
                        last_seen=state.last_seen,
                    )
                )
            else:
                row.up, row.since, row.last_seen = state.up, state.since, state.last_seen
        self._session.flush()
