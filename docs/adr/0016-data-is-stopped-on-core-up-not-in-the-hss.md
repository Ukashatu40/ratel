# ADR 0016: data is stopped on core-up, not by removing the data APN

- **Status:** Accepted (project lead, 2026-12-01). Built in report mode first; see Rollout. Rollout steps 4 and 5
  built on 2026-12-11 (project lead), after SIM 455 showed "Emergency calls only" from a removed data APN.
- **Date:** 2026-12-01
- **Deciders:** the project lead (owner)
- **Related:** [PRODUCT_RULES.md](../PRODUCT_RULES.md) (line lifecycle, decided 2026-11-30 and 2026-12-01), [the RatelMeter agent](../../services/meter_agent/README.md), [ADR 0013](0013-prepaid-calls-and-sms-authorised-by-bss-app.md) (prepaid calls and texts), [deploy/core-up](../../deploy/core-up/README.md)

## Context

When a line's plan ends (`expired`) or its data runs out on a plan that stops data
(`out_of_data`), the customer must lose the internet and keep calls and texts (decided
2026-12-01). Today RatelLink does this with `/data off`, which removes the data session from the
subscriber document in the HSS and keeps `ims`. The data APN was `internet` when this was decided
and is `ratelplus.net` since 2026-12-04 ([ADR 0017](0017-the-data-apn-is-ratelplus-net.md)); nothing
here depends on its name.

Three problems with that:

1. **Attach can be refused.** Open5GS 2.8 (`src/mme/esm-handler.c`) rejects an attach with "missing
   or unknown APN" when the phone names an APN the subscriber does not have. Phones that send their
   configured APN (`ratelplus.net`, the BaiCore setting) at attach, which most Android phones do, would then get no network at
   all, the same "emergency only" seen on 2026-11-30. Not yet tested on our handsets.
2. **The change is late.** A subscriber change reaches the phone only at its next full attach
   (CHG-6). An expired phone that stays attached keeps browsing; a phone that tops up waits for a
   reattach to get data back.
3. **It is not how anyone else does it** (below).

### How others do it (researched 2026-12-01)

- **Large operators** keep the subscription as it is and stop data at the gateway, from the charging
  system (OCS over Gy): when the credit is used up, its Final-Unit-Indication tells the gateway to end
  the session, redirect web traffic to a top-up page, or restrict it to a few destinations. Calls use
  the `ims` APN and are never touched.
- **Open5GS with a charging system:** the Open5GS SMF has a Gy client, but a maintainer listed
  Final-Unit-Indication, Final-Unit-Action, Used-Service-Unit and rating groups as unsupported
  (discussion #1678), and in 2.8 the final unit only ends the session. A public attempt to use
  CGRateS as the OCS for Open5GS never reached a working setup. A charging function (CHF) for
  Open5GS is being written for 5G standalone only.
- **CoLTE** (University of Washington community LTE networks, on Open5GS) does what this ADR does:
  its billing part (Haulage) counts bytes per user on `ogstun` and, at zero balance, installs Linux
  netfilter rules so the core stops forwarding that user's traffic; the phone stays attached; a
  top-up re-enables access in about 10 seconds; a local top-up site identifies the customer by IP,
  since each SIM has a fixed address. CoLTE has no VoLTE, so it never had to keep calls working.
- **Magma** enforces at its own gateway and added a "restrict" action because ending the session was
  a poor experience.
- Nobody found removes the APN from the subscriber to stop data.

What is available here: each line has a fixed IPv4 address on the data APN (RatelLink allocates
it, the 10.45.0.0/16 pool) and the data APN is IPv4 only; core-up already counts traffic per
address in nftables (`deploy/core-up/ratel-meter.nft`); and the RatelMeter agent there already runs
`nft` with `CAP_NET_ADMIN`, maps addresses to IMSIs from RatelLink's `GET /v1/assignments`, and talks
to bss-app with its own key.

## Decision

**The data APN (`ratelplus.net`) stays in every live subscriber, always. Data is stopped by dropping the line's
internet traffic on core-up.** CoLTE's approach, with an nftables set instead of a rule per user, and
calls kept working because only `ogstun` is touched.

1. **bss-app decides.** A line's data is stopped when its state is `expired`, or `out_of_data` on a
   plan whose `on_exhaustion` is `stop` (`bss_lines/domain/data_gate.py`). `active`, and
   `out_of_data` on a plan that slows, are not stopped (slow speeds stay a RatelLink speed change).
   `GET /v1/data-blocks` (`meter_get_data_blocks`) returns the IMSIs, sorted, with a `version` that
   changes exactly when the list does. Same key as `/v1/usage`; nginx lets only core-up and the
   office reach it.
2. **core-up enforces.** The nftables table `inet ratel_gate` (`deploy/core-up/ratel-gate.nft`),
   separate from `ratel_meter` (which stays count-only), with a set `blocked` of IPv4 addresses, a
   set `allowed` (the RatelPay host), and one chain on the forward hook at priority -20, before the
   counters at -10, so dropped packets are never counted or rated. For an address in `blocked`: DNS
   (port 53) and HTTPS to `allowed` pass; everything else on `ogstun` is dropped, both directions.
   `ratel-gate-nft.service` loads it at boot with empty sets.
3. **The agent applies it.** `ratel-gate.service` runs the RatelMeter agent with `--mode gate`, as
   the same unprivileged user with `CAP_NET_ADMIN`, apart from the metering service so one cannot
   stop the other. Every 30 seconds it reads `/v1/data-blocks`, turns IMSIs into addresses with
   RatelLink's assignments, and replaces both sets in one `nft -f -` transaction (all or nothing),
   every pass, so a table reloaded or flushed by hand is put right within 30 seconds.
   Every name and address is checked before it reaches nft. It logs counts, never IMSIs or addresses.
4. **Modes** (`METER_AGENT_GATE_MODE`): `off` (the default: nobody blocked), `report` (nobody
   blocked; logs how many would be), `enforce`. Changing to `off` or `report` unblocks everyone on the
   next pass, even if bss-app cannot be read.
5. **Failure leaves things as they are.** bss-app or RatelLink unreachable, or an answer in doubt:
   the last set stays (nobody is blocked or unblocked by a failure). nft refusing: logged, tried again
   on the next pass. core-up reboot: the table loads empty and fills on the first successful pass
   (at most about a minute of free data, accepted).
6. **RatelLink stops removing the APN for these states** (rollout step 4, its own change): the state
   machine makes no RatelLink call for `expired` or `out_of_data` on a plan that stops. Renewing or
   buying a bundle unblocks with no reattach, once the rating job has moved the line back to `active`
   (its next run, every five minutes) and the gate has read the list (30 seconds).
7. **Lines whose data APN was already removed** (expired or out of data since #266 was deployed
   on 2026-11-30) get it back once, by a one-off job that calls RatelLink `/data full` with the plan's
   speeds (rollout step 5): `python -m app.bss_lines.data_repair_cli`, a dry run by default, `--apply`
   to send (deploy/bss-app/README.md). Lines deleted from the HSS by the old `/deactivate` rule (for
   example 019) come back when a plan is bought.

## Alternatives considered

| Option | Why not |
| ------ | ------- |
| Keep removing the data APN (#266) | Attach can be refused (above), and changes wait for a reattach. |
| Set the internet speed to almost nothing | RatelLink also writes the subscriber's UE-AMBR, which the eNB applies to all non-guaranteed traffic, including IMS signalling: VoLTE registration would break. |
| A charging server (OCS) over Gy | The standard design, but a large build, Open5GS 2.8 only ends the session on the final unit, and no public Open5GS plus OCS setup is known to work. Worth it later if data is ever charged per megabyte in real time. |
| Operator-Determined-Barring in the HSS | Bars packet services as a whole, which includes IMS (calls). |
| Policy from the PCRF (Gx) | The Open5GS PCRF has no quota or external policy input to drive it. |
| A rule per user (CoLTE's iptables) | Works, but one set replaced atomically scales better and cannot be left half written. |

## Consequences

- No subscriber change for data stops, so no attach risk and no wait for a reattach, in both
  directions.
- bss-app is the source of the list; core-up keeps working (with the last list) when bss-app is down.
- New parts: one route, one nftables table and its loader, one agent mode and its service, and (later)
  one repair job. Proven in throwaway namespaces with the real rules and agent code
  (`deploy/core-up/ratel-gate-lab.sh`, 2026-12-01): a blocked address could not reach the web on 80 or
  443, could reach DNS and the RatelPay host, an unblocked address was untouched, the meter's counter
  for the blocked address did not move while its packets were dropped, and report mode unblocked it.
- DNS to any server passes for a blocked address, so DNS tunnelling could leak a little data. Known
  and accepted for now; narrowing it to the SMF's DNS servers is a small follow-up.
- The block is by address. A line keeps its address, so the block follows the line; if an address
  ever changes, the next assignments read moves the block with it.
- Next, separate decisions: a warning SMS from 555 as a bundle nears its end (CoLTE warns before the
  cut); redirecting a blocked phone's web traffic to the RatelPay page, which could recognise the line
  by its address (its own security review); the Network page showing "data stopped: N lines"; and
  the HSS change stream (`use_mongodb_change_stream`, needs MongoDB as a replica set) so speed
  changes reach phones without a reattach.

## Rollout

1. Deploy the bss-app route and nginx rule, then the table, its loader and `ratel-gate.service` on
   core-up in `report` mode: nothing is dropped. Compare the logged `would_block` with RatelDesk for a
   day.
2. Lab test on site with one test line: put it in `enforce`, check browsing stops and calls, texts
   and 555 still work, buy a bundle and check browsing returns after the next rating run (up to five minutes)
   plus 30 seconds.
3. `enforce` for everyone.
4. Change the state machine (no `/data off` for expired and out of data on stop), deploy bss-app.
   Only after step 3: with the gate in `off` or `report`, expired lines would browse free.
5. Run the one-off repair job for lines without the data APN (`data_repair_cli`, dry run first).

## Sources

- [CoLTE paper](https://courses.cs.washington.edu/courses/cse550/20au/papers/CSE550.CoLTE.pdf), [CoLTE on GitHub](https://github.com/uw-ictd/colte)
- [Open5GS discussion #1678 (Gy support)](https://github.com/open5gs/open5gs/discussions/1678), [Open5GS PR #5074 (CHF)](https://github.com/open5gs/open5gs/pull/5074)
- [CGRateS as OCS for Open5GS](https://groups.google.com/g/cgrates/c/zRcUyFNy0Hw)
- [Magma: Final Unit Action, restrict](https://magma.github.io/magma/docs/proposals/p004_fua_restrict_feature)
- [Nokia: Gy Credit-Control-Answer](https://documentation.nokia.com/sr/23-7-1/books/gy-avps-reference/diameter-gy-cca-command.html)
