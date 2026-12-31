# deploy/bss-app

Business host. Runs the **app** (RatelBSS, the RatelMeter API, and the RatelDesk and RatelPay back ends)
with PostgreSQL and Redis on the same VM. Public only through a reverse proxy, and only RatelPay and the
payment webhook; everything else is for the office network and the VPN.

**Status (2026-10-23): drafted, never run on a real host.** The VM does not exist yet (the network lead was
asked to create it). What was proven without it: the install script and the dependencies in a clean Ubuntu-like
container with **no network**, the app starting as the service user and answering `/healthz`, the unit with
`systemd-analyze verify` on Ubuntu 24.04's systemd, and the two PostgreSQL roles on a throwaway database
(migrations as the owner, then the service role can read and write rows and cannot change the schema). **Not
proven:** everything on the real host (PostgreSQL and Redis from apt, the proxy and its certificate, boot,
restart on failure, backups). Write down every difference from these steps in the PR that fixes the files.

Rules: secrets live in owner-only environment files on the host, never here. Production changes go through
reviewed commits. Nobody edits production by hand. A bad deploy here must never be able to take RatelCore
down, which is why business, voice and ops each have their own VM.

Owner: Software team (project lead). TODO: confirm host details and how deployment credentials are handled.

## What is here

| File | Purpose |
| ---- | ------- |
| `install-release.sh` | Installs a release into its own folder with its own virtualenv and points `current` at it. Never restarts anything and never runs a migration |
| `ratel-app.service` | The app. Runs as the unprivileged user `ratelbss`, no capabilities, listens on `127.0.0.1:8000` |
| `ratel-app.env.example` | The app's settings, with placeholders |
| `ratel-rating.service`, `.timer` | The rating job every five minutes (usage, out of data, restore, and renewal if turned on) |
| `ratel-calls.service`, `.timer` | The call job every minute. It rates every call (what it costs under the tariff of its start, no money taken, ADR 0023), and charges calls from airtime with the SMS after each one (charging is off until `CALL_CHARGING_FROM` is set) |
| `ratel-ledger-check.service`, `.timer` | The nightly check that every wallet equals its ledger |
| `ratel-pgbackup.sh`, `ratel-pgbackup.service`, `.timer` | The nightly dump of the PostgreSQL database, kept on the VM (see "Backups") |
| `postgres-roles.sql` | The two database roles: an owner for migrations, and a runtime role that cannot change the schema |
| `nginx/ratel-app.conf.example` | A TLS reverse proxy template. RatelDesk (static files, office and VPN only) and the public paths: the RatelPay page (`/pay`, one static file from the release), the three calls the page makes, and Paystack's webhook |
| `nginx/add-pay-page-and-desk.py` | Brings a live nginx config made from an older template up to date: adds the RatelPay page and RatelDesk blocks and changes nothing else |
| `nginx/make-desk-public.py` | Serves RatelDesk publicly under its own name (decision 61): first a plain-HTTP server for the certificate check, then, once the certificate exists, the name, the certificate and no address list on the Desk, sign-in and the staff API. Every other path keeps its addresses ([runbook](../../docs/runbooks/desk-public-domain.md)) |
| `nginx/add-staff-password-path.py` | Gives `/v1/auth/password` (a new staff member choosing a password, ADR 0020) the sign-in path's rate limit in the live file, in every server that has a sign-in block |
| `nginx/ratel-pay-key.conf.example` | The one line that adds the redemption key (`PAY_API_KEY`) to that public path. Real file: root-owned, never committed |

## Layout on bss-app

```
/opt/ratel-app/releases/<release>/   code and its own virtualenv (owned by root, read-only)
/opt/ratel-app/current               a link to the active release (the unit runs from here)
/etc/ratel-app/ratel-app.env         the app's settings, database password and API keys (mode 0600)
/etc/ratel-app/ratel-app-migrate.env DATABASE_URL of the owner role, for migrations only (root, mode 0600)
```

## Installation

Assumes **Ubuntu 24.04 LTS**, which ships Python 3.12 (so none of the source-build work the 22.04 core hosts
needed), PostgreSQL 16 (the version CI tests against) and Redis 7. On another OS, change step 1.

1. **Host packages, and check the services listen on this host only:**
   ```bash
   sudo apt-get update          # a fresh image's package list is stale; without it some downloads answer 404
   sudo apt-get install -y python3.12 python3.12-venv postgresql redis-server nginx chrony
   sudo ss -tlnp | grep -E ':(5432|6379)\b'     # both must show 127.0.0.1, never 0.0.0.0
   chronyc tracking | grep -E 'Leap status|System time'
   ```

2. **Create the database and its two roles, then set their passwords at the prompt** (never in a file or on
   a command line). The file is not on the host yet: copy it from your machine first
   (`scp deploy/bss-app/postgres-roles.sql <bss-app>:/tmp/`), into `/tmp` so the `postgres` user can read it:
   ```bash
   sudo -u postgres psql -v ON_ERROR_STOP=1 -f /tmp/postgres-roles.sql
   sudo -u postgres psql -c '\password ratel_owner'
   sudo -u postgres psql -c '\password ratel_app'
   ```

3. **Build the release on your machine, from a reviewed commit on `main`**, with its dependencies inside
   (about 27 wheels, so installing needs no internet on bss-app), and copy it over:
   ```bash
   git switch main && git pull
   scripts/release/build-release.sh app HEAD /tmp          # prints the tarball name and its SHA-256
   REL=ratel-app-$(git rev-parse --short HEAD)
   scp /tmp/$REL.tar.gz deploy/bss-app/install-release.sh deploy/bss-app/ratel-app.service \
     deploy/bss-app/ratel-rating.service deploy/bss-app/ratel-rating.timer \
     deploy/bss-app/ratel-calls.service deploy/bss-app/ratel-calls.timer \
     deploy/bss-app/ratel-ledger-check.service deploy/bss-app/ratel-ledger-check.timer \
     deploy/bss-app/ratel-app.env.example deploy/bss-app/nginx/ratel-app.conf.example \
     deploy/bss-app/nginx/ratel-pay-key.conf.example <bss-app>:/tmp/
   ```
   On bss-app, compare `sha256sum /tmp/$REL.tar.gz` with the value printed above.
   `/tmp` is emptied when the host reboots (and this site has nightly power cuts), so a copy that waits overnight is
   gone. The release does not contain the `deploy/` files. If they are gone, fetch them again from the public
   repository on bss-app, then compare each file's SHA-256 with `shasum -a 256 deploy/bss-app/<file>` on your machine:
   `curl -fsSL https://raw.githubusercontent.com/<owner>/ratel/<commit>/deploy/bss-app/<file> -o /tmp/<file>`.

4. **Install the release** (creates the user `ratelbss` and the folders, checks the service user can import it):
   ```bash
   cd /tmp && sudo ./install-release.sh $REL.tar.gz python3.12
   ```
   If it fails, the half-made release is removed and nothing else changes.

5. **Install the settings.** Put the passwords and keys in without displaying them in a ticket or chat:
   ```bash
   sudo install -m 0600 -o ratelbss -g ratelbss /tmp/ratel-app.env.example /etc/ratel-app/ratel-app.env
   sudo -e /etc/ratel-app/ratel-app.env
   sudo install -m 0600 -o root -g root /dev/null /etc/ratel-app/ratel-app-migrate.env
   sudo -e /etc/ratel-app/ratel-app-migrate.env      # one line: DATABASE_URL=postgresql+psycopg://ratel_owner:<password>@127.0.0.1:5432/ratel_bss
   ```
   The two files hold **different** roles: `ratel_owner` here, `ratel_app` in `ratel-app.env`. The migration file needs
   nothing else (no API keys). `permission denied for schema public` from the migration means it was given `ratel_app`.

6. **Run the database migrations as the owner role** (a deliberate step, never part of an install). Read the
   migration first: some refuse to roll back while they hold rows.
   ```bash
   sudo systemd-run --wait --pipe -p User=ratelbss -p EnvironmentFile=/etc/ratel-app/ratel-app-migrate.env \
     -p Environment=PYTHONPATH=/opt/ratel-app/current/services -p Environment=PYTHONDONTWRITEBYTECODE=1 \
     /opt/ratel-app/current/venv/bin/python -m alembic -c /opt/ratel-app/current/services/app/alembic.ini upgrade head
   ```

7. **Install the unit, check it with the host's own systemd, and start it:**
   ```bash
   sudo cp /tmp/ratel-app.service /etc/systemd/system/ && sudo systemctl daemon-reload
   sudo systemd-analyze verify /etc/systemd/system/ratel-app.service     # must print nothing about this file
   sudo systemctl start ratel-app.service
   curl -s http://127.0.0.1:8000/healthz                                 # {"status":"ok"}
   curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8000/readyz   # 200 once migrations ran and Redis answers
   ```
   A 503 from `/readyz` names its reason only in the journal (`readiness.failed`: `database`, `migrations`,
   `redis` or `ratel_link_key`). Enable it at boot (`systemctl enable`) only when you are happy, then reboot once to prove it comes back.

8. **The proxy.** Copy `ratel-app.conf.example` to `/etc/nginx/conf.d/ratel-app.conf`, replace every
   `<placeholder>`, install the certificate, then make the redemption key: `openssl rand -base64 32`, put it in
   `/etc/ratel-app/ratel-app.env` as `PAY_API_KEY` and, from `ratel-pay-key.conf.example`, in
   `/etc/nginx/ratel-pay-key.conf` (root-owned, group of the nginx user, mode 0640; the same value in both).
   The RatelPay page is `web/pay/index.html` in the release, served at `https://<host>/pay`. Test with `sudo nginx -t`,
   then reload, then open that address. TODO: the domain name and
   certificate for RatelPay, and the firewall rules (443 public for RatelPay and the webhook only; 22 from admin
   addresses only; the core-up and voice agents to the usage path only).

8b. **RatelDesk, the staff site.** On your machine, from a commit on `main`: `scripts/release/build-desk.sh` (needs Node and
   npm) builds `ratel-desk-<commit>.tar.gz` and prints its SHA-256. Copy it to `/tmp` on bss-app, check the hash, then:
   ```bash
   sudo sha256sum /tmp/ratel-desk-*.tar.gz              # same as the one printed where it was built
   NAME=$(basename /tmp/ratel-desk-*.tar.gz .tar.gz)    # exactly one file must match
   sudo install -d -m 0755 /var/www/desk-releases "/var/www/desk-releases/$NAME"
   sudo tar -xzf "/tmp/$NAME.tar.gz" --strip-components=1 -C "/var/www/desk-releases/$NAME"
   sudo chown -R root:root "/var/www/desk-releases/$NAME" && sudo chmod -R go-w "/var/www/desk-releases/$NAME"
   sudo ln -sfn "/var/www/desk-releases/$NAME" /var/www/ratel-desk
   ```
   The proxy serves `/var/www/ratel-desk` (the link) to the office range and the VPN only. To go back to the previous
   release, point the link at its folder again. Old folders are never deleted by these steps. The Desk calls the API
   on the host it is served from, so it needs no setting. Open `https://<host>/` from inside the range and sign in with a
   staff account (step 10 makes the first; an admin adds the rest under Staff & Audit). From outside the range the answer is 403, which is right.

9. **The timers** (after the app answers `healthz` and the migrations are done). Copy the six files, check them, and
   enable the timers (not the services, which the timers start):
   ```bash
   sudo cp /tmp/ratel-rating.service /tmp/ratel-rating.timer /tmp/ratel-calls.service /tmp/ratel-calls.timer \
     /tmp/ratel-ledger-check.service /tmp/ratel-ledger-check.timer /etc/systemd/system/ && sudo systemctl daemon-reload
   sudo systemd-analyze verify /etc/systemd/system/ratel-{rating,calls,ledger-check}.{service,timer}
   sudo systemctl enable --now ratel-rating.timer ratel-calls.timer ratel-ledger-check.timer
   systemctl list-timers 'ratel-*'
   sudo systemctl start ratel-rating.service; systemctl status ratel-rating.service --no-pager | head -8
   ```
   The rating job needs `RATEL_LINK_API_KEY` set to a real key in `ratel-app.env` (it exits 2 without one). Decide
   `RATING_AUTO_RENEW` and `VAT_RATE_BPS` there too (docs/runbooks/bss-app.md says what each does). A timer that
   missed its time while the host was off runs once as soon as the host is back (the nightly power cut).

10. **The first admin** (after the migrations). RatelDesk's staff sign in with an email and a password; there is no
    sign-up and no default account. Make the first admin by hand, typing the password at the prompt (it is never an
    argument), then check you can sign in through the proxy. More accounts and the day-to-day tasks are in
    docs/runbooks/bss-app.md, "Staff accounts":
    ```bash
    sudo -u ratelbss env PYTHONPATH=/opt/ratel-app/current/services \
      bash -c 'set -a; . /etc/ratel-app/ratel-app.env; set +a; exec "$@"' _ \
      /opt/ratel-app/current/venv/bin/python -m app.bss_lines.staff_cli create --email <you> --name "<your name>" --role admin
    ```
    Errors like `<name>: No such file or directory` or `syntax error near unexpected token` from a line of the env file
    mean a `<placeholder>` is still in it (bash reads this file here; `<` is a redirect). Replace the value or comment
    the line out; the account is still made, but the lines after the bad one are not read.

## Backups

A nightly **encrypted** dump of the host's database (`ratel_bss`), run by `postgres` over the local socket. It is dumped,
read back (`pg_restore --list`), encrypted with `age` to the public keys in `/etc/ratel-backup/age-recipient.txt`, and only
then kept; the plain dump is deleted at once. The newest 14 are kept and older ones deleted **after** a good new one
exists. A failed dump leaves no file behind and deletes nothing. It catches up after a power cut (`Persistent=true`).

The network team's older backup (`ratel-pgbackup.*`, dumping the `ratel-postgres` container) is a different thing and keeps
its names; this one is `ratel-bss-backup.*`.

```bash
# files copied to /tmp with the others (scp deploy/bss-app/ratel-bss-backup.* <bss-app>:/tmp/)
command -v age && sudo -u postgres test -r /etc/ratel-backup/age-recipient.txt && echo recipient-readable   # both must pass
sudo install -m 0755 -o root -g root /tmp/ratel-bss-backup.sh /usr/local/sbin/ratel-bss-backup
sudo install -d -m 0700 -o postgres -g postgres /var/backups/ratel-bss
sudo cp /tmp/ratel-bss-backup.service /tmp/ratel-bss-backup.timer /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/ratel-bss-backup.{service,timer}     # must print nothing about these files
sudo systemctl start ratel-bss-backup.service && sudo journalctl -u ratel-bss-backup.service -n 5 --no-pager   # "wrote ratel_bss-... kept"
sudo systemctl enable --now ratel-bss-backup.timer && systemctl list-timers ratel-bss-backup.timer
```

**These dumps are on the same VM.** They protect against a mistake or a damaged table, not against losing the VM or its
disk. A copy that leaves the host (they are encrypted, so a copy is safe to move) needs a destination from the network
team. TODO(network lead).

**Only the holder of the private key can read them, and a backup is proven only by a restore.** Where the private key is
kept, and who rehearsed a restore, are in [docs/runbooks/bss-backup-restore.md](../../docs/runbooks/bss-backup-restore.md).
Do that rehearsal once before the demo.

## Upgrade and rollback

Upgrade: build a new release (step 3), install it (step 4), run the migrations if the release has new ones
(step 6), then `sudo systemctl restart ratel-app.service`. Rollback: point `/opt/ratel-app/current` at the
previous release in `/opt/ratel-app/releases/` (`sudo ln -sfn <old release> /opt/ratel-app/current`) and restart.
Old releases are never deleted by the script. A code rollback changes no data. **A migration is not undone by
pointing at an old release:** `alembic downgrade -1` refuses to drop tables that hold rows, so restore from a
backup instead.

## Giving back the data APN (once, ADR 0016 step 5)

Until the release of 2026-12-11 the state machine removed the data APN (`ratelplus.net`) when a line expired or ran
out on a plan that stops, and Open5GS then refused the phone's whole attach ("Emergency calls only"). Run this once,
**only after the data gate on core-up is in `enforce`** (deploy/core-up/README.md) and this release is installed:
otherwise the expired lines get their internet back for free.

```bash
sudo -u ratelbss env PYTHONPATH=/opt/ratel-app/current/services \
  bash -c 'set -a; . /etc/ratel-app/ratel-app.env; set +a; exec "$@"' _ \
  /opt/ratel-app/current/venv/bin/python -m app.bss_lines.data_repair_cli            # counts only
# then the same line with --apply at the end
```

It sends RatelLink `/data` with the plan's speeds for every line in service (`slow` for one out of data on a plan that
slows, `full` for the rest) and leaves suspended and terminated lines alone. Safe to repeat. It prints counts and line
ids, never an IMSI. A line RatelLink refuses (listed with its status) is usually one deleted from the HSS by the old
`/deactivate` rule: buy it a plan in RatelDesk. Phones pick the APN up at their next attach (airplane mode toggle).

## Verification

```bash
sudo systemctl status ratel-app.service
sudo journalctl -u ratel-app.service -n 50 --no-pager
curl -s http://127.0.0.1:8000/healthz
```
`journalctl` must show no `ERROR` line. See [docs/runbooks/bss-app.md](../../docs/runbooks/bss-app.md) for diagnostics.
