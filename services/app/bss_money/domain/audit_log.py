"""The words of the audit log: which histories it reads, and who can be behind an entry (ADR 0020).

It sits in BSS: money because that is the one module that may read BSS: lines as well.
"""

from __future__ import annotations

from enum import StrEnum


class AuditArea(StrEnum):
    """The histories, in the order they are listed when several share a moment."""

    STAFF = "staff"
    CUSTOMER = "customer"
    LINE = "line"
    CATALOGUE = "catalogue"
    VOUCHER = "voucher"
    STOCK = "stock"
    REPORT = "report"


class ActorKind(StrEnum):
    STAFF = "staff"
    SYSTEM = "system"
    CUSTOMER = "customer"


# How the histories name who did it: `staff:<id>` or a staff email, `selfcare:<channel>` for a
# customer, and anything else is a job or a command on bss-app.
STAFF_PREFIX = "staff:"
CUSTOMER_PREFIX = "selfcare:"


def actor_kind(actor: str) -> ActorKind:
    if actor.startswith(CUSTOMER_PREFIX):
        return ActorKind.CUSTOMER
    if actor.startswith(STAFF_PREFIX) or "@" in actor:
        return ActorKind.STAFF
    return ActorKind.SYSTEM
