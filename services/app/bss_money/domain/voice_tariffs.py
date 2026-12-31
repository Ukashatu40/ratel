"""Network-wide, VAT-inclusive price changes. The charging switch is independent."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from app.bss_money.domain.catalogue import CatalogueInvalid, check_reason

Action = Literal["draft", "approve", "withdraw"]
# Integer kobo at the maximum supported duration must fit in a Desk safe integer.
MAX_RATE = 2_147_483_647


@dataclass(frozen=True)
class TariffEvent:
    revision: int
    action: Action
    onnet: int
    offnet: int
    effective_at: int | None
    approval_ref: str | None
    actor: str
    reason: str
    recorded_at: int

    def pending(self, now: int) -> bool:
        return self.action == "draft" or (
            self.action == "approve" and self.effective_at is not None and self.effective_at > now
        )


@dataclass(frozen=True)
class TariffChange:
    revision: int
    action: Action
    reason: str
    onnet: int | None = None
    offnet: int | None = None
    effective_at: int | None = None
    approval_ref: str | None = None


class RevisionConflict(Exception):
    """The proposal changed in another session."""


def next_event(
    change: TariffChange, latest: TariffEvent | None, *, now: int, actor: str
) -> TariffEvent:
    if change.revision != (latest.revision if latest else 0):
        raise RevisionConflict
    reason = check_reason(change.reason)
    pending = latest if latest and latest.pending(now) else None
    at, ref = change.effective_at, change.approval_ref
    if change.action != "approve" and (at is not None or ref is not None):
        raise CatalogueInvalid("Only an approval can set a start time or reference.")
    if change.action == "draft":
        if pending and pending.action == "approve":
            raise CatalogueInvalid("Withdraw the scheduled change before drafting new rates.")
        onnet, offnet = change.onnet, change.offnet
        if (
            onnet is None
            or offnet is None
            or not all(type(n) is int and 0 < n <= MAX_RATE for n in (onnet, offnet))
        ):
            raise CatalogueInvalid("Enter two positive rates in whole kobo.")
    else:
        if change.onnet is not None or change.offnet is not None:
            raise CatalogueInvalid("Only a draft can change the rates.")
        if pending is None:
            raise CatalogueInvalid("There is no pending change. Refresh the tariff history.")
        onnet, offnet = pending.onnet, pending.offnet
        if change.action == "approve":
            if pending.action != "draft":
                raise CatalogueInvalid("Only a draft can be approved.")
            ref = " ".join((ref or "").split())
            if not ref or len(ref) > 120:
                raise CatalogueInvalid("Enter the written NCC approval reference.")
            if at is not None and at <= now:
                raise CatalogueInvalid("Choose a future time or apply immediately.")
            if at is None:
                at = now
        elif change.action != "withdraw":
            raise CatalogueInvalid("Unrecognised change.")
    return TariffEvent(
        change.revision + 1, change.action, onnet, offnet, at, ref, actor, reason, now
    )
