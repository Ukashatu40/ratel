# ADR 0023: a Call records page with each call's carrier and cost, and an export for the auditor

- **Status:** Accepted (project lead, 2026-12-31). The rates shown wait for a second look before charging is switched on.
- **Date:** 2026-12-31
- **Deciders:** the project lead
- **Related:** [ADR 0021](0021-the-noc-sees-every-call.md) (this widens two of its limits, on purpose), [ADR 0014](0014-rateldesk-roles-and-a-read-only-network-page.md) (roles), [ADR 0018](0018-off-net-calls-through-a-trunk-gateway-on-the-voice-vm.md) (the trunk gateway), [call-record-agreement.md](../call-record-agreement.md), [catalogue.md](../catalogue.md), `network/voice/call-route/README.md`, `contracts/openapi.yaml` (`/v1/network/call-records`)

## Context

Since 31 December 2026 every call that touches the trunk gateway carries the carrier's name into its
record (`route`, `route_attempts`). Nothing in RatelDesk showed it. The NOC's Calls tab (ADR 0021)
answers "are calls going through now": the last 7 days, no carrier, no cost and no export.

Two things were wanted that it cannot give. First, to hold a carrier to account: how many calls it
was offered, how many it answered, how it refused the rest, and how many minutes it carried, for a
month that can be put beside its invoice. Second, to see what calls cost under the approved tariff
before charging is switched on, so the whole chain can be watched without taking anyone's money.

## Decision

- **A Call records page,** separate from the Calls tab, which stays the live health view. Whole days
  by the Lagos calendar, at most 92 in one request, filtered by direction, carrier, result and
  number. Each call shows its carrier, every carrier it was offered to with that carrier's own code,
  its answered seconds, what it is rated at and what was charged. A summary adds the same search up
  for each carrier.
- **Who may read it: `read_calls`,** which the auditor role now holds too. An auditor reads every
  record, and everyone's calls are records. ADR 0021 kept the auditor to one line at a time; that
  rule ends here.
- **An export, for the auditor only.** A new permission, `export_calls`, held by the auditor role
  and by no other, not the admin: the people who run the system are not the people who take its
  records out. It is the one permission an admin does not hold.
- **Every export needs a reason and is in the audit log:** who, why, which days and filters, how
  many calls and the file's SHA-256. Never a number, and a number filter is recorded only as having
  been used. The Build Plan's rule is that call records are never exported without a logged reason
  ([SECURITY_AND_PRIVACY.md](../SECURITY_AND_PRIVACY.md)). The file is finished and that line
  written before the first byte is sent, so there is no export without its line and no short file.
- **A rated cost is stored for every call** in `call_rating`, by the call job, once: answered
  seconds, the rate and the cost under the voice tariff in force when the call started. The sum is
  the charging job's own (`call_cost`). It takes no money. The caller pays, so a call from another
  network is rated 0, and so is a free number. `call_charge` stays the record of money taken, and
  the page shows the two side by side: once charging is on, a difference between them is a finding.
- **A call made before the first approved tariff is rated at that first tariff.** There was no
  approved price then, and the settings' built-in rates (N20 a minute off-net) were never anyone's
  decision. The first tariff is the price the business has since approved.
- **Calls from before the route was kept:** a command names the carrier of old outgoing calls
  (`ops_cli calls name-route`), run once by hand. Old incoming calls keep no carrier: nothing
  recorded which of the two carriers they came from.
- **The operations are in `bss_money`,** like ADR 0021's.

- **Since 2027-01-02 each call also names the other side's network** (MTN, Airtel and so on), by the number's first
  digits in the NCC's numbering plan, with a filter, and as a last column, `network`, in the export. It is worked out when
  read and not stored. It is not the carrier, and a number moved to another network keeps its first one's name, so it
  must not be used to price a call or to check an invoice.
- **Since 2027-01-02 `direction` in the export can also be `wrong_number`:** our customer dialled a number that cannot be
  right, and the call failed inside our network. Such calls used to read `outgoing`, or `on_net` for one of our own numbers
  short of digits. This too is worked out when read, so a file made again for an old period can differ there.

## Alternatives considered

| Option | Why not (or why it came second) |
| ------ | ------------------------------- |
| Add the carrier and the cost to the NOC's Calls tab | That tab is about now. A month of calls, money and an export are a different job for different people. |
| Let admins export too | Simpler, and every other permission works that way. The project lead chose the auditor alone, to keep taking records out apart from running the system. |
| Work the cost out when the page is read | A later tariff, or a line that has since been terminated, would change the past. Stored once, it cannot. |
| Put the rated cost on `call_record` | That table is the meter's, and its upsert would have to protect three more columns. `call_charge` already hangs off the record the same way. |
| Stream the export straight from the database | A failure half way gives a short file that looks complete, and the audit line could not hold the row count or the checksum. |
| Rate calls from before the first tariff at the settings' built-in rates, as charging would | Charging never ran for those calls, and nobody approved those rates. The figures would be 2.5 times the approved off-net price. |
| Name the carrier of old incoming calls by guessing | A wrong carrier on a record is worse than none. |

## Consequences

- **One stolen admin, NOC or auditor password now exposes who called whom for as long as call
  records are kept,** 92 days at a time, on a site open to the internet. ADR 0021 limited that to 7
  days and had no export. What limits it now: 50 calls a page, the sign-in lockout, no numbers in
  the logs, and an export only for the auditor, each one recorded. Reading the page is still not
  recorded. How long call records are kept is still open (PRD decision 5, compliance), and matters
  more than it did.
- **The separation is only as strong as account management.** An admin can create an auditor
  account. The audit log shows both the account and its exports.
- **The rated figures use the tariff in the system today** (revision 5: N3 on-net, N8 off-net a
  minute). The business manager approved other rates on 11 December and the NCC reference recorded
  with revision 5 looks like a test value. Accepted for the Rated column; to be settled before
  `CALL_CHARGING_FROM` is set. A rating is never recalculated: calls rated under a wrong tariff keep
  that figure, and its `tariff_revision` says which tariff it was.
- **Our seconds will not equal a carrier's billed seconds.** They are counted from the call server's
  own records. Expect a tolerance when comparing with an invoice.
- **The page cannot see** calls that ended before the call server recorded them, incoming calls'
  carriers before 31 December 2026, and what a carrier charges us: carrier rates are not in the
  system.
- **Old outgoing calls named by the command** carry the carrier with no code, and include any call
  our own trunk refused in that period, because nothing recorded the difference. A summary over
  that period overstates the carrier's failures by those calls.
- `call_rating` is filled a minute or so after a call arrives; until then its cost shows as not yet
  rated, and the summary counts such calls as `unrated`.
- Migration `e1b47a93c5d2` adds `call_rating`. The call job now opens the database every minute even
  while charging is off.
