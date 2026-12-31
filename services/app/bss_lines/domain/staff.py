"""Staff who use RatelDesk: roles, what each role may do, and the rules around signing in.

Pure: no database, no clock, no network. Decision 11 (staff roles and authentication) was open;
these are the project lead's choices of 2026-10-27 for the first release, each marked TODO(PRD)
where the PRD may change it:

- Four roles (ADR 0014, 2026-11-28): `agent` (customer care) and `admin`, as PRODUCT_RULES.md
  decided on 2026-10-23, plus `noc` (network operations) and `auditor` (reads every record, changes
  nothing). What each may see and do is the table PERMISSIONS below; RatelDesk draws its menu and
  buttons from the same list (`GET /v1/auth/me`), and every route checks it again.
- A session lasts 8 hours at most and ends after 30 minutes without use.
- Five wrong passwords in a row lock the account for 15 minutes.
- A password is at least 12 characters.
- An admin never chooses a password for someone else: they hand over a one-time setup code, valid
  for 24 hours (ADR 0020, 2026-12-24).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from datetime import timedelta
from enum import StrEnum

SESSION_MAX_AGE = timedelta(hours=8)
SESSION_IDLE_LIMIT = timedelta(minutes=30)
SESSION_TOUCH_EVERY = timedelta(minutes=1)  # last_seen is written at most this often
MAX_FAILED_LOGINS = 5
LOCKOUT = timedelta(minutes=15)
MIN_PASSWORD_LENGTH = 12
SETUP_CODE_MAX_AGE = timedelta(hours=24)
COOKIE_NAME = "ratel_desk"

_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")


class StaffAction(StrEnum):
    """What the history of a staff account records."""

    ACCOUNT_CREATED = "account_created"
    ROLE_CHANGED = "role_changed"
    ACCOUNT_DISABLED = "account_disabled"
    ACCOUNT_ENABLED = "account_enabled"
    PASSWORD_RESET = "password_reset"  # noqa: S105 - the name of an action
    PASSWORD_SET = "password_set"  # noqa: S105 - the name of an action


class Role(StrEnum):
    AGENT = "agent"
    ADMIN = "admin"
    NOC = "noc"
    AUDITOR = "auditor"


class Permission(StrEnum):
    # Reading. Split by what the records hold, so a role sees only what its work needs.
    # customers, their names, identity (KYC) and its history, and who a line called
    READ_CUSTOMERS = "read_customers"
    READ_LINES = "read_lines"  # lines without their customers' names, history, allowance and usage
    READ_CATALOGUE = "read_catalogue"  # plans, bundles, rates and their audit trail
    READ_STOCK = "read_stock"  # SIM and number stock, voucher batches and card look-up
    READ_FINANCE = "read_finance"  # wallets, the ledger, totals and the dashboard
    # The network (ADR 0014): the Network page, and which cell site a phone is on with its IMEI,
    # which is location data about a person and so a separate permission.
    VIEW_NETWORK = "view_network"
    # Everyone's calls with both numbers: is the network connecting calls (ADR 0021)
    READ_CALLS = "read_calls"
    # Take everyone's calls away as a file (ADR 0023). The auditor's alone: not even an admin's.
    EXPORT_CALLS = "export_calls"
    VIEW_DEVICE_LOCATION = "view_device_location"
    # Changing.
    CREATE_CUSTOMER = "create_customer"
    VERIFY_KYC = "verify_kyc"  # create a customer whose KYC is already verified
    CREATE_LINE = "create_line"
    SELL_OFFER = "sell_offer"  # buy a plan or bundle for a line from its wallet
    ACTIVATE_LINE = "activate_line"
    SUSPEND_LINE = "suspend_line"
    TERMINATE_LINE = "terminate_line"
    GRANT_DATA = "grant_data"
    MANAGE_INTERCONNECT = "manage_interconnect"
    MANAGE_CATALOGUE = (
        "manage_catalogue"  # plans, bundles, airtime and call rates (docs/catalogue.md)
    )
    # request, approve, print, stock, sell and lock voucher batches and cards (voucher-batches.md)
    MANAGE_VOUCHERS = "manage_vouchers"
    # put SIMs (ICCID, IMSI and batch, never keys) and numbers into stock from RatelDesk
    MANAGE_STOCK = "manage_stock"
    # Staff accounts and the audit log (ADR 0020): see them; add, change and reset accounts.
    READ_STAFF = "read_staff"
    MANAGE_STAFF = "manage_staff"


_READ_ALL = frozenset(
    {
        Permission.READ_CUSTOMERS,
        Permission.READ_LINES,
        Permission.READ_CATALOGUE,
        Permission.READ_STOCK,
        Permission.READ_FINANCE,
    }
)
# TODO(PRD): who may do what. Customer care sells and looks after lines; only an admin vouches for
# an identity or ends a line for good.
_AGENT = _READ_ALL | {
    Permission.CREATE_CUSTOMER,
    Permission.CREATE_LINE,
    Permission.SELL_OFFER,
    Permission.ACTIVATE_LINE,
    Permission.SUSPEND_LINE,
}
PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.AGENT: _AGENT,
    Role.ADMIN: _AGENT
    | {
        Permission.GRANT_DATA,
        Permission.MANAGE_INTERCONNECT,
        Permission.VERIFY_KYC,
        Permission.TERMINATE_LINE,
        Permission.MANAGE_CATALOGUE,
        Permission.MANAGE_VOUCHERS,
        Permission.MANAGE_STOCK,
        Permission.VIEW_NETWORK,
        Permission.READ_CALLS,
        Permission.VIEW_DEVICE_LOCATION,
        Permission.READ_STAFF,
        Permission.MANAGE_STAFF,
    },
    # Network operations: the network, everyone's calls (ADR 0021), the lines a phone belongs to
    # and their plans. Not customers' identities, money or stock, and no changes to any record.
    Role.NOC: frozenset(
        {
            Permission.READ_LINES,
            Permission.READ_CATALOGUE,
            Permission.VIEW_NETWORK,
            Permission.READ_CALLS,
            Permission.VIEW_DEVICE_LOCATION,
        }
    ),
    # An auditor reads every record and changes none. Not the network page: it holds no records.
    # Everyone's calls are records too, and only an auditor may export them (ADR 0023).
    Role.AUDITOR: _READ_ALL
    | {Permission.READ_STAFF, Permission.READ_CALLS, Permission.EXPORT_CALLS},
}


def may(role: Role, permission: Permission) -> bool:
    return permission in PERMISSIONS[role]


def permissions_of(role: Role) -> list[str]:
    """What the role may do, sorted, as RatelDesk receives it."""
    return sorted(p.value for p in PERMISSIONS[role])


def normalise_email(email: str) -> str:
    """Lower case, trimmed. ValueError if it cannot be an address."""
    value = email.strip().lower()
    if not _EMAIL.match(value):
        raise ValueError("not an email address")
    return value


def check_password_policy(password: str) -> None:
    """ValueError saying what is wrong (never the password)."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"a password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > 256:
        raise ValueError("a password must be at most 256 characters")
    if len(set(password)) < 5:
        raise ValueError("a password must not be made of a few repeated characters")


def new_session_token() -> str:
    """The value that goes in the cookie. It exists nowhere else: only its hash is stored."""
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    """SHA-256 is enough here: the token is 256 random bits, not a guessable password."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_setup_code() -> str:
    """128 random bits as 32 characters, easy to copy. Shown once; only its hash is stored."""
    return secrets.token_hex(16)


def hash_setup_code(code: str) -> str:
    """SHA-256 of the code as typed, forgiving spaces around it and capitals."""
    return hashlib.sha256(code.strip().lower().encode("utf-8")).hexdigest()


def request_hash(*parts: object) -> str:
    """What an account change asked for, to compare a repeat with the first. Never a password."""
    return hashlib.sha256(json.dumps(parts).encode("utf-8")).hexdigest()
