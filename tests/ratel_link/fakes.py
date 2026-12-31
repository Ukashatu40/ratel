"""In-memory stand-ins for RatelLink's key provider and repositories. Test code only.

Production code never imports this module (tests/architecture enforces it).
"""

from __future__ import annotations

import copy
import os
from collections.abc import Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from common.timeutil import utc_now
from ratel_link.domain.api_keys import ApiKeyRecord
from ratel_link.domain.audit import AuditEntry
from ratel_link.domain.ip_pool import IpAllocation
from ratel_link.domain.line_state import LineState
from ratel_link.domain.sim_keys import SimKeyDocument
from ratel_link.domain.subscriber import ATTACH_APN, DATA_APN, DATA_APN_NAMES, OLD_DATA_APN
from ratel_link.security.key_provider import KEY_BYTES, KeyUnavailableError


class StaticKeyProvider:
    """Holds keys in memory. Keys are random per test run, never committed."""

    def __init__(self, keys: dict[str, bytes] | None = None, current: str = "1") -> None:
        self._keys = keys if keys is not None else {current: os.urandom(KEY_BYTES)}
        self._current = current

    def current_key_id(self) -> str:
        return self._current

    def get_key(self, kid: str) -> bytes:
        try:
            return self._keys[kid]
        except KeyError:
            raise KeyUnavailableError("no key with that id is configured") from None

    def __repr__(self) -> str:
        return f"StaticKeyProvider(key_ids={sorted(self._keys)})"


class FakeClock:
    """A settable UTC clock, so tests move time without sleeping."""

    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or utc_now()

    def __call__(self) -> datetime:
        return self._now

    def advance(self, *, days: int = 0, seconds: int = 0) -> None:
        self._now += timedelta(days=days, seconds=seconds)


class InMemorySimKeyRepository:
    def __init__(self) -> None:
        self.documents: dict[str, SimKeyDocument] = {}

    def insert_if_absent(self, document: SimKeyDocument) -> bool:
        if document["imsi"] in self.documents:
            return False
        self.documents[document["imsi"]] = copy.deepcopy(document)
        return True

    def exists(self, imsi: str) -> bool:
        return imsi in self.documents

    def get(self, imsi: str) -> SimKeyDocument | None:
        found = self.documents.get(imsi)
        return copy.deepcopy(found) if found else None


class InMemoryApiKeyRepository:
    """Stores the same documents MongoDB would, so tests can inspect exactly what is persisted."""

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}

    def get(self, api_key_id: str) -> ApiKeyRecord | None:
        doc = self.documents.get(api_key_id)
        return None if doc is None else ApiKeyRecord.from_document(copy.deepcopy(doc))

    def list_all(self) -> list[ApiKeyRecord]:
        return [
            ApiKeyRecord.from_document(copy.deepcopy(d)) for _, d in sorted(self.documents.items())
        ]

    def insert(self, record: ApiKeyRecord) -> bool:
        if record.api_key_id in self.documents:
            return False
        self.documents[record.api_key_id] = copy.deepcopy(record.to_document())
        return True

    def replace(self, record: ApiKeyRecord) -> None:
        if record.api_key_id not in self.documents:
            raise KeyError(record.api_key_id)
        self.documents[record.api_key_id] = copy.deepcopy(record.to_document())


class InMemoryAuditLogRepository:
    def __init__(self) -> None:
        self.entries: list[AuditEntry] = []

    def insert(self, entry: AuditEntry) -> None:
        self.entries.append(copy.deepcopy(entry))


class InMemoryIpAllocationRepository:
    """Same rules as the MongoDB version: one record per address and per line, each claim atomic."""

    def __init__(self) -> None:
        self.by_ip: dict[str, IpAllocation] = {}
        self.claim_attempts = 0

    def find_by_imsi(self, imsi: str) -> IpAllocation | None:
        return next((a for a in self.by_ip.values() if a.imsi == imsi), None)

    def unavailable(self, hold_cutoff: datetime) -> set[str]:
        return {
            ip
            for ip, a in self.by_ip.items()
            if a.state == "active" or (a.released_at is not None and a.released_at > hold_cutoff)
        }

    def list_current(self, hold_cutoff: datetime) -> list[IpAllocation]:
        unavailable = self.unavailable(hold_cutoff)
        return [a for ip, a in self.by_ip.items() if ip in unavailable]

    def claim_free(self, ue_ip: str, imsi: str, now: datetime, hold_cutoff: datetime) -> bool:
        self.claim_attempts += 1
        if self.find_by_imsi(imsi) is not None:  # a line holds at most one address
            return False
        current = self.by_ip.get(ue_ip)
        if current is not None and not (
            current.state == "released"
            and current.released_at is not None
            and current.released_at <= hold_cutoff
        ):
            return False
        self.by_ip[ue_ip] = IpAllocation(ue_ip, imsi, "active", now)
        return True

    def reclaim(self, ue_ip: str, imsi: str, now: datetime) -> bool:
        current = self.by_ip.get(ue_ip)
        if current is None or current.imsi != imsi or current.state != "released":
            return False
        self.by_ip[ue_ip] = IpAllocation(ue_ip, imsi, "active", now)
        return True

    def release(self, imsi: str, now: datetime) -> bool:
        current = self.find_by_imsi(imsi)
        if current is None or current.state != "active":
            return False
        self.by_ip[current.ue_ip] = IpAllocation(
            current.ue_ip, imsi, "released", current.allocated_at, now
        )
        return True


class InMemoryLineStateRepository:
    def __init__(self) -> None:
        self.states: dict[str, LineState] = {}

    def get(self, imsi: str) -> LineState | None:
        return self.states.get(imsi)

    def put(self, state: LineState) -> None:
        self.states[state.imsi] = state

    def count_with_apn(self, name: str) -> int:
        return sum(1 for st in self.states.values() if name in st.apns)

    def rename_apn(self, old: str, new: str) -> int:
        changed = 0
        for imsi, st in self.states.items():
            if old in st.apns:
                apns = tuple(new if a == old else a for a in st.apns)
                self.states[imsi] = replace(st, apns=apns)
                changed += 1
        return changed


def _set_path(document: dict[str, Any], dotted: str, value: Any) -> None:
    """Set `a.b.c` inside nested dicts the way MongoDB's $set does, creating parents."""
    *parents, last = dotted.split(".")
    node = document
    for part in parents:
        node = node.setdefault(part, {})
    node[last] = value


class InMemorySubscriberRepository:
    """The core's `subscribers` collection, with the same effect as the targeted MongoDB updates.

    `documents` is keyed by IMSI. Tests put fields the HSS owns into it to prove they survive.
    """

    def __init__(self) -> None:
        self.documents: dict[str, dict[str, Any]] = {}

    def upsert_line(
        self, imsi: str, owned: Mapping[str, Any], created_only: Mapping[str, Any]
    ) -> bool:
        created = imsi not in self.documents
        document = self.documents.setdefault(imsi, {"imsi": imsi})
        if created:
            document.update(copy.deepcopy(dict(created_only)))
        for dotted, value in owned.items():
            _set_path(document, dotted, copy.deepcopy(value))
        return created

    def _sessions(self, imsi: str) -> list[dict[str, Any]] | None:
        document = self.documents.get(imsi)
        return None if document is None else document["slice"][0]["session"]  # type: ignore[no-any-return]

    def set_internet_speeds(
        self,
        imsi: str,
        ambr: Mapping[str, Any],
        session_if_absent: Mapping[str, Any],
        position: int = 0,
    ) -> bool:
        sessions = self._sessions(imsi)
        if sessions is None:
            return False
        self.documents[imsi]["ambr"] = copy.deepcopy(dict(ambr))
        self._drop_hand_added_copy(sessions)
        for session in sessions:
            if session["name"] in DATA_APN_NAMES:
                session["ambr"] = copy.deepcopy(dict(ambr))
                session["name"] = DATA_APN
                return True
        sessions.insert(position, copy.deepcopy(dict(session_if_absent)))
        return True

    def set_attach_session(self, imsi: str, session: Mapping[str, Any]) -> bool:
        sessions = self._sessions(imsi)
        if sessions is None:
            return False
        sessions[:] = [s for s in sessions if s["name"] != ATTACH_APN]
        sessions.insert(0, copy.deepcopy(dict(session)))
        return True

    def remove_attach(self, imsi: str) -> bool:
        sessions = self._sessions(imsi)
        if sessions is None:
            return False
        sessions[:] = [s for s in sessions if s["name"] != ATTACH_APN]
        return True

    @staticmethod
    def _drop_hand_added_copy(sessions: list[dict[str, Any]]) -> None:
        names = {s["name"] for s in sessions}
        if set(DATA_APN_NAMES) <= names:
            sessions[:] = [s for s in sessions if s["name"] != DATA_APN]

    def remove_internet(self, imsi: str) -> bool:
        sessions = self._sessions(imsi)
        if sessions is None:
            return False
        sessions[:] = [s for s in sessions if s["name"] not in DATA_APN_NAMES]
        return True

    def imsis_with_old_data_apn(self) -> list[str]:
        return [
            imsi
            for imsi in self.documents
            if any(s["name"] == OLD_DATA_APN for s in self._sessions(imsi) or [])
        ]

    def rename_data_session(self, imsi: str) -> bool:
        sessions = self._sessions(imsi)
        if sessions is None or not any(s["name"] == OLD_DATA_APN for s in sessions):
            return False
        self._drop_hand_added_copy(sessions)
        for session in sessions:
            if session["name"] == OLD_DATA_APN:
                session["name"] = DATA_APN
        return True

    def remove_line(self, imsi: str) -> bool:
        return self.documents.pop(imsi, None) is not None


class FakeStoreHealth:
    """A store that answers, or fails with the exception it is given."""

    def __init__(self, failure: Exception | None = None) -> None:
        self.failure = failure
        self.checks = 0

    def check(self) -> None:
        self.checks += 1
        if self.failure is not None:
            raise self.failure


class InMemoryVoiceTemplate:
    """A voice template. `session=None` means none is configured."""

    def __init__(self, session: dict[str, Any] | None = None) -> None:
        self.session = session

    def ims_session(self) -> dict[str, Any] | None:
        return None if self.session is None else copy.deepcopy(self.session)
