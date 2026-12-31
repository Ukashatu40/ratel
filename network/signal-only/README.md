# Shared APN for pending stock, single-line pilot

The phone requests `ratelplus.net` before and after registration. The distinction comes from the network session. Do not copy synthetic subscriber records to any operational core. The source alone does not switch on any SIM or change a running service. There is no automatic stock import.

## Components

- `services/ratel_link/domain/signal_only.py` generates one packet-only IPv4 session and no phone number or IMS entitlement. All fields are creation-only. RatelLink's normal registration replaces the session with the customer's ordinary address and approved services. Replaying the pending profile changes no fields on an existing record. The simulator requires a unique subscriber identity index.
- `signal-only-upf.patch` applies to the Open5GS 2.8.0 source tree. It checks the address bound to the network session. It drops pending traffic on uplink and downlink, including direct device-to-device forwarding inside the UPF and the multicast path. This decision precedes ordinary forwarding. The optional `RATEL_LAB_COUNTERS` diagnostic build logs each drop direction without identifiers. Keep this per-packet logging confined to the simulator.
- `gate.nft` is an independent host block covering host input, output and both transit directions. `check-gate.sh` verifies kernel rules in the private network. The lab refuses to admit stock without both the expected test build and complete rules. The firewall-loss case deliberately removes only the lab table and checks that the UPF still enforces isolation.
- The pending pools are `10.45.64.0/19` and `10.45.96.0/20`. No registered, router, static, dynamic or IMS address may be assigned in these blocks. The lab SMF and UPF limit the ordinary dynamic range to `10.45.0.2-10.45.63.254`. The common data subnet is still `10.45.0.0/16`. The two registered controls have ordinary static addresses in the upper half. Do not infer any production reservation from the lab allocation.

## Reproducing the check

The companion lab archive contains the reviewed source, synthetic test fixtures, verified development headers, Open5GS test harness and local-only configuration. Use a fresh, private temporary directory on the designated disposable QA host. The harness requires the installed Open5GS 2.8.0 libraries, Osmocom services, a test Python environment and user network namespaces. Its entry point is `bash rehearse.sh`. It builds a separate executable, starts an isolated core using only synthetic subscribers and never installs a service. Do not run the component scripts directly against the operating system's network.

The acceptance sequence tests the stored APN, no explicit APN, IPv4v6 request with IPv4-only allocation, loss of the lab host filter, two pending phones together, a mixed pair, normal registration with a reconnect, and two registered phones together. It also exercises the lab MSC and HLR, subscriber replay and retention of HSS sequence state. The inventory count is a database simulation. The simultaneous device count is two.

## Release requirements

The release uses the tested UPF patch built without RATEL_LAB_COUNTERS. The reference YAML demonstrates the address limits only. Retain the existing IMS-first and default data session ordering where present. In the pilot, limit only ordinary dynamic leases to 10.45.0.2 through 10.45.63.254. Verify fixed assignments separately. Do not change IMS routing, service credentials, other DNNs or the voice listener.

The root-owned version directory is /opt/ratel-signal/v1 on core-up. Verify a release manifest over the patched executable, guard and rules before staging the systemd drop-in. The installed guard restores a missing dedicated table, verifies all four drop rules and refuses a partial table. The existing unit still controls the user, limits and service lifecycle. Do not use the lab build in production.

Make verified backups before replacing any configuration. Stop for nonzero or unknown call or SMS activity. Confirm both packet forwarding peers, IMS connectivity, existing registrations and message handling following the switch. Do not insert any subscriber if readiness fails. If rollback is required, first isolate any admitted pilot while preserving its authentication sequence and any intervening customer registration. Never run the original UPF with a pending subscriber enabled. When no pending subscription remains, restore the original configuration and unit, start the original service, recheck health, then retire only the pilot firewall table.

## Admission checks

1. Confirm operator approval, current SIM and number ownership, absence of any hold or existing subscriber, including legacy HLR/VLR and queued messages. The MSC rejected the lab sender as unknown. An existing legacy entry requires a separate block. No voice or SMS entitlement should be inferred from charging settings.
2. Reserve addresses across every allocator and reconcile current static and dynamic usage. Ensure the mapping is stable across inventory revisions. Exclude existing assignments, pending customer registrations and withdrawals. Keep an audit of profile ownership. The generator does not determine eligibility.
3. Package and review the UPF change with a startup interlock, health checks, release and rollback plan. Protect the pools if any instance is restarted or replaced by a stock binary. Account for existing sessions during both upgrade and rollback. No automated production change is included.
4. Verify ordinary call, text, 555 and USSD restrictions on actual devices. Test emergency handling through an authorized facility. Confirm Android and iPhone stay registered in packet-only mode. The existing RatelLink subscriber implementation records a past Android issue with this mode. Retest after idle and restart.
5. Confirm the welcome benefit starts on a fresh eligible connection after verified registration. The old bearer should remain restricted until replacement. The simulator explicitly reconnected. It did not test seamless migration of a running bearer.
