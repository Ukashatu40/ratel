# Catalogue, airtime and voice charging

Decided by the project lead on 2026-11-24. The catalogue (plans, bundles, airtime limits, call
rates and the SMS price) is kept by an admin in RatelDesk. Nobody changes prices in code or SQL.
Prepaid control of calls and texts was decided on 2026-11-26 (docs/adr/0013).

## Rules

- Only admins change the catalogue (permission `manage_catalogue`). Every signed-in staff member can
  read it.
- Every change is written to `catalogue_audit`: who, when, what, and the reason they gave.
- A plan or bundle that has been sold is never edited. To change one, retire it and publish a new
  one. Customers keep the terms they bought.
- An offer lists the channels it is sold on: `desk`, `pay` (the RatelPay page), `sms` (short number
  555) and `ussd`.
- Airtime: the smallest top-up is 20 naira where no payment processor sets a floor. Card payments
  keep the gateway's floor (100 naira at Paystack) and the deployment's limits
  (`PAYMENT_MIN_KOBO`, `PAYMENT_MAX_KOBO`); the admin's card limits must stay inside them.
- Voice calls are paid from airtime after they end, per second of answered time, at the on-net rate
  when the other party is a live Ratelplus line and the off-net rate otherwise. VAT is its own
  ledger entry, as for purchases. The call-charging job (`calls_cli`, every minute) charges each call
  record once, and the caller gets an SMS with the duration, the cost and the balance after
  (docs/customer-sms.md).
- The wallet never goes below zero. A call the wallet cannot cover takes what is there and the rest
  is recorded as uncovered (`call_charge.uncovered_kobo`).
- Charging starts at `CALL_CHARGING_FROM` (in `ratel-app.env`, a time with its UTC offset). Calls
  that ended before it are marked done at no cost (`call_charge` row with rate 0, charged 0,
  uncovered 0): test and rehearsal calls were never priced. Unset, no call is charged at all.
- Every call is also **rated**: the same job writes what the call costs under the tariff of its
  start to `call_rating`, once, whether charging is on or off ([ADR 0023](adr/0023-call-records-with-their-carrier-cost-and-an-export.md)). It is the
  charging sum (`call_cost`) and takes no money. RatelDesk's Call records page shows it beside what
  was charged: once charging is on, a call where the two differ is a finding. A call from another
  network or to a free number is rated 0. A call made before the first approved tariff is rated at
  that first tariff: there was no approved price then.

### Voice tariffs

In RatelDesk, open **Plans & Bundles → Voice tariffs**. An admin can save a draft with a reason.
A draft is never used for pricing. Check the call cost preview and use the optional carrier cost
to estimate the remainder after VAT for one full minute. This input is local to the browser.
It excludes other expenses and assumes the quote is the cost of a full minute.

Once the written tariff approval is verified, review the saved draft, record its document reference,
give a reason and confirm the prices. Keep the document in the compliance register. Desk records the
reference and the staff attestation. It has no connection to the regulator. Apply immediately or
choose a future time in WAT. A scheduled change can be withdrawn before its start. To replace current
rates, draft another change. Catalogue readers see rates and history. The newest 50 revisions are
shown and the full audit trail is retained. A stale write cannot replace a newer proposal.

The deployment's charging time is read-only in Desk. Publishing a tariff never enables charging.
Until the first approval takes effect, the existing catalogue rates remain the baseline. The general
settings endpoint requires both rates to echo the current prices and never updates the baseline.
Each revision and its catalogue audit entry commit together. Only the most recent pending change may
be withdrawn, so a withdrawal always targets the immediately preceding revision.

Prices include VAT. Whole kobo per minute × answered seconds ÷ 60 is rounded up once per call to
whole kobo. A reservation fixes both the price and destination class at setup. A legacy hold keeps its
price. A record without a hold uses the rates at call start, even if settlement runs after a change.
Apply the additive migration before upgrading Desk and the app. No charging environment settings,
call routes, SMS settings or SIM records are changed by the migration.

### Prepaid calls and texts (ADR 0013)

- At call set-up the P-CSCF asks `POST /v1/pay/calls/authorize`. A billed caller's call is limited
  to what their available airtime buys at the call's rate (available: the balance less what other
  running calls hold), at most three hours, and that money is held (`call_reservation`). Less than
  ten seconds of airtime refuses the call. The P-CSCF ends the call at the limit.
- At hang-up the P-CSCF reports `POST /v1/pay/calls/end`: the hold shrinks to the call's cost and the
  rest is free at once. The call is still charged from its call record as above, which settles the
  hold. A hold nobody settled stops counting 15 minutes after its limit would have ended.
- Never refused or limited: calls to `FREE_CALL_NUMBERS` (112, 199, and customer care once it has a
  number), every call before `CALL_CHARGING_FROM`, and calls to a Ratelplus number from callers that
  are not a line in RatelBSS (lab SIMs put straight into the HSS). Once charging is on, such a caller
  calling another network is refused (`off_net_not_billed`): the carrier would bill Ratelplus and
  nobody would pay. Test SIMs that must still call out are listed in `OFFNET_UNBILLED_CALLERS`. A suspended line cannot call. An expired or out-of-data line has no
  internet but calls and texts from airtime like an active one (decided 2026-12-01).
- If bss-app does not answer in time, the P-CSCF lets the call through with a two-minute limit.
- Texts: before queueing a text from a phone, the SMS centre asks `POST /v1/pay/sms/charge`. A text
  to another Ratelplus number costs the SMS price (`sms_onnet_kobo`, 2 naira, VAT inclusive, set in
  RatelDesk), charged once per SMS centre message id, or is refused when the airtime does not cover
  it. Texts to 555 are free. Texts to anything else (other networks, other short codes) are refused
  and not charged: there is no SMS interconnect yet. Before `CALL_CHARGING_FROM` no text is refused
  or charged, and texts from SIMs that are not a line in RatelBSS never are.
- A Ratelplus number is a live line in RatelBSS, or a number in Ratelplus's own ranges
  (`RATEL_NUMBER_PREFIXES`, 234-form prefixes): SIMs put straight into the HSS have no line. The same
  rule sets the on-net call rate. (27 Nov 2026: with lines only, texts between lab SIMs were refused
  as "other networks"; the SMS centre change was rolled back the same night.)

## Starting catalogue (2026-11-24)

Entered by an admin in RatelDesk, not seeded by code. To be checked against our transit cost per GB.

| Kind | Offers |
| ---- | ---- |
| Daily bundles | 500 MB for 100 naira, 1.5 GB for 300 naira |
| Weekly bundles | 3 GB for 600 naira, 7 GB for 1,200 naira |
| Monthly bundles | 10 GB for 2,000 naira, 25 GB for 4,000 naira, 50 GB for 7,000 naira |
| Home (FWA) plan | 30 days at a fixed speed, slower after a fair use amount (values set in RatelDesk) |
| Call rates | on-net 10 naira a minute, off-net 20 naira a minute (defaults, set in RatelDesk) |
| SMS | 2 naira a text to another Ratelplus line (decided 2026-11-26, set in RatelDesk) |
| Voucher face values | N100, N200, N500, N1,000, N2,000 to start (decided 2026-11-27, set in RatelDesk; docs/runbooks/voucher-batches.md) |

## Not built yet

- Spoken announcements ("one minute left", "your balance is low", "the number is not available"):
  phase 2 of ADR 0013, once rtpengine can encode AMR.
- Night or weekend plans (needs time-of-day metering) and rollover of unused data.
- A second person approving a catalogue change before it goes live.
- Whether bundles must be filed with the NCC before sale: to be confirmed by the regulatory team.

## Where

| What | Where |
| ---- | ---- |
| Rules | `services/app/bss_money/domain/catalogue.py`, `domain/voice.py`, `domain/prepaid.py` |
| Catalogue API (RatelDesk) | `GET /v1/catalogue`, `POST /v1/catalogue/offers`, `POST /v1/catalogue/offers/{kind}/{id}/retire`, `PUT /v1/catalogue/settings`, `GET /v1/catalogue/audit` |
| Self-care by number (SMS 555, USSD) | `GET /v1/pay/airtime`, `GET /v1/pay/lines/{msisdn}/balance`, `POST /v1/pay/lines/{msisdn}/purchases`, `GET /v1/pay/bundles?channel=sms&include_plans=true` (or `ussd`) |
| Call charging | `services/app/bss_money/services/call_charging.py`, run by `calls_cli` |
| Prepaid calls and texts | bss-app: `POST /v1/pay/calls/authorize`, `POST /v1/pay/calls/end`, `POST /v1/pay/sms/charge`; `services/app/bss_money/services/prepaid.py`, `domain/prepaid.py`. Voice VM: `network/voice/prepaid` (P-CSCF and SMS centre), `network/voice/ussd` (relays to bss-app) |
| Proxy rule for the voice VM | `deploy/bss-app/nginx/add-selfcare-paths.py` |
