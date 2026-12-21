# SIM status and welcome validity

RatelDesk separates administrative SIM service from allowance state. An active SIM can have an expired data plan. The APN comparison checks provisioning, not coverage or the current firewall state. Stopped and expired lines retain both data and IMS APNs. A data-only restriction applies at core-up.

New welcome activations credit airtime once and record the exact offer, volume and validity in welcome_window. No dated allowance, reminder or renewal is generated during the wait. Ordinary paid purchases keep their own start dates. Existing grants keep their dates. A separately authorised data-only replacement has no ledger entry and keeps the original history.

## Observing first connection

Run deploy/core-cp/welcome_connections.py every minute under an account that can read the MME journal. Use a mode 0700 directory with a private key file named `key` containing a unique, high-entropy bearer value matching `WELCOME_ATTACH_KEY` on the billing app. Initialise `through` to the deployment time in Unix seconds before accepting new grants. Keep state files private. Never reuse the monitoring, payments or metering key.

Only a successful home LTE Attach complete starts the clock. A request, rejection, unidentifiable event, SIM sale or failed SMS cannot trigger it. Journal event time is preserved to microseconds. The collector submits short batches by HTTPS PUT to the existing private reports route. It refuses redirects. No SIM keys, message content or subscriber identifiers go into collector output. Billing takes the line lock and rejects future dates, ignoring stale and duplicate events. A paid purchase still opens its normal data access. An otherwise pending line keeps data held until confirmation, leaving calls and SMS alone. Allow one collection minute plus the usual gate refresh for data access.

## Operations

Check the timestamp in `through` and the most recent acknowledgement. If it falls behind, check journal access, TLS, clock drift, the key and the receiver response. A failed upload leaves the checkpoint unchanged for replay. Investigate missing events before journal rotation. To pause, stop the observer schedule. Preserve its checkpoint and the database. Do not activate new welcome lines while the observer is offline. A rollback must preserve all outstanding entitlements. The migration refuses to drop a populated table.
