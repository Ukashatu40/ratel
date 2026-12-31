# ADR 0020: staff accounts are managed in RatelDesk, with one-time setup codes

- **Status:** Accepted
- **Date:** 2026-12-24
- **Deciders:** the project lead
- **Related:** [ADR 0014](0014-rateldesk-roles-and-a-read-only-network-page.md) (roles), [PRODUCT_RULES.md](../PRODUCT_RULES.md) (staff access), `contracts/openapi.yaml` (`/v1/staff`, `/v1/auth/password`, `/v1/audit`)

## Context

Accounts are made and changed with `staff_cli` on bss-app, so adding a person, or shutting out one
who left, needs someone with server access. Those changes are only logged: no table keeps who made
them or why. Every other change is in a history, but there is one history per kind of record.

Moving this into RatelDesk changes the security posture. Today a stolen admin session cannot make
another admin. With these operations it could, unless they ask for more than a session.

## Decision

- **Permissions.** `manage_staff` (admin) changes accounts. `read_staff` (admin and auditor) reads
  the accounts and the audit log. Customer care and network operations get neither.
- **Setup codes.** An admin never chooses or sees a password. Creating or resetting an account
  returns a random code once, valid for 24 hours and one use, stored only as a hash. The person
  chooses a password with it.
- **The admin's own password** is asked for on every account change.
- **No locking everyone out.** Nobody changes their own account here, and one active admin always
  remains. Accounts are disabled, never deleted.
- **One audit log, read-only,** over the existing histories plus a new one, `desk_audit`, for staff
  accounts, SIM and number imports and NCC report downloads. The database refuses to change or
  remove its rows. The log shows record types and ids, not customers' names or numbers.
- **`staff_cli` stays** for the first admin and for recovery, and writes to the same staff history.

## Alternatives considered

| Option | Why not (or why it came second) |
| ------ | ------------------------------- |
| The admin types the first password | The admin could then sign in as that person, and the audit log could no longer say who did what. |
| Email the code or a link | Better for staff, but needs an email provider, which we do not have. It can be added later. |
| Keep accounts on the server only | Safest against a stolen session, but shutting out a leaver waits for someone with server access. |
| A VPN switch per person, as in the practice screen | RatelBSS does not control the VPN or the firewall, so the switch would do nothing. |

## Consequences

- Migration `e4b7c2d95a10` adds the history, the setup code's hash and expiry, and the last sign-in
  time. It also indexes three older histories by time.
- `/v1/auth/password` is open like sign-in, so the proxy needs its own rate limit for it
  (`deploy/bss-app/nginx/add-staff-password-path.py`).
- The person holding a setup code can take the account. Admins must hand it over privately.
- An admin can still reset another person's password and use the code. It is visible (their old
  password stops working, and the log names the admin) but not prevented.
- Older histories name staff in two ways (`staff:<id>` and an email). The API matches both.
- Imports and downloads from before this release are only in the service log.
- A change made with `staff_cli` or `stock_cli` is in the log under that name: the command cannot
  tell which person ran it.
