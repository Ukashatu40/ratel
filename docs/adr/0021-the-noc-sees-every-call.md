# ADR 0021: network operations sees every call, with both numbers

- **Status:** Accepted (project lead, 2026-12-30). The banner's limits wait for the network lead. [ADR 0022](0022-calls-going-on-now.md) adds the calls going on now. [ADR 0023](0023-call-records-with-their-carrier-cost-and-an-export.md) adds a Call records page, lets auditors read everyone's calls, and adds an export for them: the 7 day and no-export limits below still describe this tab, not that page.
- **Date:** 2026-12-30
- **Deciders:** the project lead
- **Related:** [ADR 0014](0014-rateldesk-roles-and-a-read-only-network-page.md) (roles; this replaces its rule that the NOC cannot see calls), [call-record-agreement.md](../call-record-agreement.md), [noc-calls.md](../runbooks/noc-calls.md), `contracts/openapi.yaml` (`/v1/network/calls`)

## Context

Every finished call reaches RatelBSS, but could only be read one line at a time, and not by the NOC.
The Network page showed calls in progress and nothing about whether calls succeed, so the NOC heard
of a fault from customers. The network's own code for a failure was dropped on the way.

The Build Plan gives call records the same access rules as customer records. The `noc` role may not
read customer records, so this is an exception to that rule, made on purpose.

## Decision

- **A Calls tab on the Network page:** how many calls got through, over time, by type and by code,
  and the calls themselves, for the last hour, 24 hours or 7 days.
- **New permission `read_calls`,** for admins and the NOC. Both phone numbers are shown in full, so
  the NOC can find a call that a customer reports. Names, identity and money stay hidden from it.
  Agents and auditors keep the Calls tab on a line's page and do not get this one.
- **`sip_code` is kept with each call,** optional. Several codes can belong to one failed call; the
  agent sends the one that decided `end_reason`, and 500 only when nothing else explains the
  failure.
- **A red banner** when, in the last 30 minutes, there were at least 10 calls and at least half did
  not get through. With fewer calls the page says it cannot tell. No text or email is sent. (Since
  2027-01-02 a wrong number dialled by a customer counts for neither figure: it says nothing about
  the network. See [PRODUCT_RULES.md](../PRODUCT_RULES.md).)
- **The operations are in `bss_money`,** which may already read call records and lines.
  `network_watch` may not, and that rule stays.

## Alternatives considered

| Option | Why not (or why it came second) |
| ------ | ------------------------------- |
| Show the last four digits only | Safer, and recommended first. The project lead chose full numbers, to trace a reported call. |
| Give the NOC `read_customers` | It would also show names, NINs and addresses. |
| Grafana on the ops VM | Right for long history and alerts, but it does not know which numbers are ours, and the NOC already uses RatelDesk. |
| Text or email the NOC | Wanted later. It needs an owner, a rota and limits that have been tried on real traffic. |

## Consequences

- **One stolen NOC or admin password now exposes who called whom for the last 7 days,** on a site
  open to the internet. What limits it: 7 days at most, 50 calls a page, no export, the sign-in
  lockout, and no numbers in the logs. Reading the page is not recorded in the audit log.
- How long call records are kept is still open (PRD decision 5, compliance).
- Calls refused before the S-CSCF (no airtime, a phone not registered) leave no record, so the page
  cannot count them. It says so.
- "Ratelplus number" means one in `RATEL_NUMBER_PREFIXES` or on a live line today. A call to a line
  terminated since then can change type.
- Migration `c3f81a6be042` adds the column. Older calls show "Not recorded".
- The API must be updated before the voice VM's agent, because it refuses fields it does not know.
