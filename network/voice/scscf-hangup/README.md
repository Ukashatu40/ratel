# A hang-up that fails is still a hang-up

Since 31 December 2026 the S-CSCF config writes every hang-up (BYE) that reaches it, whatever the other side
answers.

## Why

On 31 December 2026 the **Live calls** tab showed a call that had ended: no sound was passing, and it had no
hang-up in `acc`. In the seven days before, about 1 in 10 answered calls had none: calls to other networks and
calls between our own phones, all started by one of our phones.

Kamailio's `acc` writes a request that ended with an error only when `failed_transaction_flag` is set, and
`missed_calls` takes only an INVITE. So a hang-up answered `481`, or not answered at all, left no row in either
table. The call agent then waited six hours and dropped the call: it never became a call record, and its
carrier cost was not counted.

**Not proven yet:** that this is what happened to those calls. A phone that loses coverage or power never sends a
hang-up, and this change cannot record one that never arrives. The new rows show which it is (see After a deploy).

## What changed

- `FLT_ACCFAILED` in `stack/scscf/kamailio_scscf.cfg`, set for a BYE only. On an INVITE it would write a failed call to
  `acc` as well as to `missed_calls`. No new column.
- The call agent already ends a call at its first BYE row, whatever its code. It now takes the time a failed hang-up
  **arrived** (`start_ts`), because an unanswered one is written only when the S-CSCF stops waiting, up to 10 seconds
  later. Without that the call would look, and one day be charged, a little too long.

## Checks

- `python3 -I test_failed_hangup.py`, by hand, on a machine with `kamailio`: the flags from the real config in a small
  Kamailio, with a hang-up that is accepted, refused and never answered, before and after the change. Without
  `kamailio` it says so and exits 0. Passed on 2026-12-31 with Kamailio 5.7.4; the voice VM runs 6.2.
- `tests/tooling/test_network_voice.py` runs in CI and guards the flag in the deployed config and in the snippets.
- `bash ../scscf-acc/check-acc.sh` on the voice VM names the flag.

## Deploying

1. **The call agent first** (`calls`), so the first failed hang-ups already get the right end time. In the other order
   nothing is lost, but a call may be recorded up to 10 seconds too long.
2. **The S-CSCF**, after 22:00 WAT and with no call up. A restart forgets every phone until it registers again.

   ```bash
   cd ~/docker_open5gs/scscf
   cp kamailio_scscf.cfg kamailio_scscf.cfg.before-hangup
   # put the new kamailio_scscf.cfg from network/voice/stack/scscf/ here, then:
   docker restart scscf
   ```

   Compare the two files before the restart: only the lines with `FLT_ACCFAILED` and their comment should differ. Then
   run `check-acc.sh` and watch "VoLTE registered" on RatelDesk's Network page climb back.
3. **Lab calls** (unit tests are not enough): one call between two of our phones and one to another network, each ended
   once by the caller and once by the other side. Then one where the called phone's battery is pulled, or it is put in
   airplane mode, during the call, and the caller hangs up. Each must leave Live calls within about two minutes and
   show the right talk time in the Calls tab.

Rollback: `cp kamailio_scscf.cfg.before-hangup kamailio_scscf.cfg && docker restart scscf`.

## After a deploy

After a day or two, on the voice VM. Counts only:

```bash
docker exec mysql mysql -uroot scscf -e "SELECT sip_code, COUNT(*) AS n FROM acc WHERE method = 'BYE' AND time > NOW() - INTERVAL 2 DAY GROUP BY sip_code;
SELECT COUNT(*) AS answered, SUM(has_bye = 0) AS no_hangup FROM (SELECT MAX(method = 'INVITE' AND sip_code = 200) AS answered, MAX(method = 'BYE') AS has_bye FROM acc WHERE time > NOW() - INTERVAL 2 DAY GROUP BY callid) c WHERE answered = 1;"
```

- **Codes other than 200, and no calls without a hang-up:** this was the fault, and it is fixed. A call still going on
  also counts as one without a hang-up.
- **Still calls without a hang-up:** it never reached the S-CSCF. TODO(network lead): decide how the network ends a
  call whose phone is gone, for example when the sound stops. Settle it before call charging starts.
