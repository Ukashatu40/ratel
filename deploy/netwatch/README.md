# deploy/netwatch: the network page's collector

The collector behind RatelDesk's Network page ([ADR 0014](../../docs/adr/0014-rateldesk-roles-and-a-read-only-network-page.md)).
It runs every 30 seconds on **core-cp, core-up and the voice VM**, reads what the terminal shows,
and posts one report to bss-app. It only reads: it never restarts, changes or deletes anything.

| VM | What it reports |
| -- | --------------- |
| core-cp | The eNBs with an S1 connection (`ss --sctp`, port 36412); phones attached, phones connected, data sessions, bearers (Open5GS MME and SMF metrics); PCRF Rx connections (port 3871); its services |
| core-up | Its services |
| voice VM | VoLTE registrations and calls in progress (the P-CSCF's `kamcmd stats.get_statistics`); its containers and services |

The code is `services/netwatch` (the standard library only, Python 3.10 or newer, so nothing to install but the folder).
It runs as its own system user, `ratel-netwatch`, never root. On the voice VM it is added to the `docker` group,
which `docker exec pcscf kamcmd` needs; that group is as strong as root on that VM, which is why
the collector there only runs fixed commands from `collect.py`.

## Install on one VM

On your machine, from the repository (the commit you are deploying):

```bash
scp -r services/netwatch deploy/netwatch/ratel-netwatch.service deploy/netwatch/ratel-netwatch.timer \
  deploy/netwatch/ratel-netwatch.env.example <vm>:/tmp/
```

On the VM:

```bash
id ratel-netwatch >/dev/null 2>&1 || sudo useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin ratel-netwatch
sudo install -d -m 0755 /opt/ratel-netwatch
sudo rm -rf /opt/ratel-netwatch/netwatch && sudo cp -r /tmp/netwatch /opt/ratel-netwatch/
sudo find /opt/ratel-netwatch -name __pycache__ -prune -exec rm -rf {} +
sudo chown -R root:root /opt/ratel-netwatch && sudo chmod -R go-w /opt/ratel-netwatch
sudo install -m 0600 -o root -g root /tmp/ratel-netwatch.env.example /etc/ratel-netwatch.env
sudo -e /etc/ratel-netwatch.env        # NETWATCH_ROLE, NETWATCH_URL, NETWATCH_KEY, NETWATCH_CA_FILE
sudo cp /tmp/ratel-netwatch.service /tmp/ratel-netwatch.timer /etc/systemd/system/
# voice VM only:
sudo install -d /etc/systemd/system/ratel-netwatch.service.d
printf '[Service]\nSupplementaryGroups=docker\n' | sudo tee /etc/systemd/system/ratel-netwatch.service.d/docker.conf
sudo systemctl daemon-reload
```

Check what it would send before turning it on (it posts nothing):

```bash
sudo systemd-run --wait --pipe --quiet -p User=ratel-netwatch -p EnvironmentFile=/etc/ratel-netwatch.env \
  -p Environment=PYTHONPATH=/opt/ratel-netwatch -p WorkingDirectory=/opt/ratel-netwatch \
  /usr/bin/python3 -m netwatch.main --dry-run   # voice VM: add -p SupplementaryGroups=docker
```

Units the VM does not have show as `inactive`: list the ones it has in `NETWATCH_SERVICES`. A route the VM
must have (the voice VM's way back to the phones through core-up) goes in `NETWATCH_ROUTES` and shows as
`route:<name>`. Then:

```bash
sudo systemctl enable --now ratel-netwatch.timer
sleep 35; journalctl -u ratel-netwatch.service --since "2 min ago" --no-pager | tail -5
```

A run that posted logs nothing but systemd's start and finish lines. `bss-app answered 401` means
the key is not the one in bss-app's `NETWORK_COLLECTOR_KEYS` for this VM; `could not post` that
bss-app cannot be reached (address, its certificate in `NETWATCH_CA_FILE`, or nginx's allow lines).

## Verify the route check

The collector reads the Linux main IPv4 table from `/proc/net/route` once per report when routes
are configured. Some versions of `ip` call `capset` on startup, which the service sandbox blocks
with SIGSYS. Keep the sandbox in place. The new reader needs no extra privileges.

- **active** means the exact destination and mask have a usable route via the configured gateway.
- **inactive** means the exact route is absent, rejected or goes elsewhere. A default route cannot
  satisfy the IMS pool check.
- **unknown** means the table could not be read or parsed, or equally preferred routes disagree.
  The other checks still run.

Compare a dry run with `ip -4 route show exact <network>` from the operator shell. Run the same
dry run with a deliberately incorrect gateway in a temporary test configuration to verify the
negative case. Leave the real route and configuration intact. The check covers routing only.
Verify actual call and SMS delivery separately.

For a collector-only upgrade, save a copy of the installed `netwatch/collect.py` outside the
package. Verify the accompanying `main.py` is compatible. Replace `collect.py` atomically and
check the next two scheduled reports. If either check regresses, atomically restore the saved
file and verify the next report. The timer loads the module afresh on each run. No service
restart is needed.

## On bss-app

- `NETWORK_COLLECTOR_KEYS=core-cp=<key>,core-up=<key>,voice=<key>` and `NETWORK_SITES` in
  `/etc/ratel-app/ratel-app.env` (deploy/bss-app/ratel-app.env.example), then restart ratel-app.
- nginx: `deploy/bss-app/nginx/add-network-reports-path.py` adds `location = /v1/network/reports`,
  admitting only the three VMs.

## Turn it off

```bash
sudo systemctl disable --now ratel-netwatch.timer
```

The page then shows the VM as silent after 90 seconds. Nothing else depends on it.
