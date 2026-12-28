"""Immutable grant terms. There is no money movement or plan selection here."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum


class GrantReason(StrEnum):
    GOODWILL = "goodwill"
    SERVICE_RECOVERY = "service_recovery"
    PROMOTION = "promotion"
    TESTING = "testing"


@dataclass(frozen=True)
class GrantRequest:
    staff_id: int
    line_id: int
    bundle_id: int
    name: str
    data_bytes: int
    validity_days: int
    reason: GrantReason


@dataclass(frozen=True)
class Grant:
    request: GrantRequest
    bucket_id: int
    valid_to: datetime
    replayed: bool = False


class GrantConflict(Exception):
    """An idempotency key belongs to another grant."""
