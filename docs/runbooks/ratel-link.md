# Runbook: RatelLink

Keep it short. The person reading it is tired and the service is down. Never put a key, a token or
real customer data in a ticket, a chat message or this file. If you see one in a log, stop and tell
the project lead (see "If a key is exposed").

- **Last verified:** in a clean Linux container only (2026-10-13). TODO: nobody has followed these steps on core-cp yet
- **Owner:** @Ukashatu40 (RatelLink owner)
- **Runs on:** core-cp, as the systemd unit `ratel-link.service` (files and install steps in `deploy/core-cp/`)

Decisions behind this page: [ADR 0006](../adr/0006-ki-opc-encryption-at-rest.md) (encryption of Ki
and OPc) and [ADR 0007](../adr/0007-api-key-verification-and-rotation.md) (API keys).

## Service and purpose

RatelLink is the provisioning API. It holds each SIM's keys and is the only writer to RatelCore's
subscriber database. RatelBSS calls it, and the RatelMeter agent reads `GET /v1/assignments`.
Every `/v1` call needs `Authorization: Bearer <key>`.

## Health checks

- `GET http://127.0.0.1:<port>/healthz` returns `{"status":"ok"}`. This is **liveness only**: it
  does not check MongoDB or the key.
- `GET http://127.0.0.1:<port>/readyz` is **readiness**: 200 `{"status":"ready"}` only when MongoDB
  answers (as the `ratel_link` user, so a wrong password fails too) and the encryption key is
  loaded. Otherwise 503 `{"status":"unavailable"}` and nothing else: the body never says why. The
  reason is in the log: `readiness.failed` with `component` `store` or `key`. Reachable from the
  host only; the proxy does not forward it. With MongoDB down the call takes up to 5 seconds (the
  driver's connection timeout), so give a monitor a timeout longer than that.
- After a start, read the startup log lines (below). Healthy means none of these appeared:
  `key.provider.none`, `startup.indexes.missing`, `startup.checks.failed`.
- Degraded looks like: callers getting 401 after a rotation, 500 on `/v1` (usually MongoDB), or an
  `api_key.expiring` warning.

## Dependencies

- MongoDB on `127.0.0.1`, reached as the `ratel_link` user (privileges in `deploy/core-cp/mongo/`). If it is down, authenticated routes fail with 500.
  They never fall open.
- The encryption key file (below). Without it RatelLink does not start outside `local`/`test`.
- A correct clock (NTP). Key expiry is checked against the host's UTC time.

## Logs

JSON on stdout (`journalctl -u <unit>`). Events that matter:

| Event | What it tells you |
| ----- | ----------------- |
| `auth.rejected` (`reason`, `api_key_id`) | A caller got 401. The reason is only here, never in the response. |
| `api_key.expiring` | A key is close to its 90-day end. Rotate it. |
| `api_key.created`, `.rotated`, `.revoked`, `.disabled` | Someone ran the admin CLI. |
| `key.provider.none` | Started with no encryption key. Never acceptable on core-cp. |
| `startup.indexes.missing` | Run `init-db`. |
| `sim.import.created`, `.unchanged`, `.conflict` | A SIM import. `conflict` means a caller sent different keys for a known IMSI: nothing was changed, ask the caller why. Never contains the IMSI or a key. |
| `line.activate.*`, `line.data.*`, `line.deactivate.*` | A line was activated, its data changed, or it was deactivated. `unchanged` is a repeated request. `line.deactivate.orphan_removed` (warning): a subscriber document existed that RatelLink had no record of, and it was deleted. Never contains the IMSI, number, reason or a key. |
| `voice.template.unavailable`, `startup.voice.template.*` | No usable voice template. Set `RATEL_LINK_VOICE_TEMPLATE_FILE` to the lab's exported subscriber document (outside the repository) and restart. Lines without voice still work. |
| `startup.subscribers.index.missing` | The core's `subscribers` collection has no unique index on `imsi`. RatelLink never creates one. Ask the network team. |
| `key.unavailable` | A request needed the encryption key and there was none. Callers got 503. Check the key file. |
| `startup.checks.failed` | MongoDB was unreachable at startup. |
| `readiness.failed` (`component`, `exc_type`) | `/readyz` answered 503. `component` is `store` (MongoDB unreachable, wrong password or a missing privilege) or `key` (no usable encryption key). Never contains the driver's message. |

Logs must not contain keys, tokens or Ki/OPc. If you find one, it is a security issue: see below.
Run the service with the HTTP server's own access log off, because it prints raw paths that contain
IMSIs. The unit file starts it with `--no-access-log`, and RatelLink's own request log records the route template (`/v1/lines/{imsi}`), never the real path.

## The encryption key file

- **Location:** the path in `RATEL_LINK_KEY_FILE`: `/etc/ratel-link/ratel_link.key` (outside any
  Git checkout and outside backups that leave the host). Id of the key: `RATEL_LINK_KEY_ID`.
- **Permissions:** a regular file (not a symlink), owned by the user that runs RatelLink, mode 0600
  or 0400. RatelLink refuses to start otherwise, and the error names the path and the problem.
- **Create (first time only), as the service user:**
  `python -m ratel_link.admin_cli key generate --out <path>`. It refuses to overwrite an existing
  file and prints nothing secret.
- **Never** create a second key file "to try" in the same place, copy it into a ticket, or run
  `cat` on it in a shared terminal.
- **Backup: done (decision of 2026-10-26, DECISIONS_PENDING 17).** Losing this file loses every stored Ki
  and OPc ciphertext, so it has two **offline encrypted copies**, never stored with database backups and
  never sent in a ticket or chat. Do not import a real SIM key if either copy is missing.
  - **Owner of the key and of the first copy:** the project lead (@Ukashatu40), on an offline flash drive.
  - **Second copy:** the network lead (@CaptRaven), on his own drive, off his laptop. Handed over in person on
    2026-10-27, with the passphrase given by word of mouth. Each holder keeps the passphrase in their own
    password manager, **apart from the file**.
  - **What the copy is:** `ratel_link-20261026.key.gpg`, the key encrypted with `gpg --symmetric`
    (AES-256, a long random passphrase). The SHA-256 of that encrypted file is
    `934856e68f5e0ae6bbc79441afb8071b34943095ba094045b5f6ede5b94aef54`: a holder can check their copy has not
    been corrupted with `shasum -a 256`. The key's own fingerprint, to prove a restore got the same key, is the
    first 16 characters of its SHA-256: `8bd6904f6d42968a`. Both are safe to write down; neither reveals the key.
  - **When it must be redone:** the key has no rotation tool, so it should never change. If it ever does (a
    new key file, a re-encryption), make both copies again before anything else and replace the values above.
  - **Make a backup** (on core-cp; the passphrase is typed at the prompt, never on a command line):
    ```
    sudo sha256sum /etc/ratel-link/ratel_link.key | cut -c1-16        # the fingerprint to record
    sudo gpg --pinentry-mode loopback --symmetric --cipher-algo AES256 \
      --s2k-digest-algo SHA512 --s2k-count 65011712 \
      --output /tmp/ratel_link-<date>.key.gpg /etc/ratel-link/ratel_link.key
    sudo chown "$USER" /tmp/ratel_link-<date>.key.gpg
    ```
    then copy it off with `scp`, and `sudo shred -u` the copy on core-cp.
  - **Restore** (the key file is lost or damaged; do **not** run `key generate`, a new key cannot read the
    old ciphertext). Copy the holder's file to `/tmp` on core-cp, then:
    ```
    sudo gpg --pinentry-mode loopback --decrypt --output /etc/ratel-link/ratel_link.key /tmp/ratel_link-<date>.key.gpg
    sudo chown ratellink:ratellink /etc/ratel-link/ratel_link.key && sudo chmod 600 /etc/ratel-link/ratel_link.key
    sudo sha256sum /etc/ratel-link/ratel_link.key | cut -c1-16        # must equal the fingerprint above
    sudo base64 -d /etc/ratel-link/ratel_link.key | wc -c             # must print 32
    sudo shred -u /tmp/ratel_link-<date>.key.gpg && sudo systemctl restart ratel-link
    ```
  - **Rehearsed:** on 2026-10-26 with a throwaway key (made, encrypted, wiped, decrypted: same fingerprint,
    32 bytes), and the real backup file was decrypted on core-cp the same day and gave `8bd6904f6d42968a`. A
    restore onto a clean host has not been done.

## API keys

All commands run on core-cp as the service user, from the service directory, with the service's
environment loaded (the same file the unit uses). `PYTHONPATH=services` is assumed. The `admin_cli`
helper that does this, and every argument, are in [commands.md](commands.md).

| Task | Command |
| ---- | ------- |
| Create the indexes (once per environment, safe to repeat) | `python -m ratel_link.admin_cli init-db` |
| Register a calling system and print its first key | `python -m ratel_link.admin_cli api-key create --id bss-app --name "RatelBSS"` |
| Rotate: add a new key, keep the old one for the overlap | `python -m ratel_link.admin_cli api-key rotate --id bss-app` |
| End one key now | `python -m ratel_link.admin_cli api-key revoke --id bss-app --generation 1` |
| Stop a whole system | `python -m ratel_link.admin_cli api-key disable --id bss-app` |
| Show systems and key lifetimes (never keys) | `python -m ratel_link.admin_cli api-key list` |
| Log keys close to expiry | `python -m ratel_link.admin_cli api-key check-expiry` |
| Rename the data APN to `ratelplus.net` (once; dry run unless `--apply`) | `python -m ratel_link.admin_cli rename-data-apn` (see below) |
| Make a line a router line, or not (ADR 0019) | `python -m ratel_link.admin_cli router-mode --imsi <imsi> on` (or `off`, see below) |

Calling systems today: `bss-app` (RatelBSS) and `meter-agent` (the RatelMeter agent).

- **Creating and rotating print the key once, on stdout.** It cannot be shown again. Put it
  straight into the caller's owner-only environment file on the caller's host
  (`RATEL_LINK_API_KEY` for RatelBSS, `METER_AGENT_RATEL_LINK_API_KEY` for the agent). Do not copy
  it through a ticket, chat or email, and do not capture it in shell history that leaves the host.
- **Rotation procedure (every 90 days, before `api_key.expiring` turns into expiry):**
  1. `api-key rotate --id <id>`. The new key prints once. The old key keeps working for the
     overlap (default 7 days) and then stops.
  2. Put the new key in the caller's environment file and restart or reload the caller.
  3. Check the caller works. In the log, `auth.rejected` for that `api_key_id` should not appear.
  4. Optionally `api-key revoke --id <id> --generation <old>` to end the old key at once.
  No contract or code change is needed. At most two keys of a system are valid at the same time.
- **Expiry checks:** the service logs `api_key.expiring` at every start, and the systemd timer
  `ratel-link-check-expiry.timer` runs `check-expiry` once a day. Read the warnings with
  `journalctl -u ratel-link-check-expiry -p warning`, and confirm the timer is scheduled with
  `systemctl list-timers ratel-link-check-expiry.timer`. A failed run (MongoDB down) shows in
  `systemctl status ratel-link-check-expiry`. TODO(RatelOps): turn the warning into an alert.
- A disabled system cannot be re-enabled with the CLI. Create a new system id, or ask for an
  `enable` command. Systems and keys are never deleted.
- Run administration commands one at a time. Two people changing the same system at once can undo
  each other.

## Common failures

| Symptom | Likely cause | What to do |
| ------- | ------------ | ---------- |
| Service will not start: `key file ... does not exist` | `RATEL_LINK_KEY_FILE` wrong, or the file is gone | Restore the file from the offline backup. Do not generate a new one: it cannot read existing records. |
| `... is accessible to group or others` | Permissions loosened | `chmod 600` it. Then ask how it happened. |
| `... is not owned by the user running RatelLink` | File created as root or another user | Fix the owner to the service user. |
| `... must contain base64 of exactly 32 bytes` | The file was edited or truncated | Restore from backup. |
| `RATEL_LINK_KEY_FILE is not set` | Environment file missing the variable | Set it and restart. |
| A caller gets 401 | Check the log for `auth.rejected` and its `reason` | `expired`: rotate. `revoked` or `disabled`: expected until a new key is issued. `bad_secret` or `unknown_id`: the caller has the wrong key. `malformed_token`: the caller is not sending the full `rlk_...` key, or a wrong header. |
| `startup.indexes.missing` | `init-db` never ran | Run it. It also creates the `ip_allocation` indexes. |
| Callers get 503 `unavailable` on `POST /v1/sims` | No usable encryption key (the key file is missing or was never configured) | Fix the key file as above. Nothing was stored. |
| Caller gets 409 `conflict` on `POST /v1/sims` | That IMSI already has different keys | Nothing was changed. Find out which keys are right with the SIM supplier before anyone tries again. |
| `/v1` returns 500 | MongoDB down, the `ratel_link` user cannot authenticate, or the user lacks a privilege | Check MongoDB and the `unhandled_error` line's `exc_type` (`OperationFailure` with code 13 means a missing privilege: compare the user's roles with `deploy/core-cp/mongo/ratel-link-roles.json`). `/readyz` returning 503 with `readiness.failed` `component` `store` confirms it. |
| `http.unhandled_error` with `exc_type` `DecryptionError` | The key file is not the one that encrypted the record, or a record was altered | Stop. Do not retry in a loop. Tell the project lead. |
| `a calling system with api_key_id ... already exists` | The system exists | Use `rotate`. |

## If a key is exposed

Do not paste the exposed value anywhere to "check" it. Say which kind it was and where it was seen.

- **An API key** (in a ticket, chat, log, screenshot, repository): tell the project lead, then
  `api-key rotate` for that system, move the caller to the new key, and `revoke` the exposed
  generation at once. A secret scan alert on an `rlk_` value means the same. A leaked key is
  rotated, not just deleted from where it was found.
- **The encryption key file** (copied, backed up with the database, visible to another user):
  tell the project lead immediately. Treat every stored Ki and OPc as exposed if a copy of
  `ratel_link` could also have been taken. There is no re-encryption tool yet, and no automatic
  replacement of SIM keys. The project lead decides, with the network team and the SIM supplier.
  Meanwhile do not generate a new file over the old one.
- **Ki or OPc** in a log, ticket or chat: treat it as a security incident for that SIM. Tell the
  project lead. The SIM's keys may have to be replaced with the supplier.
- **A database backup that contains `open5gs` and left core-cp unencrypted:** same as above. Open5GS
  keeps Ki and OPc in plaintext there.

## Recovery

1. MongoDB up and authenticated, bound to 127.0.0.1.
2. The key file present with the right owner and mode (restored from the offline backup if lost).
3. Start the service. Confirm no `key.provider.none`, `startup.indexes.missing` or
   `startup.checks.failed` lines.
4. `GET /healthz`, then `GET /readyz` (must be 200), then one authenticated call from a caller.
5. If keys expired while it was down, `api-key rotate` and redistribute.

## Renaming the data APN (once, ADR 0017)

The data APN is `ratelplus.net` from the release that carries ADR 0017. Subscribers written before
it still have `internet`. After installing that release on core-cp:

1. Dry run, as the service user with the service's own settings (counts only, changes nothing):
   `sudo systemd-run --pty --wait --collect -p User=ratellink -p EnvironmentFile=/etc/ratel-link/ratel-link.env -p WorkingDirectory=/opt/ratel-link/current -p Environment=PYTHONPATH=/opt/ratel-link/current/services /opt/ratel-link/current/venv/bin/python -m ratel_link.admin_cli rename-data-apn`
2. Change the phones still set to APN `internet` to `ratelplus.net` (type `default,supl`).
3. Run it again with `--apply`. It prints how many subscribers and line records it renamed.
4. Each phone picks it up at its next attach (airplane mode off and on). The MME log must show
   `APN[ratelplus.net]` for it and no `Invalid APN`.

Running it again finds nothing and changes nothing. Do not roll RatelLink back to an older release
after step 3 without renaming back first (ADR 0017, Consequences).

## Router lines (ADR 0019)

For fixed wireless routers (desk phones with WiFi) whose WiFi gets no internet while the MME logs
`APN duplicated [ratelplus.net]` for the line. Needs `RATEL_LINK_ATTACH_POOL` set (and
`ratel-attach.nft` loaded on core-up first, see deploy/core-up/README.md) and the indexes of
`attach_ip_allocation` (`admin_cli init-db`, safe to run again).

1. `sudo systemd-run --pty --wait --collect -p User=ratellink -p EnvironmentFile=/etc/ratel-link/ratel-link.env -p WorkingDirectory=/opt/ratel-link/current -p Environment=PYTHONPATH=/opt/ratel-link/current/services /opt/ratel-link/current/venv/bin/python -m ratel_link.admin_cli router-mode --imsi <imsi> on`
2. Power-cycle the phone. The SMF log shows `APN[attach]` with an address in the attach pool, then
   `APN[ratelplus.net]` with the line's own address, and no more `APN duplicated`.
3. Browse on the phone's WiFi: traffic on `ogstun` uses the line's own address. The counters of
   `inet ratel_attach` on core-up stay at 0.

Undo: the same command with `off`, then power-cycle the phone. Only for router devices: an ordinary
handset on a router line has no internet.

## Proving a line works (the gate)

Creating a real line through the API, attaching a phone to it, and recording the result:
[ratel-link-lab-acceptance.md](ratel-link-lab-acceptance.md).

## Rollback

Point `/opt/ratel-link/current` at the previous release and restart (exact commands in
`deploy/core-cp/README.md`). A code rollback does not change stored data. Note that stored records
are encrypted: an older version without the encryption code cannot read them.

## Escalation

TODO: network-team contact and the project lead. Security exposures go to the project lead first.
