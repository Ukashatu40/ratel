# A call to one of our numbers whose phone is not registered

Since 31 December 2026 the S-CSCF answers such a call with
`480 Temporarily Unavailable` and `Reason: Q.850;cause=20;text="Subscriber absent"`.

## Why

Before, the caller got `500 I'm terribly sorry, server error occurred (1/TM)` in the first few
milliseconds. A caller on another network heard nothing and the call dropped, because a general
server error tells their network nothing it can announce. Our own callers got the general
"call cannot be completed" prompt at best.

What happened inside, seen on live calls on 31 December 2026:

1. The I-CSCF asks the HSS where the number lives (LIR). The HSS knows the number and names our
   S-CSCF, so the call is passed on.
2. The S-CSCF finds no registered phone and asks the HSS to assign it as the server for an
   unregistered user (SAR, type UNREGISTERED_USER).
3. The HSS answers success, without user data. The Kamailio module reports that as a failure and
   sends no response, although the stock config's log line says it does.
4. The call was parked while the HSS was asked. The route that continues it ended without an
   answer, so Kamailio closed the call with its general 500.

## What changed

`route[CALLEE_ABSENT]` in `stack/scscf/kamailio_scscf.cfg` sends the 480 with the cause. It is
called from:

- every outcome of `route[UNREG_SAR_REPLY]` that is not success. This is the path live calls take.
- `route[FINAL_TERM]`, for a call (INVITE) when the lookup finds no phone. This is the path a call
  would take if the HSS ever answers the SAR with user data. Texts and other requests keep the
  upstream 404 there.

Cause 20 is the code other networks map to their "switched off" announcement. It is also the
evidence the English announcements need for the "number unreachable" prompt
(`announcements/announcements.cfg`), so our own callers hear that prompt for such calls.

## Limits

- It covers a phone that is not registered. A phone that is registered and then loses coverage
  or power still looks reachable until its registration runs out; that call ends after the
  P-CSCF's timer.
- A real HSS failure on the SAR gets the same answer. For the caller the result is the same:
  the number cannot be reached now.

## Checks

- `python3 -I test_absent_callee.py`, by hand, on a machine with `kamailio`: it runs the route
  from the real config in a small Kamailio, on a call parked the way the S-CSCF parks one, and
  shows the old behaviour beside it. Without `kamailio` it says so and exits 0.
- `tests/tooling/test_absent_callee.py` runs in CI: the route is wired at both places, and the
  Reason it sends is one the announcements accept as "unreachable".
- After a deploy, on the voice VM: call one of our numbers whose phone is off from another
  network and `docker logs trunk 2>&1 | grep "trunk: ended" | tail -1` must say
  `far side answered 480 Temporarily Unavailable (Q.850;cause=20;text="Subscriber absent")`.

## Deploying

The S-CSCF reads its routes at start, so this needs a restart of the `scscf` container.
Registrations are kept in memory: a restart forgets every phone until it registers again. Do it
when no call is up and few phones are in use, and watch the registered count come back.
