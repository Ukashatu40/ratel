# Which carrier a call went through

Since 31 December 2026 every call that touches the trunk gateway carries the carrier's name into
the S-CSCF's call rows, in the `route` column of `acc` and `missed_calls`.

## Why

Only the trunk gateway knows the carrier. Call records are built from the S-CSCF's rows, and the
S-CSCF only knows it handed a call to the trunk or got one from the I-CSCF. The trunk accepts
incoming calls from two carriers and recorded neither. Without the route nobody can hold a
carrier to account for failed calls, or put our minutes beside a carrier's invoice.

## How it travels

A private header, `X-Ratel-Route`, written only by the trunk gateway.

| Call | Where the trunk puts it | Value |
| --- | --- | --- |
| Comes in from a carrier | on the INVITE it passes to the I-CSCF | `ICN` |
| Goes out, still ringing | on the provisional answer | `ICN` |
| Goes out, final answer | on the answer | `ICN=200`, `ICN=486` |
| Goes out, carrier answers 503 | on the 500 the trunk sends in its place | `ICN=503` |
| Goes out, carrier never answers | on the trunk's own 408 | `ICN=408` |

The value is a list: `carrier=code`, in the order tried. The last entry carried or ended the
call. Today the trunk offers a call to one carrier, so the list has one entry. When it learns to
try a second carrier, only the trunk changes: `ICN=503,MKEL=200`.

Two details that are easy to get wrong:

- **A carrier's 503.** A proxy never passes a 503 on (RFC 3261, 16.7): Kamailio writes its own 500
  and a header added to the carrier's answer is lost. The trunk therefore sends that 500 itself,
  with the route on it. The S-CSCF still sees `500 Service Unavailable`, as before, and the row
  now also has the carrier's real code.
- **A carrier that never answers.** The 408 is also Kamailio's own, so the trunk sends it itself.

The names come from `TRUNK_CARRIER_NAME_A` and `TRUNK_CARRIER_NAME_B` in the voice VM's `.env`
(letters and digits, up to 12). Unset, they are `A` and `B`: a missing label must never hold up
calls.

## What the S-CSCF does with it

- `route[RATEL_ROUTE_IN]`, on a new call: keeps the value unless the call is on the originating
  side, then removes the header. A phone cannot name a route.
- `route[RATEL_ROUTE_SEEN]`, on an answer: keeps the value only if this S-CSCF handed the call to
  the trunk gateway (`route[PSTN]` marks it), then removes the header. The called phone of an
  on-net call cannot name a route either. The last answer wins.
- `onreply_route[RATEL_GATEWAY_REPLY]`: the answer route of every call handed to the trunk
  gateway. `route[PSTN]` and its two failure routes arm it. Upstream arms no answer route on
  that path, and the voice prompts arm theirs (`ANN_GATEWAY_PROGRESS`) only for the calls they
  cover, so without this one most outgoing calls had no route in their row and the header went
  on to the phone. That was the state on production for a short time on 31 December 2026: the
  first test here armed an answer route of its own and did not see it.
- `acc` writes it: `route=$avp(ratel_route)` in `db_extra`.

The header never reaches a phone, and the trunk removes any header of that name that arrives
from a carrier or from the IMS.

## Deploying

Order matters. Each step is safe to stop after.

1. **Column first.** `docker exec -i mysql mysql -uroot scscf < ../scscf-acc/acc-route-column.sql`.
   The running S-CSCF names its columns and is not affected.
2. **Names.** Add `TRUNK_CARRIER_NAME_A` and `TRUNK_CARRIER_NAME_B` to `.env`.
3. **Trunk.** Copy `stack/trunk/kamailio_trunk.cfg` and `trunk_init.sh`, then recreate the trunk
   container so it reads the new names (`docker compose -f ratel-ims.yaml up -d --no-deps
   --force-recreate trunk`). A restart keeps the old environment and the names would be `A` and
   `B`. Compare `.env` with the running container's environment first: a recreate also picks up
   every other change made to `.env` since the container was created.
4. **S-CSCF.** Copy `stack/scscf/kamailio_scscf.cfg` and `announcements/announcements.cfg` (as
   `ratel-ann-routes.cfg`), then restart the `scscf` container. Registrations are kept in memory:
   a restart forgets every phone until it registers again.

Between steps 3 and 4 the old S-CSCF passes the header through unread. On an incoming call it
reaches the called phone as an unknown header, which phones ignore. Keep the gap short.

## Checks

- `python3 -I test_route_record.py`, by hand: the S-CSCF's routes from the real config in a small
  Kamailio, and what lands in the row. An off-net call runs through the real `route[PSTN]`.
- `python3 -I ../interconnect/test_trunk_route.py`, by hand: what the trunk writes in each case.
- `bash ../scscf-acc/check-acc.sh` on the voice VM: the column and the `db_extra` setting.
- `tests/tooling/test_call_route.py` runs in CI and guards the wiring.
- After a deploy, make one call out and take one call in: each row must have a route. Counts
  only:
  `docker exec mysql mysql -uroot scscf -e "SELECT route, COUNT(*) FROM (SELECT route FROM acc WHERE time > NOW() - INTERVAL 1 DAY UNION ALL SELECT route FROM missed_calls WHERE time > NOW() - INTERVAL 1 DAY) x GROUP BY route"`

## Limits

- Calls from before the change have no route. Outgoing calls since 5 December 2026 all went to
  the first carrier.
- The carrier of an incoming call is known by its source address. Two carriers behind one
  address would look like one.
- RatelMeter's call agent does not read the column yet. That, the business app and the Call
  records page in RatelDesk follow in their own changes.
