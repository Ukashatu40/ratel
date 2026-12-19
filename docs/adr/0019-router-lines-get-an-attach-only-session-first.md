# ADR 0019: router lines get an attach-only session first

- **Status:** Accepted (project lead, 2026-12-19)
- **Date:** 2026-12-19
- **Deciders:** the project lead
- **Related:** [ADR 0016](0016-data-is-stopped-on-core-up-not-in-the-hss.md) (data gate), [ADR 0017](0017-the-data-apn-is-ratelplus-net.md) (data APN), [deploy/core-up](../../deploy/core-up/README.md) (`ratel-attach.nft`), [runbook](../runbooks/ratel-link.md#router-lines-adr-0019)

## Context

A fixed wireless desk phone with WiFi (an unbranded TD-LTE unit, staff line 7) attached, made VoLTE
calls, but its WiFi never reached the internet. It had worked on the network's earlier core.

Found on 2026-12-15 and 2026-12-19 (MME and SMF logs, and an S1 capture on core-cp):

- At attach the phone names no APN, so the core opens the subscriber's first session, `ratelplus.net`.
- Its built-in router then sends a standalone PDN connectivity request for `ratelplus.net` again
  (initial request, IPv4, no ESM information transfer flag).
- Open5GS refuses a second session on one APN (`APN duplicated`, cause 55) and the router retries
  with back-off. No user traffic ever left the phone.
- The phone's menu has only the APN and "connection mode: auto". Better router firmware reuses the
  attach session when the APN matches; this one does not.

Giving the router a second APN would get it an address from the SMF's dynamic pool, which RatelLink
does not track: the meter could not attribute its bytes and the data gate could not stop it, and the
address could clash with a line's fixed address. A separate SMF pool would need SMF and UPF restarts,
which drop every data session on all sites.

Tested by hand on line 7 on 2026-12-19 with no restart: an `attach` session first, with a fixed
address outside RatelLink's line pool, and a core-up rule dropping that address. The phone attached
on `attach`, the router's request opened `ratelplus.net` on the line's own address, and the WiFi
browsed, metered and gated as before.

## Decision

1. A line can be a **router line** (`POST /v1/lines/{imsi}/router-mode`, or `admin_cli router-mode`).
   Its subscriber document is `attach`, then the data session, then `ims`. The data session is first
   on every other line, as before.
2. The `attach` session gets a fixed address from its own pool, `RATEL_LINK_ATTACH_POOL`
   (`10.45.127.0/24`), held in its own collection `attach_ip_allocation` with the same rules as line
   addresses. The pool must not overlap `RATEL_LINK_UE_POOL` and must be inside the SMF's data
   subnet, so the SMF and UPF accept it with no change. It has the smallest speed and no rules.
3. core-up drops everything to or from that pool (`deploy/core-up/ratel-attach.nft`), before the
   gate and the counters. The attach session carries nothing.
4. Attach addresses are never in `GET /v1/assignments`. The meter and the gate see only the line's
   data address, which the router uses.
5. RatelLink keeps the order everywhere it writes: activation (also when an expired or suspended line
   comes back), data back on, and switching the mode. Deactivation releases the attach address and
   keeps the setting, so the line is a router line again when it is activated.

## Consequences

- A router line's phone needs nothing configured beyond APN `ratelplus.net`.
- The first `attach` address handed out is `10.45.127.2`; the network address and `.1` are never used.
  254 router lines fit the pool.
- A phone on a router line that does not open a second session (an ordinary handset) has the attach
  session as its default and therefore no internet. Router mode is for router devices only.
- Without `ratel-attach.nft` loaded on core-up the attach session would reach the internet unmetered.
  Install it before setting `RATEL_LINK_ATTACH_POOL`.
- RatelBSS and RatelDesk do not set the mode yet: operations use the admin CLI.
