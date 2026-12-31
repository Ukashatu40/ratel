"""Tests for the staff rules: roles, passwords, emails, tokens."""

from __future__ import annotations

import pytest

from app.bss_lines.domain.staff import (
    PERMISSIONS,
    Permission,
    Role,
    check_password_policy,
    hash_session_token,
    may,
    new_session_token,
    normalise_email,
    permissions_of,
)

_CHANGES = {
    Permission.CREATE_CUSTOMER,
    Permission.VERIFY_KYC,
    Permission.CREATE_LINE,
    Permission.SELL_OFFER,
    Permission.ACTIVATE_LINE,
    Permission.SUSPEND_LINE,
    Permission.TERMINATE_LINE,
    Permission.MANAGE_CATALOGUE,
    Permission.MANAGE_VOUCHERS,
}


def test_every_role_is_decided_and_every_permission_is_held_by_someone() -> None:
    assert set(PERMISSIONS) == set(Role)
    assert set().union(*PERMISSIONS.values()) == set(Permission)
    # An admin holds everything any role holds, but for one: taking everyone's calls out as a file
    # is the auditor's alone (ADR 0023).
    apart = {Permission.EXPORT_CALLS}
    assert all(PERMISSIONS[role] - apart <= PERMISSIONS[Role.ADMIN] for role in Role)
    assert [role for role in Role if PERMISSIONS[role] & apart] == [Role.AUDITOR]


def test_noc_sees_the_network_calls_lines_and_plans_only_and_changes_nothing() -> None:
    assert PERMISSIONS[Role.NOC] == {
        Permission.READ_LINES,
        Permission.READ_CATALOGUE,
        Permission.VIEW_NETWORK,
        Permission.READ_CALLS,  # ADR 0021
        Permission.VIEW_DEVICE_LOCATION,
    }


def test_an_auditor_reads_every_record_and_changes_nothing() -> None:
    held = PERMISSIONS[Role.AUDITOR]
    assert not held & _CHANGES
    # Everyone's calls too, since ADR 0023 (ADR 0021 kept an auditor to one line at a time).
    reads = {p for p in Permission if p.value.startswith("read_")}
    assert reads <= held
    # The one thing an auditor does beyond reading: take the call records away, with a reason.
    assert held - reads == {Permission.EXPORT_CALLS}
    assert not may(Role.AUDITOR, Permission.VIEW_DEVICE_LOCATION)
    assert not may(Role.AUDITOR, Permission.VIEW_NETWORK)


def test_only_an_auditor_may_export_everyones_calls() -> None:
    assert may(Role.AUDITOR, Permission.EXPORT_CALLS)
    for role in (Role.ADMIN, Role.NOC, Role.AGENT):
        assert not may(role, Permission.EXPORT_CALLS)


def test_customer_care_does_not_see_where_a_phone_is_or_everyones_calls() -> None:
    assert not may(Role.AGENT, Permission.READ_CALLS)
    assert not may(Role.AGENT, Permission.VIEW_NETWORK)
    assert not may(Role.AGENT, Permission.VIEW_DEVICE_LOCATION)


def test_permissions_are_sent_sorted_by_name() -> None:
    sent = permissions_of(Role.NOC)
    assert sent == sorted(sent)
    assert sent == [
        "read_calls",
        "read_catalogue",
        "read_lines",
        "view_device_location",
        "view_network",
    ]


def test_care_cannot_vouch_for_an_identity_or_end_a_line() -> None:
    assert not may(Role.AGENT, Permission.VERIFY_KYC)
    assert not may(Role.AGENT, Permission.TERMINATE_LINE)
    assert may(Role.ADMIN, Permission.VERIFY_KYC)
    assert may(Role.ADMIN, Permission.TERMINATE_LINE)


def test_admin_can_do_everything_care_can() -> None:
    assert PERMISSIONS[Role.AGENT] <= PERMISSIONS[Role.ADMIN]


def test_an_email_is_trimmed_and_lower_cased() -> None:
    assert normalise_email("  Agent@Example.TEST ") == "agent@example.test"


@pytest.mark.parametrize("bad", ["", "no-at-sign", "a@b", "a b@c.de", "@c.de", "a@@c.de"])
def test_a_bad_email_is_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        normalise_email(bad)


def test_password_policy() -> None:
    check_password_policy("a long enough password")
    for bad in ("short", "a" * 20, "x" * 300):
        with pytest.raises(ValueError):
            check_password_policy(bad)


def test_the_policy_message_never_repeats_the_password() -> None:
    with pytest.raises(ValueError) as caught:
        check_password_policy("tooshort")
    assert "tooshort" not in str(caught.value)


def test_a_session_token_is_random_and_only_its_hash_is_kept() -> None:
    first, second = new_session_token(), new_session_token()
    assert first != second and len(first) >= 40
    assert hash_session_token(first) != first
    assert hash_session_token(first) == hash_session_token(first)
