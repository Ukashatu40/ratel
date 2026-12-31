# ADR 0014: RatelDesk is scoped by role, and the network is shown read-only

- **Status:** Accepted (project lead, 2026-11-28). [ADR 0021](0021-the-noc-sees-every-call.md) lets `noc` see calls, since 2026-12-30.
- **Date:** 2026-11-28
- **Deciders:** the project lead
- **Related:** [PRODUCT_RULES.md](../PRODUCT_RULES.md) (staff access), [SECURITY_AND_PRIVACY.md](../SECURITY_AND_PRIVACY.md), [runbooks/rateldesk.md](../runbooks/rateldesk.md), [runbooks/bss-app.md](../runbooks/bss-app.md)

## Context

RatelDesk had two roles, `agent` and `admin`, decided for the demo on 2026-10-23. Every route
checked a permission, but one permission, `read`, covered customers, lines, plans, stock and money,
so every signed-in person could see every page. RatelDesk decided which buttons to show by the
role's name ("Super Admin") in a few screens and showed the rest to everyone, so an agent could
press a button the API then refused.

The project lead also asked for a monitoring page: live S1 connections (eNBs), attached phones, the
phone model, which eNB a phone is on, calls in progress, and "everything we do from the terminal".
The network team will use it, and they should not see customers' identities or money.

## Decision

**Roles.** Four roles: `agent` (customer care) and `admin` as before, plus `noc` (network
operations) and `auditor` (reads every record, changes nothing). Reading is split into five
permissions by what the records hold: `read_customers`, `read_lines`, `read_catalogue`,
`read_stock`, `read_finance`. Two network permissions are added: `view_network` (the Network page)
and `view_device_location` (which cell site a phone is on, with its IMEI). The table is
`services/app/bss_lines/domain/staff.py` `PERMISSIONS`:

| | agent | admin | noc | auditor |
| --- | --- | --- | --- | --- |
| Read customers, lines, plans, stock, money | yes | yes | lines and plans only | yes |
| Sell, register, activate, suspend | yes | yes | no | no |
| KYC decisions, terminate, catalogue, vouchers, adding SIMs and numbers to stock (`manage_stock`, 2026-12-07) | no | yes | no | no |
| Network page, where a phone is | no | yes | yes | no |

`GET /v1/auth/me` returns the person's permissions. RatelDesk draws its menu, its pages and every
button that changes something from that list, never from the role's name, and a role it does not
know gets nothing. Every route still checks for itself (403). An admin changes a role with
`staff_cli set-role`, which ends that person's sessions.

**Network page.** Read-only. A small collector on each network VM (core-cp, core-up, the voice VM;
`services/netwatch`, `deploy/netwatch`) reads what the terminal shows today (S1 connections, Open5GS
metrics, IMS registrations, active calls, service health) and pushes a report to bss-app every 30
seconds with its own key (`POST /v1/network/reports`), as the RatelMeter agent does. bss-app keeps
the latest report per VM and every eNB seen with whether it is up and since when; a VM silent for
90 seconds shows as silent and its numbers as unknown. RatelDesk never logs into a network VM and
never runs a command on one.

Built first (2026-11-28): eNBs by site, phones attached and on the radio, data sessions, VoLTE
registrations, calls in progress, the PCRF's Rx links, and each VM's services. eNBs are counted from
the SCTP connections, not the MME's `enb` metric (it said 6 with 9 connected on 2026-11-28), and a
counter below zero (Open5GS 2.8 reports some sessions as -104) is shown as unknown. Which eNB a
phone is on and its model (`view_device_location`) need a read-only MongoDB account and the MME log;
they are a later step with their own review.

## Alternatives considered

| Option | Why not (or why it came second) |
| ------ | ------------------------------- |
| Keep `read` for everyone, add a `noc` role on top | The network team would see every customer's identity and money. Splitting `read` is the point. |
| Buttons on the Network page that restart services or change firewalls | RatelDesk faces the internet. One stolen staff password would then control the core. Changes stay on the terminal, with backups and review. A few routine actions may be added later, one at a time, from a fixed list run by the collector, admin-only and recorded, each with its own decision. |
| bss-app reads the network VMs over SSH | It would hold keys to every core VM. A pushed snapshot needs none. |
| Grafana for everything | Right for history, graphs and alerts, and that is what the ops VM is for ([deploy/ops](../../deploy/ops/README.md)). RatelDesk shows the current state and per-line detail, which is what customer care and the NOC need at a glance. The two do not compete. |
| A role per person or per page | More to keep right than a team of this size needs. Four roles cover who works with RatelDesk today. |

## Consequences

- A new screen or button names the permission it needs, in `components/layout/nav.ts` or with
  `useCan()`. A new role is a row in `PERMISSIONS`, a label in `lib/auth.tsx`, the mock mirror in
  `lib/permissions.ts`, and a migration for the database check on `staff_user.role`.
- The network team signs in with `noc` and sees lines and plans, not customers or money. The line
  page shows them the line without its customer's name.
- Which cell site a phone is on, and its IMEI, are personal data (location). Only `view_device_location`
  shows them, the page keeps no history, and each look-up is recorded.
- Migration `7c3e9a15b2d4` widens the role check. Its downgrade refuses while anyone holds a new role.
