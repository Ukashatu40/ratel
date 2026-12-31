# SMS to 555 without IMS

This optional transport requires a separate change to the legacy MSC.
It does not start with the voice stack. It cannot give a phone VoLTE, USSD or radio coverage.
A handset must support SMS over SGs and be attached for that service.

See [the server-two results](LAB-RESULTS.md) for ledger outcomes, failure tests and remaining checks.

## How a request travels

1. The MSC receives a mobile-originated SMS. The patch selects exactly `555` before
   ordinary message logging and persistent storage. A missing bind returns an error.
   Other destinations, including `5551`, continue through the existing code.
2. A dedicated SMPP 3.4 transceiver on loopback receives the identity from the MSC's
   attached subscriber record. This works with an HLR using `no-msisdn`. The sender
   never supplies an account number. The transport rejects non-handset, multipart,
   malformed and unsupported requests before billing.
3. The Python bridge looks up the attached IMSI through RatelLink's
   `GET /v1/lines/{imsi}` for every request. Only an active mapping with an assigned
   national number can use self-care. Stock, barred and unknown lines, and failed
   lookups, produce no billing operation and no reply. Delivery acknowledgement
   reports transport acceptance only. It is never proof of payment.
4. The existing [SMS command handler](../ussd_as.py) uses the SMS catalogue and
   RatelPay. Replies go back from `555` to that same attached identity in transaction
   mode. No historical texts are imported, replayed or scanned. This route does not
   forward unsolicited notifications, change HLR records or intercept calls.

| Customer sends to 555 | Expected behavior |
| --- | --- |
| `BAL`, `BAL 2` | Read current airtime, data and per-bundle expiry. |
| `CARD <16-digit PIN>` or the PIN alone | Redeem against the sending line only. |
| `PLANS`, then `PLAN <id>` | Get a price and a five-minute confirmation code. |
| `YES <code>`, `AUTO <code>` or `NO` | Buy once, opt in to renewal, or cancel. |
| `BUNDLE <number>` | One-time quote. Reply `YES <code>` to buy or `NO` to cancel. |

Commands ignore case. Do not forward a customer's voucher PIN or record message bodies.
Quotes live in the receiving process. A restart or a change of SMS transport can require
a fresh quote. If the handset disconnects after acceptance, the reply may be lost.
Check `BAL` and the ledger before repeating a purchase. There is no automatic retry of a debit.

## Safeguards and limits

- One request at a time per SIM, at most 16 pending. Lookups and financial commands run
  serially away from the socket reader. Replies can be in flight for different SIMs.
  The bridge has a short in-memory duplicate cache for repeated requests. Balance reads
  always refresh. No raw command or PIN goes into a cache key or a billing reference.
- RatelPay enforces one voucher redemption. Legacy bundles use the same quote slot
  as plans. Each new order gets a random billing reference and an eight-digit code.
  A repeat before confirmation returns the pending code. Confirmation consumes it
  before I/O and rechecks the offer. A new order after confirmation works even with
  the same handset reference. IMS keeps its existing purchase behavior.
- One SMS per reply. Oversized output is replaced with a request to recheck balance.
  Multi-part commands are rejected. No unsolicited retry queue is introduced.
- Use the default restricted log level, no SIP/SMPP message dumps, no core dumps and no
  external proxy. Verify that downstream access logs redact subscriber paths and request
  bodies. Existing stored messages remain a separate operational matter.

## Build and reproduce in isolation

Use an empty, private Linux test directory created by `mktemp -d /tmp/ratel-legacy555.XXXXXXXX`.
Use a clean test environment with no production settings. Copy the `network/voice/ussd`
directory into the same relative path. The standalone unit tests need only Python 3.12.

```sh
python3.12 -B network/voice/ussd/test_legacy_555.py
```

The native trial used Ubuntu's `osmo-msc_1.6.3+dfsg1.orig.tar.xz` from the signed Jammy
source index, SHA-256 `d8553a78789b3c5ea67c256567cce0252174ea5f512c3b81196ed87c48c26527`.
Apply [the exact patch](osmo-msc-1.6.3-555.patch) with `patch --batch -F0 -p1` inside
the extracted source. Build in a temporary tree with SMPP enabled (`--enable-smpp`,
libsmpp34), SCTP and the matching Osmocom libraries. Place the test executable at
`build/msc`. Do not install it over the system package. Keep matching OsmoSTP, OsmoHLR,
libdbi and its SQLite driver available in the lab.

[The harness](lab/trial.sh) expects a fresh network namespace with loopback only.
It creates a private HLR, VLR, SMS database and a random SMPP secret per run.
The native test uses a new user and network namespace on a host allowing them.

```sh
env -i PATH=/usr/bin:/bin unshare -Urn bash network/voice/ussd/legacy/lab/trial.sh
```

For the full trial, stage `services`, `tests`, the application test dependencies in
`env`, OpenSSL and PostgreSQL 16 in the lab. In a new, disconnected network namespace
with loopback up, run the same script with argument `billing` as an **unprivileged**
test user. A separate bundled test build can use `pgbuild/build/msc-pg` linked to
the temporary `bin555` libraries and a relative `./dbd` driver directory. The harness
starts a private Unix-socket-only PostgreSQL cluster and migrates it. It generates
temporary TLS credentials, uses the billing app and a local RatelLink fixture, and
stops the processes on exit. Remove only the owned temporary tree after checking shutdown.
No handset, carrier, commercial voucher, production database or real radio participates.

## Deployment and rollback

The dedicated MSC bind must be loopback-only, policy closed, ESME `ratel555`,
`deliver-src-imsi`, a private password and **no prefix or default route**. The patch is
essential. An ordinary prefix route can include other destinations and leave sensitive
commands in the MSC's regular storage path.

The [separate bridge](../legacy_555.py) uses Python 3.12. The [service unit](ratel-legacy555.service)
loads private credentials named `bridge` and `smpp` and uses a dynamic user. Pin the billing
certificate with `SSL_CERT_FILE`. Configure both `RATEL_LINK_URL` and `RATEL_PAY_URL` as
the billing TLS origin followed by `/_legacy555`. The local SMPP port is `127.0.0.1:2775`.

Use the [proxy include](relay.conf.in) only inside the private billing TLS server.
Render the core address, trusted upstream addresses, certificate and protected include
paths locally. Install only the password hash of the random bridge credential for nginx
Basic authentication. Restrict the lookup to GET, verify the core certificate and keep
both application keys on the billing host. Keep the existing voice allow list intact.
Check nginx configuration before graceful reload.

Use a separate patched MSC executable and private config with a systemd ExecStart
override. Keep the original executable, configuration and SMS database in place.
Check the legacy queue, connections, IMS transactions and media before cutover.
Verify SGs reconnection, the local SMPP bind and both upstreams. For rollback, stop
the bridge, remove only this release's override, reload systemd and restart the original
MSC during a confirmed quiet window. Recheck SGs. Never restore an old queue over live
SMS. To remove the unused proxy, restore the previous include set, validate and reload.

Before a release, review and package the MSC change with a tested rollback, confirm
service isolation, schedule an approved idle window and verify one registered non-IMS phone
and one IMS phone. Check ordinary SMS, the full balance and voucher exchange, a single
confirmed purchase, receipt, subsequent data use and unaffected voice calls. The lab leaves
those live checks outstanding.
