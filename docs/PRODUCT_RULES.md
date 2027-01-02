# Product rules (the product requirements of record)

**Status:** DRAFT, awaiting review. Written by the project lead (@Ukashatu40) on 2026-10-23.
**Why this exists:** the Ratel Plus Subscriber Platform PRD that the Build Plan cites was never
found: not in the repo, not in the project, not with the Build Plan's author. Nobody can produce
it, so this page takes its place. When it is approved it is the document that CLAUDE.md and the
source README mean by "the PRD". If the original PRD turns up, compare it with this page in a pull
request and change whichever is wrong.
**Starting text:** the Build Plan of 28 Sep 2026 and the extract the network lead (@CaptRaven)
wrote on 2026-10-22 ("Ratelplus Product Rules (Build Plan extract)", kept outside Git), which he
drafted with AI assistance from the Build Plan. Nothing here is new product behaviour except the
rows marked **Decided**, each with its date and who decided it.
**Review 2026-10-23:** @CaptRaven checked the page row by row against the Build Plan. The lifecycle
table, the plan, wallet and rating rules, vouchers, payments and the call and usage record fields
match it. He asked for six changes, all made in this revision. His approval is still pending.
**To approve:** @CaptRaven (author of the Build Plan) and @capitanaserdel (frontend lead). Review
each row against the Build Plan, which is the source for everything not marked Decided.

## How to read this page

| Word | Meaning |
| ---- | ------- |
| **Rule** | Stated by the Build Plan. Code and tests follow it. |
| **Decided** | Not in the Build Plan. Chosen by the project lead on the date given. Changing it needs a pull request that edits this page. |
| **Demo value** | A stand-in so the demo can run. Not a compliance or finance answer. Replace it before a real customer. |
| **Open** | Nobody has decided. Code marks it `TODO(PRD)` and does not guess. |

Where this page and `contracts/openapi.yaml` disagree, the contract wins for the shape of an API
call, and this page wins for product behaviour. Fix the one that is wrong in the same pull request.

## Requirement ids the Build Plan cites

The Build Plan names these ids but not the original wording. The right column is only what the
Build Plan says about each.

| Id | What the Build Plan says | Where |
| -- | ------------------------ | ----- |
| CHG-6 | Live changes: a line that runs out of data or is suspended is slowed or cut without waiting for a reattach. Priority P1. Target: slowed within 60 seconds; a suspended line loses internet and calls within 60 seconds; otherwise the fallback (changes at next attach) is written down. Result of the spike: [spike-live-changes.md](spike-live-changes.md) | RatelLink |
| VOI-1 to VOI-4 | Done when: two phone models we would sell register and show VoLTE; 20 test calls of 3 minutes all connect with two-way audio and none drops; the called phone shows the caller's number; a deactivated line cannot call or be called after its next attach. Which sentence is which id is not stated | RatelVoice |
| VOI-7 | Charging for minutes. Not built for the demo: calls are not rated, their records show on the line page | RatelBSS money |
| TOP-2 | RatelPay shows nothing personal about a line's owner | RatelPay |
| TOP-3 | RatelPay loads in under 3 seconds on 3G: a small page, no heavy framework bundle | RatelPay |
| ACC-3 | Every screen that changes data has a history tab | RatelDesk, RatelPay |
| OPS-1, OPS-2 | Done-when for RatelOps, wording not given. The component spec says Prometheus, Grafana and Alertmanager, alerts by email and one chat channel, a radio counts as up when the MME sees it connected | RatelOps |

Ids never named anywhere (CHG-1 to CHG-5, VOI-5, VOI-6, TOP-1, ACC-1, ACC-2) are unknown. Do not
invent them.

## Line lifecycle

Six states: `awaiting_activation`, `active`, `out_of_data`, `expired`, `suspended`, `terminated`.
`out_of_data` is the state in which internet stops or slows but calls carry on. A suspended line
returns to whichever of `active` or `out_of_data` it was in (stored as `state_before_suspension`).
**Every transition not in this table is refused.**

| From | To | When | RatelBSS calls RatelLink |
| ---- | -- | ---- | ------------------------ |
| awaiting_activation | active | Verified, unblocked customer with the welcome package or an existing paid allowance | `/activate` with the plan's speeds, voice true |
| active | out_of_data | Allowance used up before the plan expires | `/data` mode slow with the plan's slow speeds, or mode off, per the plan's `on_exhaustion` |
| out_of_data | active | Customer buys a bundle or a new plan | `/data` mode full with the plan's speeds |
| active or out_of_data | expired | Plan validity ends without renewal | `/data` mode off: no internet; calls and texts go on from airtime (decided 2026-11-30 and 2026-12-01, below) |
| expired | active | Customer buys a plan | `/activate` (rewrites the subscriber, internet included) |
| active or out_of_data | suspended | Customer care action, with a reason | `/deactivate` |
| suspended | the state it had before | Customer care action, with a reason | `/activate`, then `/data` if it was `out_of_data` |
| any other state | terminated | Care action or end of contract | `/deactivate`; SIM retired, number quarantined |

Rules:

- State changes happen only through the state machine. Each writes an audit entry saying who made it and why. No code updates a state column directly.
- No line activates until the customer's KYC is verified.
- A transition not in the table is refused, and tests prove it.
- Until live changes (CHG-6) land, a slowed or cut line may keep its old service until its phone next reattaches.
- **Decided 2026-12-11 (project lead), data is stopped on core-up, the data APN is never removed** (ADR 0016).
  Removing it made Open5GS refuse the phone's whole attach at its next attach: no calls either, the phone shows
  "Emergency calls only" (SIM 455 on 2026-12-11, two days after its plan ended). An expired line, and an
  out-of-data line on a plan that stops, keep both APNs; the data gate on core-up blocks their internet. This
  replaces "internet APN removed" in the two entries below. Lines that lost the APN before this get it back once
  (`python -m app.bss_lines.data_repair_cli`, deploy/bss-app/README.md).
- **Decided 2026-12-01 (project lead), a plan ending stops browsing, never calls.** An expired line, like an
  out-of-data one, has no internet but makes and receives calls and texts paid from its airtime, as other
  operators do. Only a suspended or terminated line is refused. This replaces the "only receives" rule of
  2026-11-30 below for what the line may send; the network side (internet APN removed, ims APN kept) is
  unchanged (replaced 2026-12-11, above: the internet APN is kept and the data gate stops the data). Still to prove in the lab: that phones attach with only the ims APN (Open5GS 2.8 rejects an
  attach that names an APN the subscriber lacks).
- **Decided 2026-11-30 (project lead), an expired line only receives** (what it may send replaced on 2026-12-01, above). Before, expiry called `/deactivate`, which took the
  line off the network: no calls, no texts, no USSD, so the customer could not text a recharge PIN to 555 or dial
  `*555#`, and only an agent could bring the line back. Now the internet APN is removed and the ims APN stays. The line
  can receive calls and texts, call the free numbers (112, 199, customer care), text 555 and use USSD. bss-app's
  prepaid control (ADR 0013) refuses every other call and text from it, before `CALL_CHARGING_FROM` too. Renewing
  (auto-renew from the wallet, or a purchase) brings the internet back. Lines that expired before this change were
  deactivated and stay off the network until renewed; moving them is a separate, written decision.
- A number taken back from a terminated line is quarantined for a period compliance sets. **No value is decided**, so none is written here and code must not default one (decision 4). Any value used to run the demo is a setting labelled demo only, never a built-in default.
- **Decided 2026-10-23, reasons:** every care action (suspend, reinstate, terminate) carries a reason from a short fixed list plus free text. Starting list: `fraud`, `non_payment`, `customer_request`, `lost_sim`, `other`. @capitanaserdel and @ml-lawarn edit the list before RatelDesk is built.
- **Decided 2026-10-23, failure in the middle of a transition:** if RatelLink fails, the line's state does not change, the call is retried with the same `Idempotency-Key`, and an alert fires after repeated failure. **Decided 2026-10-28, the retry:** there is no retry loop inside a request. The caller (RatelDesk, "try again") repeats the call with the same `Idempotency-Key`, and an alert fires after 3 failures in 10 minutes.

## Plans, bundles, wallet and ledger

Money is whole kobo, never a decimal. Time is stored and sent as UTC, epoch seconds on the wire.
Both are engineering rules ([ENGINEERING_RULES.md](ENGINEERING_RULES.md)); the Build Plan itself
says only that usage intervals align to UTC.

- When enabled, registration includes 3 GB (3,000,000,000 bytes) for seven days from activation and ₦500 ordinary prepaid airtime. The airtime carries over. The offer is once per newly activated line, including eligible reserved lines. Existing active lines, replacements and retries receive no further grant.
- The welcome package uses the Ratel Week profile. The normal retail price still applies to later purchases. The ledger records the airtime as `welcome`, outside paid top-ups and money received. There is no registration debit, purchase or VAT entry.
- A **plan** has `plan_id`, name, `price_kobo`, `validity_days`, `data_bytes`, upload and download speeds, channels, `on_exhaustion` (`slow` or `stop`) and slow upload and download speeds. States: `on_sale`, `retired`.
- A **bundle** has `bundle_id`, name, `price_kobo`, `validity_days`, `data_bytes` and channels. States: `on_sale`, `retired`.
- Each plan period or bundle bought creates one **allowance bucket** with total bytes, used bytes, `valid_from` and `valid_to`. Data left in an expired bucket is lost. **There is no rollover in the first release.**
- The **wallet** holds `line_id` and `balance_kobo`: cash the customer can spend on plans and bundles.
- The **ledger** is append-only. A wallet's balance always equals the sum of its entries. A nightly job checks that and alerts on any mismatch ([ADR 0009](adr/0009-ledger-append-only-in-the-database.md)).
- **VAT** is recorded as its own ledger entry so reports can separate it. Rate: 7.5% at the time of the Build Plan, to be confirmed by finance (decision 7). Demo value: 7.5%.
- The kinds of ledger entry are not specified. Code marks them `TODO(PRD)`.
- **Decided by the project lead (2026-12-20): a line can move to another plan.** Staff who may sell can move a line to any plan on sale (`POST /v1/lines/{line_id}/plan`); a retired plan cannot be moved to, and a terminated line cannot be moved. The move takes no money and adds no allowance: buying the new plan is a separate purchase, and RatelDesk does both in "Renew or change plan". What the line already bought stays valid until it ends. The new plan's speeds are sent to RatelLink first (full speeds for an active line, slow speeds for an out-of-data line on a plan that slows); if RatelLink refuses, the line stays on its old plan. The phone gets the new speed at its next attach. The move is written in the line's history with who made it. Before this, a line on a retired plan could not be renewed at all.

### Plan purchases through SMS 555 and USSD

A confirmed plan purchase sets the new base plan as part of the same transaction as the airtime
debit, data, receipt and history entry. The customer's existing data retains its expiry. A renewal
of the current plan adds data without a plan change. A bundle, failed purchase or replay leaves
the base plan alone. A new plan purchase is one-time unless the customer explicitly chooses
automatic renewal. A one-time purchase or Desk plan change clears earlier consent. Renewals
require both the rating switch and consent for the current price, including after a top-up.
Existing lines start with no consent. Turning renewal off keeps all current allowances.

Text STATUS or STOP to 555. RENEW ON quotes the current plan and requires ON plus the code.
For PLAN purchases, YES plus the code buys once and AUTO plus the code opts in. Dial *123#
and choose 5 to manage renewal or 3 to buy. Desk agents can change the setting from the line
overview with customer approval. Line history records who changed it. With consent and
enough available airtime, renewal can occur as soon as usable data runs out or expires.

For an active line, only a different speed profile requires a RatelLink data update. A rejection
rolls back the purchase. If a reply is lost, the app tries to reapply the committed profile under
the line lock. Check `line.plan.speed_sync_failed` for cases needing reconciliation. A restored
line takes its speeds from its new plan. Existing phones pick up new speeds at their next attach.

## Rating loop

- Every 300 seconds it takes usage records not yet rated and deducts each from the line's buckets, soonest expiry first.
- It marks each record rated in the same database transaction as the deduction, so a crash never rates a record twice.
- When the last bucket runs out the line moves to `out_of_data` through the state machine. When validity ends without renewal it moves to `expired` the same way.
- A line can use up to about five minutes of data past zero before it is noticed. Accepted for the demo.
- Calls are not rated for the demo (VOI-7).

## Vouchers

- A card has a 16 digit PIN (15 digits plus a Luhn check digit) that the customer types alone, and a 20 digit number printed as its serial (ADR 0015). Cards printed before 2026-11-29 have a 14 digit PIN used with the card number. The PIN is stored hashed, never in plain text.
- States: `requested`, `approved`, `sent_to_printer`, `in_stock`, `on_sale`, `used`, `expired`, and `locked` for lost or stolen cards.
- At most 5 failed redemption attempts per hour: per phone number for a PIN typed alone, per card number for an older card. A PIN with a wrong check digit is refused and not counted.
- A voucher redeemed twice credits exactly once.

## Payments

- One gateway for the first release: **Paystack**, in test mode until the project lead says otherwise (decision 6, closed 2026-10-28; see [DECISIONS_PENDING.md](DECISIONS_PENDING.md) item 11). OPay comes after the demo.
- A payment is final only when Paystack reports it reversed or cancelled, or when it is still unfinished 24 hours after it started. Paystack's `abandoned` (not finished yet) and `failed` (a declined card attempt) leave it open, because the customer can try another card on the same payment. A payment is never credited without a verified success.
- Credit a payment only after verifying the webhook's signature and re-querying the transaction with the provider.
- `provider_ref` is unique, so a webhook delivered twice credits once.
- One payment row per provider transaction, with provider, `amount_kobo`, status and `line_id`.

## Customers and KYC

| Field | Notes |
| ----- | ----- |
| `customer_id` | Key |
| `name` | |
| `phone` | Contact number, separate from the line's MSISDN |
| `email` | |
| `id_type` | Type of identity document. Allowed values open (decision 3). **Demo value:** `NIN` only |
| `id_number` | The Build Plan says to capture the customer's NIN at registration |
| `address` | Format open (decision 3). **Demo value:** free text |
| `kyc_status` | `pending`, `verified` or `rejected` |
| `blocked` | A separate flag, not a `kyc_status` value |
| `date_of_birth` | Optional. Needed for the NIN check below |
| `state_of_origin`, `lga` | Optional. Typed at registration for the NCC monthly KYC report (BIA does not return them) |

- No line activates until `kyc_status` is `verified`.
- The verification rules (which documents, who verifies, what a rejection means) are compliance's. The Build Plan says to confirm the current NCC SIM registration requirements with them before the pilot. Open (decision 2).
- RatelPay shows none of these fields (TOP-2). RatelDesk is served only on the office network and the VPN.
- **Decided by the project lead (2026-12-14): the NIN check.** Staff who register customers can check the NIN with BIA, Ratelplus's NIN verification provider; RatelDesk does it right after a registration. When the name and date of birth typed at registration match the NIMC record, a `pending` customer becomes `verified`, with `bia` as the actor in the history. The name matches when NIMC's first name and surname are both among the typed names, in any order, ignoring case and accents. Anything else (a mismatch, no record, BIA unavailable) changes nothing and an admin decides as before. A `rejected` customer is not verified by a match. Each lookup is charged to the BIA wallet, so there is no lookup without an 11 digit NIN or a date of birth, and none for the same customer within ten minutes. On a match, NIMC's record (names, date of birth, gender, phone, address, photo) is kept in `customer_nimc_record` for the NCC monthly KYC report; a later match replaces it. A record that does not match is not kept, since a mistyped NIN returns a stranger's record.
- **Decided by the project lead (2026-12-14): the NCC monthly KYC report.** An Excel file in NCC's 17 column template, downloaded by an admin for one month. One row per NIN of a customer whose KYC is verified, whose NIN matched NIMC in that month (WAT), and who holds a number that is not terminated; several numbers share one cell, written as 0XXXXXXXXXX. Contact phone is the one typed at registration; the address is NIMC's. Registration status is Completed once any of the customer's lines was activated (COMPLETED AT is that first activation), otherwise Pending. Registration mode is Agent, as every registration is made in RatelDesk. Every cell is text, so leading zeros stay. Each download is logged with who and which month.
- **Decided (engineering rule, [SECURITY_AND_PRIVACY.md](SECURITY_AND_PRIVACY.md)):** the NIN and every field above are personal data. They never appear in logs, tests or the repository. The Build Plan text does not state this.

## Staff access (RatelDesk)

**Decided 2026-10-23, demo only:** two roles, `agent` and `admin`. Every change is audited. Accounts
and sessions follow decision 13 in [DECISIONS_PENDING.md](DECISIONS_PENDING.md). The real roles are
reviewed before the pilot.

**Decided 2026-11-28 (project lead), [ADR 0014](adr/0014-rateldesk-roles-and-a-read-only-network-page.md):**
four roles, adding `noc` (network operations: lines, plans and the network, not customers or money)
and `auditor` (reads every record, changes nothing). RatelDesk shows each person only the pages and
buttons their role allows; the API checks every call again.

**Decided 2026-12-30 (project lead), [ADR 0021](adr/0021-the-noc-sees-every-call.md):** admins and
`noc` also see every finished call of the last 7 days with both phone numbers, so the NOC can tell
whether calls go through. No export. Names, identity and money stay hidden from `noc`. TODO(network
lead): confirm when the page warns (at least 10 calls in 30 minutes, half or more not getting through).
**Since 2026-12-31, [ADR 0022](adr/0022-calls-going-on-now.md),** they also see the calls going on now, with both
numbers, and the most calls at once. The list is replaced every minute and not kept.
**Since 2026-12-31, [ADR 0023](adr/0023-call-records-with-their-carrier-cost-and-an-export.md),** a Call records page shows every finished call with its
carrier, what it is rated at and what was charged, whole days at a time and further back than 7
days. Admins, `noc` and auditors read it. Only an auditor may export it, with a reason, and each
export is in the audit log. The rated cost takes no money.
**Decided 2027-01-02 (project lead):** wherever staff see a call to or from another network, RatelDesk names that
network (MTN, Airtel, Glo and so on), by the number's first digits in the NCC's numbering plan. A number moved to another
network keeps the name of its first one, so the name is for reading only: it never decides a price, a route or a carrier
bill.
**Decided 2027-01-02 (project lead):** a call that failed inside our network because our customer dialled a number that
cannot be right (no 0 in front, too few digits, too many digits) is a **Wrong number dialled**: its own type, with the
reason, in no network's figures and not in the "Calls are failing" warning. An answered call, or one offered to a carrier,
is never one.

**Decided 2026-10-27 (project lead), first release, M-26:** staff sign in with an email and a
password; the server keeps the session and sets an `HttpOnly`, `Secure`, `SameSite=Strict` cookie.
A session lasts 8 hours at most and ends after 30 minutes without use. Five wrong passwords in a
row lock the account for 15 minutes. A password is at least 12 characters. There is no sign-up: an
admin makes accounts (see the next decision). An `agent` sells and looks after lines (register a
customer, sell a SIM, buy a plan or bundle for a line from its wallet, activate, suspend, reinstate). Only an `admin` registers a customer as already
`verified`, verifies or rejects a customer afterwards (a pending customer, or a rejected one with new documents; a verified customer is not taken back, until compliance says what happens to their lines), or terminates a line. Every registration and decision is in the customer's history with who and why. TODO(PRD): the permission split, the lockout and the session
lengths are the project lead's choices for the first release, to be confirmed with the product
owner and compliance before the pilot.

**Decided 2026-12-24 (project lead), [ADR 0020](adr/0020-staff-accounts-managed-in-rateldesk.md):**
admins add, change, disable and reset staff accounts in RatelDesk. Each change asks for the admin's
own password. The person gets a one-time setup code, valid for 24 hours, and chooses their own
password. Nobody changes their own account there, and accounts are never deleted. Admins and auditors
see the accounts and the audit log. The log also records SIM and number imports and each NCC report
download. `staff_cli` on bss-app stays for the first admin and for recovery.

## SIMs

**Decided 2026-10-10 (DECISIONS_PENDING.md item 4):** importing a SIM for an IMSI that already exists
with the same keys changes nothing (200). With different keys it is refused with 409 and the keys are
never overwritten. Changing a SIM's keys becomes a deliberate admin action later.

## Addresses and sessions

- **Rule:** RatelLink gives every line a fixed IPv4 address on the internet APN at activation, from `10.45.0.0/16`, and no line is activated without one. The IMS APN uses its own pool, set by the network team. The meter relies on this to map addresses to IMSIs.
- **Decided 2026-10-22 (network lead):** the internet session is IPv4 only (Open5GS session type 1), because the meter counts IPv4 addresses and IPv6 would pass uncounted. The live core was changed on 2026-10-22 (SMF pool, UPF pool, `ogstun`, and both lab subscribers) and RatelLink writes the internet session as type 1 in the subscriber template, so a new line does not come up IPv4v6 again. A live phone attach to confirm it is still pending.
- **Decided by the project lead (2026-12-19): desk phones.** Ratelplus sells fixed wireless desk phones that share their internet over WiFi. Their WiFi only reaches the internet in RatelLink's router mode (an attach-only session first, ADR 0019), so a line has a device: **phone** (default) or **desk phone with WiFi**. Staff choose it at sale (Sell SIM, the SIM and number step), and anyone who can sell lines can change it on the line's page to fix a wrong choice. Activating a desk phone line sets router mode in RatelLink first. A phone on a desk phone line gets no internet, and a desk phone on a phone line gets no WiFi internet; after a change the device is powered off and on. The devices themselves are not tracked in RatelDesk yet (no stock, serial or price).

## Call and usage records

Fields as the Build Plan lists them; the agreement with the network team is in
[call-record-agreement.md](call-record-agreement.md).

**call_record** (PostgreSQL, one row per call): `call_id` (unique; the API upserts on it, so a replay
overwrites instead of adding), `from_msisdn`, `to_msisdn`, `started_at`, `answered_at`, `ended_at`,
`end_reason`, `sip_code` (the network's own code, optional), `route_attempts` and `route` (which carriers the
call was offered to and which one carried or ended it; both empty for a call that touched no carrier). The allowed `end_reason` values, and what from and to mean, are open (decision 8).

**live_call** (PostgreSQL, one row per answered call that has not ended): `call_id`, `from_msisdn`, `to_msisdn`,
`started_at`, `answered_at`. Replaced as a whole every minute; **live_call_report** (one row) says when.

**usage_record** (PostgreSQL, one row per line per 300 second interval): `imsi` plus `period_start`
(unique), `period_end`, `ue_ip`, `apn`, `bytes_up`, `bytes_down`, `source`, `record_id`. Packets from
the phone's address count as upload, packets to it as download.

How they are produced:

- The S-CSCF writes a record when each call starts and ends (Kamailio `acc` and `dialog` modules, into RatelVoice's MySQL). Every 60 seconds the agent joins each call's start and end into one record and posts it to the RatelMeter API. The lab does not do this yet: see the lab finding in the call record agreement.
- Every 300 seconds the data agent reads per-address counters on the `ogstun` interface, subtracts the previous reading, maps each address to an IMSI with `GET /v1/assignments`, and posts the batch. The internet session is IPv4 only so that every byte is counted (see Addresses and sessions).
- Intervals align to the clock in UTC (00:00, 00:05, 00:10 and so on), so a replayed interval always lands on the same key. Intervals with zero bytes are skipped. The agent reads just after each boundary, so a record is labelled with the interval that has **just ended**: what it reads at 10:40:00 is posted as 10:35 to 10:40. (Until 2026-11-09 the agent labelled it 10:40 to 10:45, five minutes late; records stored before then are shifted by one interval.)
- A reading lower than the last one means the UPF or its host restarted, so the new reading counts from zero.
- The agent keeps each address's previous reading on disk after every tick, so restarting the agent loses nothing: it waits for the next boundary after a restart (a tick in the middle of an interval would overwrite an interval already posted), and that tick counts everything since the saved reading into the interval it closes. The readings are saved **before** a batch is posted or spooled, so a crash in between can lose one interval but can never count it twice. A reading older than 23 hours is not resumed from (a released address is held for 24 hours), and the agent starts from a baseline.
- If the API is unreachable the agent spools to disk and replays in order. Nothing is lost and nothing is counted twice.
- Clocks on core-up and the voice VM stay synchronised over NTP, because every record's key and every call's duration depend on them.
- A released IP address is not given to another line for 24 hours, so a late counter reading is never charged to the wrong person. This is **enforced by RatelLink's allocator** (it records release times in `ip_allocation.released_at`), not by Open5GS and not by the assignments endpoint. `GET /v1/assignments` lists current addresses and those still on hold ([DECISIONS_PENDING.md](DECISIONS_PENDING.md) item 52). A phone that is attached without a fixed address can be given a recently released one from the SMF's own pool, so the fixed addresses must be outside the SMF's dynamic range (N2 in [RATELCORE_INTEGRATION_FACTS.md](RATELCORE_INTEGRATION_FACTS.md), still open).

## Out of scope for the demo

Charging for minutes (VOI-7), rollover of unused data, and everything in the Build Plan's "What not
to build yet" list. **Decided 2026-10-23:** charging for minutes and rollover are not wanted for the
demo, and are revisited after it.

## Demo journeys

**Decided 2026-10-23 as a draft** for the team to confirm against what can be finished by the code
freeze on 2026-11-23. The Build Plan says RatelDesk and RatelPay are done when "the four journeys in
the PRD" run through the screens without anyone touching the API by hand, but does not list them.

1. Register a verified customer’s SIM. Check included data, airtime and the welcome SMS on activation.
2. Top up with a voucher or a payment.
3. Run out of data and be slowed or cut (`out_of_data`), then buy a bundle and be restored.
4. Suspend a line with a reason and reinstate it.

## Open decisions

"Owner" is who can answer. A row is closed when its **Status** says so, with a date.

| # | Decision | Owner | Status |
| - | -------- | ----- | ------ |
| 1 | Does the original PRD exist? | Project lead | **Closed 2026-10-23 by the project lead: it does not exist.** It is not in the repo, in the project or with the Build Plan's author. This page replaces it |
| 2 | Current NCC SIM registration and KYC verification rules | Compliance | Open. Asked: TODO date |
| 3 | Allowed `id_type` values and the address format | Compliance, RatelBSS developers | Open. Demo values above |
| 4 | Number quarantine period after termination | Compliance | Open. No value set; code must not default one |
| 5 | Data retention for customer, usage and call records | Compliance | Open |
| 6 | Payment provider | Project lead, finance | **Closed 2026-10-28: Paystack** (OPay after the demo; finance still to confirm fees) |
| 7 | VAT rate | Finance | Open. Demo value above |
| 8 | `end_reason` values and the meaning of from and to in a call record | Network team, RatelMeter developers | Open |
| 9 | Reason values for care actions | Customer care, RatelBSS developers | **Decided 2026-10-23** (starting list above) |
| 10 | What happens when RatelLink fails mid-transition | Project lead, RatelLink developers | **Decided 2026-10-23** (above); retry policy decided 2026-10-28 |
| 11 | Staff roles for RatelDesk | Project lead | **Decided 2026-10-23, demo only** |
| 12 | SIM re-import with different keys | Project lead, network team | **Decided 2026-10-10**: 409, never overwrite |
| 13 | Charging for minutes and rollover after the demo | Product owner | **Decided 2026-10-23**: not for the demo |
| 14 | The four journeys | Product owner | **Decided 2026-10-23 as a draft**, team to confirm |

## Change log

| Date | Change |
| ---- | ------ |
| 2026-10-23 | First draft by the project lead from the Build Plan and the network lead's extract. |
| 2026-10-23 | Review by @CaptRaven against the Build Plan: addresses and sessions rule added, released-address rule corrected, quarantine demo value removed, UTC and NIN rules marked as engineering rules, extract authorship corrected. |
| 2026-12-20 | A line can move to another plan on sale (plans section); the line page's "Renew plan" becomes "Renew or change plan". |
