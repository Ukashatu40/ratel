# LTE recharge pilot

The site sends an exact Ratel LTE number to the dedicated RatelPay host. The hash
in the link prefills the number and optional amount and is removed immediately.
The checkout validates the number again in billing. The website has no merchant key.
The VOS portal, credentials and settlement paths stay separate.

## Prerequisites for a later release

1. Confirm that the **LTE merchant** is provisioned for
   [OPay Express Checkout](https://documentation.opaycheckout.com/cashier-create.html).
   Obtain its provider test configuration before testing the real API. Verify the
   cashier hostname for that account. The adapter restricts redirects to the named
   OPay checkout host for its environment. Never use the VoIP merchant as a fallback.
2. Provision a dedicated IPv4 address with an A record for `pay.ratelplus.net.ng`.
   Terminate TLS there using `deploy/bss-app/nginx/ratel-lte.conf.example`.
   Replace the documentation IP and certificate paths. Use the existing protected
   proxy header include. Expose only the exact page, order, catalogue, voucher and
   callback paths. Keep the origin and staff services inaccessible directly. Check
   certificate renewal and address ownership before enabling the exception.
3. Apply the additive Alembic migration `9d822fc5ae71` before starting the new app
   or rating job. Confirm the RatelDesk products intended for sale have the
   `pay` channel enabled, valid pricing and nonzero data.
4. Use the [environment settings](../ENVIRONMENTS.md) for the app and rating job.
   OPay is off by default. Test with `sandbox` first. Keep previous Paystack credentials
   available to reconcile outstanding Paystack orders. New LTE orders use OPay only.
   Verify a valid and an invalid notification against the
   [OPay callback specification](https://documentation.opaycheckout.com/callback-signature.html).
5. In a separate trial, configure the allowed IPv4 address on the gate and set
   `METER_AGENT_GATE_FREE_PORTAL=true` only after installing the two extra counter
   exclusions and the `free_portal` set in `ratel-meter.nft`. Keep the gate in enforce
   mode. On an existing installation, preserve current counters by inserting just
   the new set and exclusions before the existing counting rules in one reviewed
   transaction. Reloading the entire meter table resets counters. Reboot persistence
   needs the updated table file. Neither IMS nor signal-only stock needs to change.
6. Verify a registered phone in coverage with Wi-Fi and other mobile data off.
   Test both an expired line and a depleted line. Verify DNS and the TLS chain,
   both directions of the page traffic, access to the catalogue, ordinary browsing
   still blocked, and voice and SMS still available. Repeat on a line with data.
   DNS is governed by the existing gate. Only TCP 443 to the dedicated IPv4 address
   is excluded from byte accounting. Private DNS or IPv6-only clients need separate
   validation.
7. Enable the main site handoff with `NEXT_PUBLIC_LTE_RECHARGE=true` at build time
   once the portal works. The production gateway setting also adds the portal link
   to data-finished and plan-ended notices. The dedicated address is the direct
   entry point when ordinary websites are blocked.

## Shared billing address

Use this profile in place of steps 2 and 5 for an IPv4 address shared with Desk.

- Wait for the approved DNS record and a trusted certificate for the payment host.
  Install only `deploy/bss-app/nginx/ratel-lte-shared.conf.example` with the issued
  certificate paths. Verify Desk is still the default HTTPS site. Dedicate TCP 8443
  to this portal. Standard HTTPS redirects the root and handles the OPay callback.
  Keep the portal disabled if the hostname, certificate or listener is unavailable.
- Set `LTE_PAY_ORIGIN=https://pay.ratelplus.net.ng:8443` for billing and rating.
  The browser return and depletion notices use that port. The server callback
  stays on 443. Test both origins separately. Reconfirm cashier return URL support.
- Keep the shared address out of the gate and meter address sets. Leave
  `METER_AGENT_GATE_FREE_PORTAL=false`. After validating the dedicated listener,
  replace the example IPv4 in `deploy/core-up/ratel-lte-shared.nft.example`, verify
  all four comments are absent and check with `nft -c -f`. Apply once atomically.
  Persist the equivalent four rules before the drops and counters in their boot
  files. Keep other APNs and the signal-only isolation in place. Check that 443
  on the same address stays blocked on depleted lines and billed on active lines.
- To withdraw, delete only the four tagged rules by verified handles in a single
  transaction and remove the corresponding lines in the boot files. Do this before
  reusing the port. Preserve the server callback until all payments are settled.

## What works with an exhausted bundle

The HTML, styles, scripts, catalogue and order APIs share the same host. OPay
[bank transfer](https://documentation.opaycheckout.com/bank-transfer.html) and
[bank USSD](https://documentation.opaycheckout.com/bank-Ussd.html) instructions are
requested on the server. Confirm each method on the LTE merchant before enabling it.
USSD needs a supported bank-linked SIM. A transfer still needs a way to send money.
The hosted cashier and banking apps may require connectivity. Do not allow arbitrary
bank, cloud or shared CDN addresses. Voucher redemption stays on the portal.
For existing airtime purchases use MENU to 555 from the subscriber SIM. The public
order API never authorizes spending a line's airtime from its number alone.

## Verification and support

- An authenticated callback only triggers a [status query](https://documentation.opaycheckout.com/query-payment-status.html).
  The browser return cannot authorize delivery. The periodic job reconciles pending
  payments by provider if notifications or the browser return are missed.
- The payment row, ledger postings, VAT, receipt, plan change, allowance and purchase
  SMS share one transaction. The post-commit gate notification retains the 30-second
  reconciliation fallback. A plan purchase disables renewal and preserves old buckets.
- Check the opaque receipt in the support request against the provider order. For
  `payment.delivery_held` investigate changed eligibility or product terms. For
  `payment.amount_mismatch` compare currency and kobo. Reconcile or refund through
  the authorized merchant process before asking for a second payment. Do not send
  order tokens, PINs, provider keys or subscriber details in tickets.

## Pause and rollback

Disable the website handoff, then temporarily reject new POSTs to the LTE orders
endpoint at the dedicated proxy. Keep polling, callbacks and the rating worker active
through reconciliation of outstanding orders. Preserve payment history. To remove the
metering exemption, turn off the free portal flag and flush only the meter's
`free_portal` set after the agent has adopted the new configuration. Restore the prior
allowed addresses. Leave the subscriber block list and all IMS services in place.
