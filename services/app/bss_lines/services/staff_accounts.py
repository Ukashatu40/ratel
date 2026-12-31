"""Staff accounts managed in RatelDesk, and a person choosing their own password (ADR 0020).

What keeps one stolen session from becoming a lasting way in:
- every change asks for the admin's own password again (`confirm_admin`), and a wrong one counts
  towards the same lockout as a failed sign-in;
- the admin gets a one-time setup code for the person, never a password. Only its hash is stored;
- nobody changes their own account here. As the caller is themselves an active admin, that also
  means one active admin always remains.

Every change starts by locking the active admins in one fixed order, so changes happen one after
another: two admins cannot disable each other at the same moment, and two calls with one
Idempotency-Key cannot both run.

Nothing here logs an email, a password, a setup code or a reason.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime

from app.bss_lines.domain.staff import (
    SETUP_CODE_MAX_AGE,
    Role,
    StaffAction,
    check_password_policy,
    hash_setup_code,
    new_setup_code,
    normalise_email,
    request_hash,
)
from app.bss_lines.repositories.desk_ports import StaffRecord, StaffRepository
from app.bss_lines.services.staff_auth import count_failure
from common.logging import log_event
from common.passwords import hash_password, verify_password

log = logging.getLogger("ratel.bss.lines.staff")


class UnknownStaff(Exception):
    """There is no such account."""


class StaffChangeRefused(Exception):
    """The account may not be changed like that. The message says why and is safe to show."""


@dataclass(frozen=True)
class Issued:
    staff: StaffRecord
    setup_code: str | None  # shown once; None when the call is a repeat
    expires_at: datetime | None


def confirm_admin(staff: StaffRepository, admin_id: int, password: str, now: datetime) -> bool:
    """Is this the signed-in admin's own password? Takes the locks every change needs.

    False is **returned**, never raised, so that the failed attempt is saved. A locked account is
    refused even with the right password, or a stolen session could go on guessing.
    """
    admin = next((a for a in staff.lock_active_admins() if a.staff_id == admin_id), None)
    if admin is None:
        return False  # disabled, or given another role, a moment ago
    locked = admin.locked_until is not None and admin.locked_until > now
    correct = verify_password(password, admin.password_hash)
    if locked or not correct:
        if not locked:
            count_failure(staff, admin, now)
        return False
    if admin.failed_logins or admin.locked_until is not None:
        staff.clear_failures(admin_id)
    return True


def create_account(
    staff: StaffRepository,
    *,
    admin_id: int,
    email: str,
    name: str,
    role: Role,
    key: str,
    now: datetime,
) -> Issued:
    """A new account and its setup code. Raises DuplicateStaff, or ValueError for a bad email."""
    normalised, name = normalise_email(email), name.strip()
    if not name:
        raise ValueError("the name is empty")
    asked = request_hash("create", admin_id, normalised, name, role.value)
    if (done := _repeat(staff, key, asked)) is not None:
        return Issued(done, None, None)
    made = staff.add_staff(
        email=normalised, name=name, role=role.value, password_hash=_unusable_password()
    )
    staff.add_event(
        made.staff_id,
        action=StaffAction.ACCOUNT_CREATED,
        actor=f"staff:{admin_id}",
        detail=role.value,
        request_key=key,
        request_hash=asked,
    )
    log_event(log, logging.WARNING, "staff.created", staff_id=made.staff_id, by=admin_id)
    return _issue(staff, made.staff_id, now)


def set_access(
    staff: StaffRepository,
    *,
    admin_id: int,
    staff_id: int,
    role: Role | None,
    active: bool | None,
    reason: str,
    key: str,
) -> StaffRecord:
    """Change the role, or disable or enable the account. What is already so changes nothing."""
    target = _other_account(staff, admin_id, staff_id)
    asked = request_hash("access", admin_id, staff_id, role, active, reason)
    if _repeat(staff, key, asked) is not None:
        return target
    changes: list[tuple[StaffAction, str]] = []
    if role is not None and role.value != target.role:
        staff.set_role(staff_id, role.value)
        changes.append((StaffAction.ROLE_CHANGED, f"{target.role} to {role.value}"))
    if active is not None and active != target.active:
        staff.set_active(staff_id, active)
        changes.append(
            (StaffAction.ACCOUNT_ENABLED if active else StaffAction.ACCOUNT_DISABLED, "")
        )
    if not changes:
        return target
    staff.delete_sessions_of(staff_id)
    for index, (action, detail) in enumerate(changes):
        first = index == 0  # the key is unique, so only one row can hold it
        staff.add_event(
            staff_id,
            action=action,
            actor=f"staff:{admin_id}",
            reason=reason,
            detail=detail,
            request_key=key if first else None,
            request_hash=asked if first else None,
        )
        log_event(log, logging.WARNING, f"staff.{action.value}", staff_id=staff_id, by=admin_id)
    return _get(staff, staff_id)


def reset_account(
    staff: StaffRepository, *, admin_id: int, staff_id: int, reason: str, key: str, now: datetime
) -> Issued:
    """The old password stops working at once, every session ends, and a new code is issued."""
    target = _other_account(staff, admin_id, staff_id)
    asked = request_hash("reset", admin_id, staff_id, reason)
    if _repeat(staff, key, asked) is not None:
        return Issued(target, None, None)
    if not target.active:
        raise StaffChangeRefused("That account is disabled. Enable it first.")
    staff.set_password_hash(staff_id, _unusable_password())
    staff.delete_sessions_of(staff_id)
    staff.add_event(
        staff_id,
        action=StaffAction.PASSWORD_RESET,
        actor=f"staff:{admin_id}",
        reason=reason,
        request_key=key,
        request_hash=asked,
    )
    log_event(log, logging.WARNING, "staff.password_reset", staff_id=staff_id, by=admin_id)
    return _issue(staff, staff_id, now)


def choose_password(
    staff: StaffRepository, *, email: str, code: str, password: str, now: datetime
) -> bool:
    """Set the person's own password with their setup code, and use the code up.

    ValueError if the password breaks the policy, checked first, so it says nothing about the
    account. False for every other refusal, without saying why. The account is looked up by the
    code, not the email, so the time taken does not tell which emails exist; and the slow password
    hash is only made for a right code, so guesses cost the server little.
    """
    check_password_policy(password)
    record = staff.by_setup_code(hash_setup_code(code))
    if (
        record is None
        or not record.active
        or record.email != email.strip().lower()
        or record.setup_code_expires_at is None
        or record.setup_code_expires_at <= now
    ):
        return False
    staff.set_password_hash(record.staff_id, hash_password(password))
    staff.delete_sessions_of(record.staff_id)
    staff.add_event(
        record.staff_id, action=StaffAction.PASSWORD_SET, actor=f"staff:{record.staff_id}"
    )
    log_event(log, logging.INFO, "staff.password_set", staff_id=record.staff_id)
    return True


def _get(staff: StaffRepository, staff_id: int) -> StaffRecord:
    record = staff.by_id(staff_id, lock=True)
    if record is None:
        raise UnknownStaff
    return record


def _other_account(staff: StaffRepository, admin_id: int, staff_id: int) -> StaffRecord:
    if staff_id == admin_id:
        raise StaffChangeRefused("You cannot change your own account. Ask another admin.")
    return _get(staff, staff_id)


def _repeat(staff: StaffRepository, key: str, asked: str) -> StaffRecord | None:
    """The account an earlier call with this key changed, or None if the key is new."""
    earlier = staff.event_by_key(key)
    if earlier is None:
        return None
    if earlier.request_hash != asked:
        raise StaffChangeRefused("This Idempotency-Key was already used for a different change.")
    return _get(staff, earlier.staff_id)


def _unusable_password() -> str:
    """The hash of a password nobody has, so a sign-in attempt takes as long as any other."""
    return hash_password(secrets.token_urlsafe(32))


def _issue(staff: StaffRepository, staff_id: int, now: datetime) -> Issued:
    code, expires_at = new_setup_code(), now + SETUP_CODE_MAX_AGE
    staff.set_setup_code(staff_id, hash_setup_code(code), expires_at)
    return Issued(_get(staff, staff_id), code, expires_at)
