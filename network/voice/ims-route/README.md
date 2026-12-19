# network/voice/ims-route

Keeps the voice VM's route back to the phones in place, and puts it back if it disappears.

## Why

The phones reach the voice containers from their IMS addresses (10.46.0.0/16), which core-up hands out.
The voice VM must send its answers back through core-up. Its default gateway does not know those
addresses, so an answer sent there is lost.

Until 19 Dec 2026 a boot-only unit (`ratel-ims-net.service`, installed by hand, never in this repository)
set that route once and stayed "active (exited)". That evening the route was gone. Registration requests
still arrived and were answered, but every answer went to the gateway: no phone could call or text, the
internet kept working, and nothing showed it. What removed the route is not known.

## What it does

`ratel-ims-net.service` runs `/usr/local/sbin/ratel-ims-net` at boot and every 30 seconds
(`ratel-ims-net.timer`). Each run:

1. checks that `IMS_POOL` is routed through `CORE_UP`, and sets it if it is missing or goes elsewhere;
2. when `IMS_BRIDGE_NET` and `WAN_IF` are set, checks the NAT rule that hides the voice containers'
   addresses toward everything except the phones (the old unit added it at boot), and adds it if missing.

A run that finds both in place prints nothing. A repair is logged as a warning, so the journal shows
when something removed them:

```
sudo journalctl -u ratel-ims-net.service -p warning --since today
```

It does not touch Docker's own rules, the trunk firewall or the route inside the P-CSCF container
(`pcscf_init.sh` sets that one).

## Install (voice VM)

1. Copy the three files from your machine:
   ```
   scp network/voice/ims-route/ratel-ims-net.sh network/voice/ims-route/ratel-ims-net.service network/voice/ims-route/ratel-ims-net.timer <voice-vm>:/tmp/
   ```
2. Write the settings (real addresses, typed on the host; names in `ratel-ims-net.env.example`):
   ```
   sudoedit /etc/ratel-ims-net.env
   ```
3. Install and start. The old unit file is kept as a backup:
   ```
   sudo cp -n /etc/systemd/system/ratel-ims-net.service /root/ratel-ims-net.service.boot-only
   sudo install -m 0755 /tmp/ratel-ims-net.sh /usr/local/sbin/ratel-ims-net
   sudo install -m 0644 /tmp/ratel-ims-net.service /tmp/ratel-ims-net.timer /etc/systemd/system/
   sudo systemctl daemon-reload
   sudo systemctl enable ratel-ims-net.service
   sudo systemctl enable --now ratel-ims-net.timer
   ```
4. Check it: the route, the timer, and no error in the journal.
   ```
   ip -4 route show exact 10.46.0.0/16
   systemctl list-timers ratel-ims-net.timer
   sudo journalctl -u ratel-ims-net.service -n 5 --no-pager
   ```
5. Prove it: remove the route and watch it come back within 30 seconds, with one warning in the journal.
   Phones lose nothing in that time: a registration already made stays, and a request in flight is retried.
   ```
   sudo ip route del 10.46.0.0/16; sleep 35; ip -4 route show exact 10.46.0.0/16
   ```
6. Show it on RatelDesk's Network page: add the route to the collector's settings on the voice VM
   (`/etc/ratel-netwatch.env`, see `deploy/netwatch/`), with the real address of core-up:
   ```
   NETWATCH_ROUTES=ims-pool=10.46.0.0/16,<address-of-core-up>
   ```

## Undo

```
sudo systemctl disable --now ratel-ims-net.timer
sudo install -m 0644 /root/ratel-ims-net.service.boot-only /etc/systemd/system/ratel-ims-net.service
sudo systemctl daemon-reload
```

The route stays as it is. The old unit sets it again at the next boot only.

## Still open

- Finding what removed the route on 19 Dec. The warning in the journal will give the time if it happens again.
- An alert to a person. Today a repair shows only in the journal, and a route that cannot be repaired shows
  as `route:ims-pool inactive` on the Network page.
- core-cp and core-up each need a route to the voice containers through the voice VM. Check how each is
  set, and watch them with `NETWATCH_ROUTES` too.
