# ADR 0017: the data APN is `ratelplus.net`, not `internet`

- **Status:** Accepted (project lead, 2026-12-04)
- **Date:** 2026-12-04
- **Deciders:** the project lead
- **Related:** [RATELCORE_INTEGRATION_FACTS.md](../RATELCORE_INTEGRATION_FACTS.md) (sessions), [runbooks/ratel-link.md](../runbooks/ratel-link.md) (renaming the data APN)

## Context

RatelCore's data APN was `internet`. The network's earlier core used `ratelplus.net`, and that is
what customers' phones already carry. Open5GS 2.8 refuses an attach when the phone names an APN
the subscriber does not have, so a phone set to `ratelplus.net` got no service at all.

Tested on 2026-12-04 at the datacenter core with a test SIM set to `ratelplus.net`:

- before: every attach refused, MME log `Invalid APN[ratelplus.net]`;
- after a `ratelplus.net` session was added to that subscriber by hand: attach accepted, data
  session on `ratelplus.net` from the `10.45.0.0/16` pool, the `ims` session up beside it.

The SMF and UPF need no change: the `10.45.0.0/16` subnet in `smf.yaml` has no `dnn`, so it serves
any APN except `ims`.

## Decision

- **`ratelplus.net` is the one data APN** (`DATA_APN` in `ratel_link/domain/subscriber.py`). Every
  activation and every data change writes it. Nothing else about the session changes: first in the
  list, IPv4 only, QCI 9, the plan speeds, the line's fixed address.
- **No second APN.** Keeping both `internet` and `ratelplus.net` on every subscriber was considered
  and rejected: two sessions to keep in step, and a phone that opens both would clash on the one
  fixed address. Fewer than five phones were set to `internet` when this was decided, all staff or
  test phones; they change to `ratelplus.net` when the rename runs.
- **The rename.** `python -m ratel_link.admin_cli rename-data-apn` (a dry run, counts only), then
  `--apply`. Each subscriber's `internet` session is renamed where it stands, one atomic update per
  document, and RatelLink's line records are renamed the same way. A hand-added `ratelplus.net`
  copy (the test SIM) is removed first so the session at position 0 is kept. Safe to run again.
- **While old documents remain**, every RatelLink data operation treats a session named `internet`
  as the data session: a speed change renames it, `data off` removes it. bss-app's network check
  accepts either name. This tolerance (`OLD_DATA_APN`) is removed once no document carries
  `internet`.

## Consequences

- Phones set to `ratelplus.net` attach with no change on the phone; new customers need no APN setup
  if their phone already offers it.
- A phone still set to `internet` is refused at its next attach once its subscriber is renamed.
  Phones attached at the time keep their session until they attach again.
- Rolling RatelLink back to a release from before this change, after `--apply`, is not safe on its
  own: the old code does not know `ratelplus.net`, so `data off` would leave it in place. Rename
  back first (the same update with the names swapped).
- The data gate (ADR 0016) and the meter work by address, so the name of the APN does not affect
  them.
- Not changed by this ADR: SIMs whose data session has no fixed address (lab SIMs added in the HSS
  by hand) still take addresses from the same pool as RatelLink's fixed addresses, so one can be
  given an address a line already holds (N2 in the integration facts). Separate decision.
