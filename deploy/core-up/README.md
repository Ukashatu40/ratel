# deploy/core-up

RatelCore user plane host. Runs the **meter_agent** in data mode, and the small nftables table
that counts bytes per phone address for it.

**Status (2026-10-23).** The counting table was loaded on core-up and rolled back by hand on 2026-10-22.
The kernel accepted it, `ratel-meter-nft.service` started and stopped it cleanly, and the real
`nft -j list table` output (empty sets, and one element) is the fixture the tests parse. On 2026-10-23
the agent was installed from a release with `install-release.sh`, the table was loaded by its unit, and
one run of the agent as `ratelmeter` (step 7) read the table and exited 0. That run logged
`meter.assignments.error` because nothing on core-up can reach RatelLink yet. **Not done:** the
service is neither started nor enabled; the path from core-up to RatelLink on core-cp does not exist;
the RatelMeter API is not deployed; and no real phone traffic has been counted on `ogstun` (needs a
phone, lab session #52). The counting rules were also proven exactly in a throwaway
namespace test on 2026-10-20 (100 packets of 1028 bytes counted as 102800 bytes each way). The first
full install is the first real test of the rest: write down any difference from these steps.

**IPv6 is not counted.** The table matches IPv4 addresses only, so the internet session must stay IPv4
only. The core was changed to IPv4 only on 2026-10-22 (SMF, UPF, `ogstun`, both lab subscribers) and RatelLink
writes session type 1. Kernel IPv6 forwarding is off too. If IPv6 is ever turned back on, its traffic would pass
unmetered until it is counted. A check on a real phone is still pending.

## What is here

| File | Purpose |
| ---- | ------- |
| `install-release.sh` | Installs a release into its own folder with its own virtualenv and points `current` at it. Never restarts anything |
| `ratel-meter.nft` | The counting table: one set per direction, an element counter per address. Counts only, never drops or changes a packet |
| `ratel-meter-nft.service` | Loads that table at boot and removes it on stop (runs as root, does only that) |
| `ratel-meter.service` | The agent. Runs as the unprivileged user `ratelmeter` with one capability, `CAP_NET_ADMIN`, so it can read the table |
| `ratel-interface-totals.sh` | Read-only: the kernel's own byte counters on `ogstun` (a snapshot, and the bytes between two). No privilege needed. For checking the agent's totals against something it does not count |
| `ratel-window.sh` | Read-only, run with `sudo` access: the interface, the counting table and the agent's unmapped bytes for one window, taken together, with the commands to paste on bss-app. See `docs/runbooks/demo-act-6.md` |
| `ratel-meter.env.example` | The agent's settings, with placeholders |
| `ratel-gate.nft` | The data gate (ADR 0016): drops the internet traffic of the addresses in its `blocked` set, except DNS and HTTPS to the RatelPay host. Never touches calls |
| `ratel-gate-nft.service` | Loads that table at boot with empty sets, removes it on stop (runs as root, does only that) |
| `ratel-gate.service` | The agent in gate mode: keeps `blocked` equal to bss-app's `GET /v1/data-blocks`, every 30 seconds |
| `ratel-attach.nft` | Router lines (ADR 0019): drops everything to or from the attach-only pool (`RATEL_LINK_ATTACH_POOL`), so that session never reaches the internet. Never touches any other address |
| `ratel-attach-nft.service` | Loads that table at boot, removes it on stop (runs as root, does only that) |
| `ratel-gate-lab.sh` | Proves the gate table and agent in throwaway namespaces on a test machine, never on core-up |

## Layout on core-up

```
/opt/ratel-meter/releases/<release>/   code and its own virtualenv (owned by root, read-only)
/opt/ratel-meter/current               a link to the active release (the unit runs from here)
/etc/ratel-meter/ratel-meter.env       settings and the two API keys (mode 0600)
/etc/ratel-meter/ratel-meter.nft       the counting table
/etc/ratel-meter/ratel-gate.nft        the data gate table (ADR 0016)
/etc/ratel-meter/ratel-attach.nft      no internet for router lines' attach-only sessions (ADR 0019)
/var/spool/ratel-meter/                usage waiting to be sent (service user only, mode 0700)
/var/spool/ratel-meter/readings/       the previous counter reading of every address, so a restart loses nothing
```

## Installation

1. **Python 3.12 must exist on core-up** at `/opt/python-3.12/bin/python3.12`. Ubuntu 22.04 ships 3.10, so
   it is built from the python.org source with `make altinstall` and does not touch the system Python:
   [docs/runbooks/python-3.12-on-ubuntu-22.04.md](../../docs/runbooks/python-3.12-on-ubuntu-22.04.md).
   Installed on core-up on 2026-10-22 (3.12.15).

2. **Build the release on your machine, from a reviewed commit on `main`** (never from a working
   tree), and copy it over with the script and the unit files. The release carries its own
   dependencies as prebuilt Linux wheels (about 3 MB), so installing it needs no internet on core-up:
   ```bash
   git switch main && git pull
   scripts/release/build-meter-release.sh HEAD /tmp     # prints the tarball name and its SHA-256
   REL=ratel-meter-$(git rev-parse --short HEAD)
   scp /tmp/$REL.tar.gz deploy/core-up/install-release.sh deploy/core-up/ratel-meter.nft \
     deploy/core-up/ratel-meter-nft.service deploy/core-up/ratel-meter.service \
     deploy/core-up/ratel-meter.env.example <core-up>:/tmp/
   ```
   The builder refuses a commit that is not on `origin/main`, and builds for Python 3.12 on x86_64
   Linux. On core-up, compare `sha256sum /tmp/$REL.tar.gz` with the value it printed.

3. **Install the release** (creates the user `ratelmeter` and the folders, installs the
   dependencies from `requirements/constraints.txt`, checks the service user can import it):
   ```bash
   cd /tmp && sudo ./install-release.sh $REL.tar.gz /opt/python-3.12/bin/python3.12
   ```
   If it fails, the half-made release is removed and nothing else changes. Run it again after fixing.
   The install downloads packages, so core-up needs working DNS. On 2026-10-23 it failed once with
   `Temporary failure in name resolution` during a site uplink outage; `getent hosts pypi.org` answered
   again later and the same command then succeeded.

4. **Install the counting table, and check it before loading** (a dry run, nothing is applied):
   ```bash
   sudo cp /tmp/ratel-meter.nft /etc/ratel-meter/ratel-meter.nft
   sudo nft -c -f /etc/ratel-meter/ratel-meter.nft && echo "syntax accepted"
   ```

5. **Install the settings.** Put the two real keys in without displaying them in a ticket or chat:
   ```bash
   sudo install -m 0600 -o ratelmeter -g ratelmeter /tmp/ratel-meter.env.example /etc/ratel-meter/ratel-meter.env
   sudo -e /etc/ratel-meter/ratel-meter.env
   ```
   Until the real keys exist, any non-empty placeholder lets the agent start and read its own
   counters, but it cannot reach RatelLink or the usage API.

   **Point it at the two HTTPS servers and make it trust them.** RatelLink's proxy on core-cp and the
   RatelMeter API on bss-app use self-signed certificates. Both base URLs are `https://<address>` with no port
   (443), and the agent trusts only the certificates in `/etc/ratel-meter/trusted-certs.pem`, which
   `SSL_CERT_FILE` names. For each of the two servers, fetch its certificate, check the fingerprint against the one
   the server itself prints, and only then append it. Run this block once per server:
   ```bash
   read -r -p 'server address: ' HOST
   openssl s_client -connect "$HOST:443" </dev/null 2>/dev/null | openssl x509 -outform PEM > ~/server.pem
   openssl x509 -in ~/server.pem -noout -fingerprint -sha256     # compare with: openssl x509 -in <its certificate> -noout -fingerprint -sha256, run on that server
   sudo tee -a /etc/ratel-meter/trusted-certs.pem < ~/server.pem >/dev/null
   sudo grep -c BEGIN /etc/ratel-meter/trusted-certs.pem          # one more than before
   ```
   An env file made from an older template has **no `SSL_CERT_FILE` line**. Check, and add it if the count is 0
   (the leading newline keeps it off the last line, which may be a key):
   ```bash
   sudo grep -c '^SSL_CERT_FILE=' /etc/ratel-meter/ratel-meter.env
   printf '\nSSL_CERT_FILE=/etc/ratel-meter/trusted-certs.pem\n' | sudo tee -a /etc/ratel-meter/ratel-meter.env >/dev/null
   ```
   Without that line the agent checks certificates against the system store, rejects both servers, and logs only
   `meter.assignments.error` with `ConnectError`, even though `curl --cacert` works from a shell (seen 2026-10-31).

   Check the usage path with an empty request, which stores nothing. The key goes from the file straight into the
   request, so it is never shown or typed. **422** means the key, the certificate and the proxy rules are all
   right; 401 means the key differs from `METER_API_KEY` on bss-app; 403 means the proxy does not list core-up:
   ```bash
   read -r -p 'bss-app address: ' BSS
   K=$(sudo sed -n 's/^METER_AGENT_API_KEY=//p' /etc/ratel-meter/ratel-meter.env)
   printf 'Authorization: Bearer %s\n' "$K" | sudo curl -sS --cacert /etc/ratel-meter/trusted-certs.pem -H @- \
     -H 'Content-Type: application/json' -X POST -d '{}' -o /dev/null -w '%{http_code}\n' "https://$BSS/v1/usage"
   unset K BSS
   ```

6. **Install the units and check them with the host's own systemd:**
   ```bash
   sudo cp /tmp/ratel-meter-nft.service /tmp/ratel-meter.service /etc/systemd/system/
   sudo systemctl daemon-reload
   systemd-analyze verify /etc/systemd/system/ratel-meter-nft.service /etc/systemd/system/ratel-meter.service
   ```
   `systemd-analyze verify` must print nothing about these two files. Run it with `sudo`: without it, it prints
   a permission error about `netplan-ovs-cleanup.service`. A line about `RestartMode` in `snapd.service`
   also appears on Ubuntu 22.04 and is not about our files (seen 2026-10-23).

7. **Load the counting table, then run the agent once by hand before starting the service:**
   ```bash
   sudo systemctl start ratel-meter-nft.service
   sudo nft list table inet ratel_meter          # the table and its two empty sets
   sudo systemd-run --wait --pipe -p User=ratelmeter -p EnvironmentFile=/etc/ratel-meter/ratel-meter.env \
     -p AmbientCapabilities=CAP_NET_ADMIN -p CapabilityBoundingSet=CAP_NET_ADMIN \
     -p Environment=PYTHONPATH=/opt/ratel-meter/current/services \
     /opt/ratel-meter/current/venv/bin/python -m meter_agent.main --once
   echo "exit status: $?"
   ```
   Exit status 0 means it read the counters. An error line with `error_type` and status 1 says why not.
   Until RatelLink is reachable, a `meter.assignments.error` line with `ConnectError` and status 0 is the
   expected result (seen 2026-10-23): the counters were read, and any usage is kept in the spool.
   Once both base URLs are `https`, the same line means the agent does not trust the server's certificate (see step 5).

8. **Start the agent, and enable both at boot only when you are happy:**
   ```bash
   sudo systemctl start ratel-meter.service
   sudo systemctl enable ratel-meter-nft.service ratel-meter.service
   ```

## The data gate (ADR 0016)

Stops the internet of lines whose data is stopped (plan ended, or allowance used up on a plan that
stops data), keeping calls and texts. Same release and env file as the metering agent; its own table
and service. Install after the release that contains it, and after bss-app has `GET /v1/data-blocks`
and its nginx rule.

1. **Copy the files** from your machine (the release is already installed by `install-release.sh`):
   ```bash
   scp deploy/core-up/ratel-gate.nft deploy/core-up/ratel-gate-nft.service deploy/core-up/ratel-gate.service <core-up>:/tmp/
   ```
2. **Install them and check** (on core-up):
   ```bash
   sudo install -m 0644 -o root -g root /tmp/ratel-gate.nft /etc/ratel-meter/ratel-gate.nft
   sudo nft -c -f /etc/ratel-meter/ratel-gate.nft && echo SYNTAX OK
   sudo cp /tmp/ratel-gate-nft.service /tmp/ratel-gate.service /etc/systemd/system/ && sudo systemctl daemon-reload
   sudo systemd-analyze verify /etc/systemd/system/ratel-gate-nft.service /etc/systemd/system/ratel-gate.service
   ```
3. **Add the gate settings** to `/etc/ratel-meter/ratel-meter.env` (from `ratel-meter.env.example`):
   `METER_AGENT_GATE_MODE=report` and `METER_AGENT_GATE_ALLOW_ADDRESSES=<bss-app's public address>`.
4. **Load the table, run one pass by hand, then start it:**
   ```bash
   sudo systemctl start ratel-gate-nft.service && sudo nft list table inet ratel_gate | head -5
   sudo systemd-run --wait --pipe -p User=ratelmeter -p EnvironmentFile=/etc/ratel-meter/ratel-meter.env \
     -p AmbientCapabilities=CAP_NET_ADMIN -p CapabilityBoundingSet=CAP_NET_ADMIN \
     -p Environment=PYTHONPATH=/opt/ratel-meter/current/services \
     /opt/ratel-meter/current/venv/bin/python -m meter_agent.main --mode gate --once; echo "exit status: $?"
   sudo systemctl enable --now ratel-gate-nft.service ratel-gate.service
   ```
   Exit status 0 and a `meter.gate.applied` line with `blocked: 0` in report mode.
   `journalctl -u ratel-gate.service` shows `meter.gate.report` with `would_block` every 30 seconds.
5. **Enforce** only after a day of report and the lab test on site (ADR 0016, Rollout): set
   `METER_AGENT_GATE_MODE=enforce`, then `sudo systemctl restart ratel-gate.service`.

**Turn it off at once:** set `METER_AGENT_GATE_MODE=off` and restart `ratel-gate.service` (the set is
emptied on the next pass), or stop `ratel-gate.service` and then `ratel-gate-nft.service`, which
removes the table. A flush by hand lasts only until the agent's next pass, within 30 seconds.
**Check:** `sudo nft list set inet ratel_gate blocked` (the blocked addresses) and
`sudo nft list chain inet ratel_gate gate` (the drop counters).

## Upgrade and rollback

Routine upgrades: `scripts/deploy/deploy.sh meter` (docs/runbooks/deploying.md). By hand: build a new release (step 2), run `install-release.sh` (step 3), then
`sudo systemctl restart ratel-meter.service`. Rollback: point `/opt/ratel-meter/current` at the
previous release in `/opt/ratel-meter/releases/` (`sudo ln -sfn <old release> /opt/ratel-meter/current`)
and restart. Old releases are never deleted by the script.

## Verification

```bash
sudo systemctl status ratel-meter-nft.service ratel-meter.service
sudo journalctl -u ratel-meter.service -f
# The agent can read the table as its own user (this is what it runs):
sudo -u ratelmeter env -i /usr/sbin/nft -j list table inet ratel_meter | head -c 300; echo
```
The last command needs the capability the unit grants, so run under the unit, not as a plain shell, if it
reports "Operation not permitted". `journalctl` must not show `meter.counters.nft_failed`.

Refer to [docs/runbooks/ratel-meter.md](../../docs/runbooks/ratel-meter.md) for diagnostics and troubleshooting.

## Router lines: no internet for the attach-only session (ADR 0019)

Install this before setting `RATEL_LINK_ATTACH_POOL` on core-cp. Keep the pool in
`ratel-attach.nft` equal to that setting. On core-up:

```bash
# from the Mac
scp deploy/core-up/ratel-attach.nft deploy/core-up/ratel-attach-nft.service <core-up>:/tmp/
# on core-up
sudo install -m 0644 -o root -g root /tmp/ratel-attach.nft /etc/ratel-meter/ratel-attach.nft
sudo nft -c -f /etc/ratel-meter/ratel-attach.nft && echo SYNTAX OK
sudo cp /tmp/ratel-attach-nft.service /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/ratel-attach-nft.service
sudo systemctl enable --now ratel-attach-nft.service && sudo nft list table inet ratel_attach
```

The reload replaces a table of the same name loaded by hand, so a hand-made `ratel_attach` table
is taken over. Check: `sudo nft list table inet ratel_attach` shows the pool and counters that stay
at 0. Undo: `sudo systemctl disable --now ratel-attach-nft.service`.

### Immediate data restoration after a purchase

With enforcement enabled, the gate keeps an authenticated long poll open to the existing
`GET /v1/data-blocks` endpoint. A new purchase wakes the gate after billing finishes the restore
attempt. The gate reads the full list and current assignments again. Only this reconciliation
can change the blocked set. Repeated confirmations and declined purchases send no notification.

The gate still reconciles every 30 seconds by default, even during notification failures.
The cursor is local to the billing process. Restarts or a rolling switch can trigger an
extra read. Keep the single Uvicorn worker in the supplied unit. A missed notification
across workers is repaired by the regular poll. No new port, API key or database migration
is needed.

Deploy billing first. Verify an authenticated `?watch=start` returns 204 and an
`X-Ratel-Gate-Cursor` header. Then update the meter release and restart only
`ratel-gate.service`. Existing kernel rules remain loaded. Check the journal for
`meter.gate.refresh_requested` and `meter.gate.watch_unavailable`. If necessary, point
`current` back to the previous meter release and restart the gate to resume polling alone.
