# Ratelplus 555 over legacy SMS

**Server two · 29 December 2026 · Passed in isolation**

The test used an attached, synthetic subscriber without an IMS registration or an HLR
phone number. The simulated handset exchanged SGs SMS with real OsmoMSC, OsmoSTP and
OsmoHLR processes. The bridge contacted the RatelPay application over HTTPS using a
freshly migrated PostgreSQL 16 database. A local HTTPS fixture represented RatelLink.
No test connected to a live radio, SIM, payment processor or subscriber account.

## What the customer would see

| Test | Confirmed result |
| --- | --- |
| Mixed-case `bAl` from the simulated phone | A reply from 555 reported ₦500 and no data. |
| Redeem a ₦1,000 test voucher, then reuse it | The first request credited the account. The second added nothing. |
| Send `BAL` with the same handset message reference as before | ₦1,500, including the new credit. |
| Request `PLANS`, then quote Ratel Lite | The quote displayed ₦1,000. No debit before confirmation. |
| Confirm once and resend the code | One purchase of 3 GB. The expired billing line became active with ₦500 left, Ratel Lite, an expiry date and auto-renewal off. |
| Try to spend another ₦1,000 | Insufficient funds. No change to balance or allowance. |
| Confirm two separate 500 MB bundles for ₦100 each with identical phone references | Two unique quotes and two debits. Retries cost nothing. The final balance was ₦300 and 4 GB. |
| Restart the process and repeat the voucher, confirmation and bundle request | The balance stayed at ₦300. The new request required confirmation. |

The billing check compared ledger entries including tax, remaining balance, plan, renewal
state, data allowances and the simulated network reactivation request. This verifies the
billing state and request to restore service. A real phone browsing after purchase remains
untested.

## Routing, privacy and regressions

- Only 555 used the bridge. A text to 5551 continued through ordinary MSC storage.
- A signal-only test identity received no response and incurred no charge. Barred, missing
  and invalid identities and failed lookups were also checked in the offline tests.
- With the bridge disconnected, the phone simulator received an error. No 555 command
  remained in the SMS database. Checks found no test PIN in that database or in the
  captured MSC, bridge and PostgreSQL logs.
- The standalone process started with file-based test credentials and validated TLS.
  Twelve dedicated tests and the existing 555, USSD, prepaid, customer SMS and SMS centre
  configuration test scripts passed. The existing handler and IMS startup were unchanged.
- The isolated nginx relay required valid credentials and verified the lookup certificate.
  It refused a write to the lookup route, call authorization, queued SMS access and activation.

## Remaining checks

[The implementation notes](README.md) describe the required MSC patch and rollback.
Confirm the route on a physical non-VoLTE handset after deployment. No previous customer
requests were replayed.
