# Command reference

Every command-line tool, its arguments, and what to be careful about. For the reasons behind a task, follow the
link to its runbook. RatelDesk does most daily work: use these for setup, recovery and the lab.

- **Runs on:** bss-app (`bss`), core-cp (`admin_cli`), or your own machine (the scripts at the end)
- **Checked against the tools by:** `tests/tooling/test_commands_page.py`

## Before you start

- **Money is in kobo:** ₦1,000 is `100000`.
- **Never put a password, PIN, API key, Ki or OPc on a command line, in a chat or in a ticket.** No tool here takes one as an argument.
- **`--help` is safe on every tool except the three timer jobs** ([below](#timer-jobs-do-not-run-by-hand)), which ignore it and start working.
- Files of SIMs, numbers or PINs: delete them with `shred -u` when done.

## The two helper functions

Neither is installed. Paste the function once per login, or add it to `~/.bashrc` on that host. It holds no secret.

**On bss-app:**

```bash
bss() {
  sudo -u ratelbss env PYTHONPATH=/opt/ratel-app/current/services \
    bash -c 'set -a; . /etc/ratel-app/ratel-app.env; set +a; exec "$@"' _ \
    /opt/ratel-app/current/venv/bin/python -m "$@"
}
```

**On core-cp:**

```bash
admin_cli() {
  sudo -u ratellink env PYTHONPATH=/opt/ratel-link/current/services \
    bash -c 'set -a; . /etc/ratel-link/ratel-link.env; set +a; exec "$@"' _ \
    /opt/ratel-link/current/venv/bin/python -m ratel_link.admin_cli "$@"
}
```

For the bss-app tools, the exit code (`echo $?`) is 0 for done, 1 for refused or a difference found, and 2 for could not run.

## Staff accounts: `staff_cli`

Everyday changes belong in RatelDesk (Staff & Audit), where the log names the admin. This tool is for the first admin
and for recovery: the log says only `staff_cli`. More: [bss-app.md](bss-app.md), "Staff accounts".

| Command | Arguments | What it does |
| --- | --- | --- |
| `list` | none | ID, role, state and email of every account |
| `create` | `--email` `--name` `--role` `[--password-stdin]` | Makes an account; asks for its password twice |
| `set-role` | `--email` `--role` | Changes the role; signs the person out |
| `reset-password` | `--email` `[--password-stdin]` | Sets a new password; signs the person out |
| `disable` | `--email` | Blocks sign-in; signs the person out |
| `enable` | `--email` | Lets them sign in again |

- `--role` is `agent` (Customer Care), `admin`, `noc` (Network Operations) or `auditor`.
- `--password-stdin` reads one line of standard input, for scripts.
- **It lets you disable the last admin.** RatelDesk does not.

```bash
bss app.bss_lines.staff_cli list
bss app.bss_lines.staff_cli create --email name@example.com --name "Full Name" --role agent
```

## SIMs and numbers: `stock_cli`

| Command | Arguments | What it does |
| --- | --- | --- |
| `add-sims` | `--file` | Loads a CSV with the columns `iccid,imsi,batch` |
| `add-numbers` | `--file` | Loads a CSV headed `msisdn`, one `234XXXXXXXXXX` per line |
| `summary` | none | Counts only |

- All or nothing, and safe to repeat. A file with a key column is refused: keys go to RatelLink
  ([`import-keys.sh`](#from-your-own-machine)).

```bash
bss app.bss_lines.stock_cli add-sims --file /tmp/sims.csv
```

## Plans, bundles and wallets: `ops_cli`

| Command | Arguments | What it does |
| --- | --- | --- |
| `plan list`, `bundle list` | none | Every plan or bundle, with its ID |
| `plan add` | `--name` `--price-kobo` `--validity-days` `--data-bytes` `--up-mbps` `--down-mbps` `--on-exhaustion` `[--slow-up-mbps]` `[--slow-down-mbps]` `[--channels]` | Adds a plan and puts it on sale at once |
| `plan retire` | `--plan-id` | Stops selling it |
| `bundle add` | `--name` `--price-kobo` `--validity-days` `--data-bytes` `[--channels]` | Adds a bundle |
| `bundle retire` | `--bundle-id` | Stops selling it |
| `wallet show` | `--line-id` | The balance in kobo |
| `wallet credit` | `--line-id` `--amount-kobo` `--reference` `--operator` | **Adds money** |
| `buy` | `--line-id`, `--plan-id` or `--bundle-id`, `--reference` | **Buys from the line's wallet** |
| `calls name-route` | `--route` `--from` `--operator` `[--until]` `[--apply]` | Counts the old outgoing calls that name no carrier. With `--apply`, **names their carrier** |

- `--on-exhaustion` is `slow` (give both slow speeds) or `stop`. `--channels` is `data` unless set.
- **`wallet credit` is permanent and is for the lab only.** The ledger cannot be edited. The customer is sent an SMS.
- **`calls name-route` is for calls made before the route was kept** ([ADR 0023](../adr/0023-call-records-with-their-carrier-cost-and-an-export.md)). `--from` is a Lagos
  day, `--until` a time with its offset (now when left out). Run it without `--apply` first and read the counts. It is
  right only for a period in which every outgoing call went to one carrier, and it never changes a call that already
  names a route.
- `--reference` protects against doing it twice: repeat a command with the **same** reference and nothing more is
  charged or credited. A new reference is a new transaction.

```bash
bss app.bss_money.ops_cli plan add --name "Lab weekly" --price-kobo 100000 --validity-days 7 \
  --data-bytes 2000000000 --up-mbps 10 --down-mbps 20 --on-exhaustion slow --slow-up-mbps 0.5 --slow-down-mbps 1
bss app.bss_money.ops_cli wallet show --line-id 12
bss app.bss_money.ops_cli calls name-route --route ICN --from 2026-12-05 --until 2026-12-31T12:41:00+01:00 --operator NAME
```

## Vouchers: `voucher_cli`

RatelDesk makes voucher batches with a printable sheet ([voucher-batches.md](voucher-batches.md)). Cards made here do
not appear as batches there.

| Command | Arguments | What it does |
| --- | --- | --- |
| `create-batch` | `--batch` `--count` `--value-kobo` `--out` | Makes cards; writes numbers and PINs to a new file |
| `set-state` | `--batch` `--to` | Moves the whole batch one step |
| `lock` | `--voucher-id` | Locks one card for good |

- `--to` moves in this order: `requested`, `approved`, `sent_to_printer`, `in_stock`, `on_sale`. A card sells only at
  `on_sale`. `expired` and `locked` are final; `used` is set by a redemption, so **never set it by hand**.
- **The `--out` file is the only copy of the PINs.** Never paste it anywhere; `sudo shred -u` it after printing.

```bash
bss app.bss_money.voucher_cli create-batch --batch lab-1 --count 5 --value-kobo 120000 --out /tmp/lab-1.csv
for to in approved sent_to_printer in_stock on_sale; do bss app.bss_money.voucher_cli set-state --batch lab-1 --to $to; done
```

## Usage against the network: `reconcile_cli`

Changes nothing. Steps: [ratel-meter.md](ratel-meter.md).

| Argument | Meaning |
| --- | --- |
| `--from`, `--to` | The window in Unix epoch seconds, on 5-minute boundaries |
| `--network-totals` | A file of `imsi,bytes` lines; **or** |
| `--network-total` | One number of bytes for the whole interface |
| `[--imsi]` | With `--network-total`: compare this SIM only |
| `[--tolerance-bps]` | Allowed difference; `100` (the default) is 1% |

```bash
bss app.meter_api.reconcile_cli --from 1793620800 --to 1793624400 --network-total 123456789
```

## One-time data repair: `data_repair_cli`

Without arguments it only counts. `--apply` makes the change. **Run it only while the data gate on core-up is in
`enforce`**, or expired lines get free internet: read `deploy/bss-app/README.md`, "Giving back the data APN", first.

```bash
bss app.bss_lines.data_repair_cli
```

## Timer jobs: do not run by hand

These take no arguments and **start working as soon as they are called, even with `--help`**.

| Job | Timer | What it does |
| --- | --- | --- |
| `app.bss_money.rating_cli` | `ratel-rating.timer`, every 5 minutes | Deducts data; slows, cuts and restores lines |
| `app.bss_money.calls_cli` | `ratel-calls.timer`, every minute | Charges calls, once charging is switched on |
| `app.bss_money.check_cli` | `ratel-ledger-check.timer`, nightly | Checks wallets against the ledger |

To run one early, start its service, so that two never run at once:

```bash
sudo systemctl start ratel-rating.service
sudo journalctl -u ratel-rating.service -n 20 --no-pager
systemctl list-timers 'ratel-*'
```

## RatelLink, on core-cp: `admin_cli`

More: [ratel-link.md](ratel-link.md).

| Command | Arguments | What it does |
| --- | --- | --- |
| `init-db` | none | Creates the indexes; safe to repeat |
| `key generate` | `--out` | Makes the SIM encryption key file; never overwrites one |
| `api-key list` | none | Calling systems and key dates, never the keys |
| `api-key create` | `--id` `--name` | Registers a system; shows its key once |
| `api-key rotate` | `--id` | Adds a new key; the old one works for an overlap |
| `api-key revoke` | `--id` `--generation` | Ends one key now |
| `api-key disable` | `--id` | Stops a whole system |
| `api-key check-expiry` | none | Counts the keys close to expiry |
| `router-mode` | `--imsi`, then `on` or `off` | Makes a line a router line (ADR 0019) |
| `rename-data-apn` | `[--apply]` | One-time rename; counts only without `--apply` |

- **`api-key disable --id bss-app` cuts RatelBSS off from the network.** `revoke` does too, if it ends the key in use.
- **Losing the key file loses every stored SIM key.** Keep an offline copy, apart from the database backups.

```bash
admin_cli api-key list
```

## Backup, on bss-app

```bash
sudo systemctl start ratel-bss-backup.service
sudo journalctl -u ratel-bss-backup.service -n 5 --no-pager     # "wrote ratel_bss-... kept"
```

Restoring: [bss-backup-restore.md](bss-backup-restore.md).

## From your own machine

| Script | Arguments | What it does |
| --- | --- | --- |
| `scripts/deploy/deploy.sh` | `app`, `desk`, `meter`, `calls` or `link`; `[--dry-run]` `[--commit REF]` `[--tarball FILE]` `[--yes]` | Deploys merged code to one host ([deploying.md](deploying.md)) |
| `scripts/sims/import-keys.sh` | The last four digits of each IMSI, **or** `--prefix 62100` `[--include-deactivated]` | Sends SIM keys to RatelLink; asks for a caller key, hidden |

```bash
scripts/deploy/deploy.sh app --dry-run
```
