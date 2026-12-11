"""What the network page's services need from storage (ADR 0014)."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from app.network_watch.domain.registrations import RegistrationWatch
from app.network_watch.domain.reports import EnbState, Host, Report


@dataclass(frozen=True)
class StoredReport:
    report: Report
    received_at: datetime
    # voice only: the registrations watch kept with its report (domain/registrations.py)
    watch: RegistrationWatch | None = None


class NetworkRepository(Protocol):
    def report_of(self, host: Host, lock: bool = False) -> StoredReport | None: ...

    def save_report(
        self, report: Report, received_at: datetime, watch: RegistrationWatch | None = None
    ) -> None: ...

    def reports(self) -> Sequence[StoredReport]: ...

    def enbs(self, lock: bool = False) -> dict[str, EnbState]: ...

    def save_enbs(self, states: Sequence[EnbState]) -> None: ...


NetworkScope = Callable[[], AbstractContextManager[NetworkRepository]]
