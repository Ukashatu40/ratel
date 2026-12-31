# Off-net calls: the trunk gateway to the interconnect carrier (ADR 0018)

Calls between our lines and other Nigerian networks, through the carrier SIP trunk that already
trusts the voice VM's public address. Owned by the project lead. The decision and its reasons are in
[ADR 0018](../../../docs/adr/0018-off-net-calls-through-a-trunk-gateway-on-the-voice-vm.md).

## How a call goes

Out (one of our lines calls an MTN number, say):

1. phone, P-CSCF (prepaid check, ADR 0013), S-CSCF;
2. the S-CSCF sees a Nigerian number outside our IMS block and sends the call to its dispatcher
   set 1, the trunk gateway's IMS side (`172.22.0.1:5070`);
3. the trunk gateway (`trunk` container) checks the caller is one of our numbers and is allowed
   off-net (the RatelDesk per-line setting), turns both numbers into `+234...` with `user=phone`, puts the
   caller in `P-Asserted-Identity`, removes the IMS-only headers, and asks the trunk rtpengine to
   offer the carrier G.711 A-law only;
4. the call leaves the voice VM's public address for the carrier.

In (an MTN number calls one of ours):

1. the carrier sends the call to the voice VM's public address, port 5060; only its signalling
   addresses get through the firewall and the trunk gateway. ICN sends inbound calls from a
   different address than the one we send to (2026-12-11), so `TRUNK_CARRIER_SIP_B` is that
   inbound address; a call from an address not listed is dropped and the caller hears silence;
2. the trunk gateway accepts only numbers in our IMS block (`+234206473...`, `0206473...`,
   `206473...`, and ICN's own `+0206473...`), sends the call to the I-CSCF as
   `tel:<msisdn>` (the identity the HSS knows), with the caller as `+234...` (ICN sends a
   Nigerian caller as ten digits), and asks the trunk
   rtpengine to offer the phone AMR-WB and AMR only;
3. I-CSCF, S-CSCF, P-CSCF, phone, as for any call to one of our lines. The S-CSCF had refused
   every `tel:` request for a registered user with `403 Forbidden - Domain not served` (its `else`
   sat on the wrong `if`); fixed 2026-12-11. First inbound call through: 2026-12-11, MTN to 455.

The trunk rtpengine (`rtpengine_trunk`) converts between the phones' AMR-WB or AMR and the
carrier's G.711 A-law. It is the stack's rtpengine image plus Debian's `libavcodec-extra59` (the
AMR encoders). The phones' own rtpengine is not touched, so calls between our lines do not change.

## What the carrier expects

Found by sending SIP from the voice VM on 2026-12-05, before anything here was built:

| Tried | Answer |
| ----- | ------ |
| called number without `+` (`234...`, national) | `403`, Q.850 cause 127, at once |
| `+234...`, caller only in `From` | `480`, Q.850 cause 31 |
| `+234...`, caller in `From` and `P-Asserted-Identity` | `183` with G.711 A-law SDP, the phone rang |

The second carrier answered `503 No Treatment Reached` to every format: it has nothing set up for
our address. Only the first carrier is configured here.

## Files

| File | What |
| ---- | ---- |
| `../stack/trunk/kamailio_trunk.cfg` | the trunk gateway, installed as `~/docker_open5gs/trunk/` |
| `../stack/trunk/trunk_init.sh` | fills the placeholders from `.env`, checks the config with `kamailio -c`, starts it |
| `../stack/rtpengine-trunk/Dockerfile` | the trunk rtpengine image (`ratel_rtpengine_trunk`) |
| `../stack/ratel-ims.yaml` | the two services, both on the host's network |
| `../stack/env.example` | `TRUNK_IMS_IP`, `TRUNK_CARRIER_SIP_A` and `_B`, `TRUNK_CARRIER_NAME_A` and `_B`, `TRUNK_POLICY_URL`, the audio port range |
| `../stack/scscf/dispatcher.list` | dispatcher set 1: the trunk gateway |
| `apply-scscf-offnet.py` | puts the S-CSCF rule (phase B) into `~/docker_open5gs/scscf/kamailio_scscf.cfg`; safe to run again |
| `trunk-firewall.sh` | the firewall table `inet ratel_trunk`, loaded at boot by `ratel-trunk-nft.service` |
| `test_trunk_route.py` | runs the trunk gateway in a real Kamailio with a real rtpengine and plays the S-CSCF (with a real IMS header history), the I-CSCF and the carrier (41 checks) |

No public address is in any of these files. They come from the voice VM's `.env`.

## Install on the voice VM

Every step says what it touches. Phase A starts nothing that the phones use and restarts nothing.
Phase B restarts the S-CSCF, which ends every phone's IMS registration for a few seconds, so it is
done off-peak.

### Phase A: the trunk gateway, and off-net calls dialled as `+234...`

1. Get the files (`~/ratel-ussd` is the repository on the voice VM):
   `cd ~/ratel-ussd && git pull && cd ~/docker_open5gs && cp -r ~/ratel-ussd/network/voice/stack/trunk ~/ratel-ussd/network/voice/stack/rtpengine-trunk . && cp ratel-ims.yaml ratel-ims.yaml.bak-trunk-$(date +%Y%m%d)`
2. Compare the compose file on the VM with the repository's copy from before this change, then put
   the new one in place only if they were the same:
   `git -C ~/ratel-ussd show HEAD~1:network/voice/stack/ratel-ims.yaml | diff - ratel-ims.yaml && cp ~/ratel-ussd/network/voice/stack/ratel-ims.yaml ratel-ims.yaml`
   If `diff` prints anything, stop: the VM has a change the repository does not, and the two
   services must be added by hand.
3. Add to `~/docker_open5gs/.env` (real values; `.env` never leaves the VM): `TRUNK_IMS_IP=172.22.0.1`,
   `TRUNK_CARRIER_SIP_A=` (where calls out go) and `TRUNK_CARRIER_SIP_B=` (where the carrier's
   calls in come from; for ICN not the same address),
   `TRUNK_CARRIER_NAME_A=` and `TRUNK_CARRIER_NAME_B=` (what each is called on call records, see
   [`../call-route/`](../call-route/)),
   `TRUNK_POLICY_URL=https://<desk-host>/v1/pay/calls/interconnect`,
   `TRUNK_RTP_PORT_MIN=40000`, `TRUNK_RTP_PORT_MAX=40999`.
4. Firewall: `sudo sh ~/ratel-ussd/network/voice/interconnect/trunk-firewall.sh` (shows the rules and
   checks them), then the same with `--apply`. Before anything listens on port 5060.
5. Build the trunk rtpengine: `docker compose -f ratel-ims.yaml build rtpengine_trunk`, then
   `docker run --rm ratel_rtpengine_trunk --codecs | grep AMR`: both must say "fully supported".
6. Start the two, and only those: `docker compose -f ratel-ims.yaml up -d --no-deps rtpengine_trunk trunk`,
   then `docker logs trunk 2>&1 | tail -20` (the config check must say it is valid, and no error
   after it) and `sudo ss -ulnp | grep -E ':5060|:5070|:2224'` (the trunk on the public address port
   5060 and on `172.22.0.1:5070`, the rtpengine control on `127.0.0.1:2224`).
7. Tell the S-CSCF where the trunk is, without restarting it:
   `echo "1 sip:172.22.0.1:5070 0 0" >> scscf/dispatcher.list && docker exec scscf sh -c 'echo "1 sip:172.22.0.1:5070 0 0" >> /etc/kamailio_scscf/dispatcher.list' && docker exec scscf kamcmd dispatcher.reload && sleep 20 && docker exec scscf kamcmd dispatcher.list`
   The destination must show flags `AP` (active, probed): the S-CSCF pings it every 15 seconds.
8. Phase A alone does not route any call to the trunk: the S-CSCF's stock PSTN route only takes a
   `+` number whose ENUM lookup fails, and the IMS DNS answers every number (see Lessons). Go on
   to phase B.

### Phase B: the S-CSCF rule that sends off-net calls to the trunk

1. `cd ~/docker_open5gs && cp scscf/kamailio_scscf.cfg scscf/kamailio_scscf.cfg.bak-offnet-$(date +%Y%m%d) && python3 -I ~/ratel-ussd/network/voice/interconnect/apply-scscf-offnet.py scscf/kamailio_scscf.cfg`
   (prints inserted, replaced or unchanged).
2. Check the result with the container's own Kamailio, next to its filled-in `scscf.cfg`, before
   any restart:
   `docker cp scscf/kamailio_scscf.cfg scscf:/etc/kamailio_scscf/check.cfg && docker exec scscf kamailio -c -f /etc/kamailio_scscf/check.cfg 2>&1 | grep -iE "config file ok|error"; docker exec scscf rm -f /etc/kamailio_scscf/check.cfg`
   It must say `config file ok`. If not: restore the backup and stop.
3. Off-peak: `docker restart scscf`. **Every phone's IMS registration is lost.** Phones that were
   registered keep a stale entry in the P-CSCF (state `unknown`) and may not register again until
   their timer runs out (up to an hour); an airplane-mode toggle or a restart registers a phone at
   once. Check with `docker exec scscf kamcmd ulscscf.showimpu tel:<msisdn>`.
4. Test from an allowed test phone: dial a mobile number as `0803...` and as `+234803...`.

### Managing outgoing access

An admin opens **Lines → line → Overview → Outgoing interconnect** and confirms On or Off.
New lines start off. The next outgoing off-net call uses the recorded setting. Existing calls,
incoming calls, on-net service and SMS do not consult this setting. Changes are audited.
An expired data bundle is fine. A suspended line cannot use a grant. A new assignment of a
number requires a new grant. While voice charging is off, the operator still bears carrier costs.

Install the database migration, billing API and exact voice-only nginx location first. Import
the previous finite caller list once over a private pipe into `interconnect_access`, binding
each number to its existing line. Reserve a null line ID only for verified network-only SIMs.
Check the exact set and a negative case from the voice host before switching the gateway at idle.
Keep the old config privately for rollback and reconcile any later Desk changes before reuse.
The old `OFFNET_ALLOWED_CALLERS` option in ADR 0018 is superseded. No wildcard is supported.
A failed policy check returns 503 for new outbound off-net calls. Monitor the voice-to-Desk
HTTPS path. The separate prepaid check and `CALL_CHARGING_FROM` remain independent.

## Rollback

- Phase B: `cp scscf/kamailio_scscf.cfg.bak-offnet-* scscf/kamailio_scscf.cfg && docker restart scscf`.
- The gateway entry: remove the `1 sip:172.22.0.1:5070` line from `scscf/dispatcher.list` and from
  `/etc/kamailio_scscf/dispatcher.list` in the container, then `docker exec scscf kamcmd dispatcher.reload`.
  Off-net calls then get 503 again, as before.
- The two containers: `docker compose -f ratel-ims.yaml stop trunk rtpengine_trunk && docker compose -f ratel-ims.yaml rm -f trunk rtpengine_trunk`,
  and `cp ratel-ims.yaml.bak-trunk-* ratel-ims.yaml`.
- The firewall: `sudo sh ~/ratel-ussd/network/voice/interconnect/trunk-firewall.sh --remove`.

None of these touches the phones' calls between our lines.

## Checks after a change

- `docker exec scscf kamcmd dispatcher.list`: the trunk is `AP`.
- `sudo nft list table inet ratel_trunk`: the drop counters grow when strangers knock on 5060.
- `docker logs trunk 2>&1 | grep -E "trunk: (off-net|call from|refused)"`: one line per call, with
  the last four digits of our number only.
- `docker logs trunk 2>&1 | grep "trunk: ended"`: one line per call that failed, saying how it
  ended. "far side answered 503 Service Unavailable (...)" is a refusal, with the carrier's own
  Reason when it sent one. "no reply at all from the far side" is silence: the carrier never
  answered and the 10 second timer ran out. "no final answer in time after a provisional reply" is
  a call that started and then hung. A cancelled call logs nothing. A carrier's 503 reaches the
  S-CSCF as "500 Service Unavailable", because a proxy never passes a 503 on, so that is what the
  call records and the NOC's Calls tab show for it.
- The audio: on the first real call, note the carrier's media address (the `c=` line in its SDP,
  `docker logs rtpengine_trunk`) and narrow the firewall's audio ports to it.

## Lessons from the first calls (2026-12-05)

- **ENUM:** the IMS DNS (docker_open5gs) has a catch-all ENUM record (`*` NAPTR rewriting every
  number to `sip:<number>@<our IMS domain>`). The stock `route[PSTN_handling]` only sends a `+`
  number to the gateway when ENUM fails, so every `+234...` call went to the I-CSCF as an unknown
  subscriber of ours. The rule runs before it.
- **tel: URIs:** phones send `tel:0806...;phone-context=...`. A `tel:` URI has no host for the
  dispatcher to set, so the S-CSCF answered `478 Unresolvable destination`. The rule rewrites it to
  `sip:<number>@<domain>;user=phone` first (checked for the four forms a phone can send).
- **Size:** a real INVITE from the IMS carried four Vias, five Record-Routes and the phone's long
  Contact: about 2000 bytes, sent in IP fragments, and the carrier never answered (it also does not
  take SIP over TCP). The trunk now uses `topos` toward the carrier only: one Via, one
  Record-Route, its own Contact, no internal address; the IMS headers are kept in `db_text` tables
  inside the container and put back on what comes back. The test reproduces the 1975-byte INVITE
  and checks the carrier now gets less than 1300 bytes.
- The repository's copy of `kamailio_scscf.cfg` had drifted from the VM (the USSD block was missing
  from `route[FINAL_ORIG]`), which is why a patch did not apply. It is in line again.

## Known limits

- Phones that require SDP preconditions (`Require: precondition`) on outgoing calls would need them
  handled toward the carrier, which does not support them. Not seen on our test phones; watch the
  first calls for a `420` or `580`.
- Calls to the 0206470 and 0209701 to 0209710 numbers (Ratel Phone, on VOS3000) go to the carrier
  like any other network. Whether the carrier routes them back to VOS3000 is to be tested.
- The second carrier is not configured (see above).
- Off-net calls are interconnect traffic for the NCC CDR REC directive (Schedule A still missing).
