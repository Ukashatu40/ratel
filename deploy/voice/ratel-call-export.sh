#!/usr/bin/env bash
# Prints the S-CSCF's new call rows for RatelMeter's call agent. Install as /usr/local/sbin/ratel-call-export
# (root-owned, mode 0755). The agent runs it as root through ONE sudo rule (sudoers-ratel-meter.example).
#
#   ratel-call-export --after-acc N --after-missed N --settle S
#
# Prints tab-separated rows, oldest first, at most 5,000 from each table:
#   table  id  method  sip_code  callid  from_tag  from_user  to_user  time_epoch_utc  start_ts  [route]
# `route` (which carrier, network/voice/call-route) is printed as an eleventh field once the file
# /etc/ratel-meter/call-export-with-route exists. Create that file only when both are true: the two
# tables have the `route` column, and the agent is one that reads eleven fields. An agent from
# before the route reads ten and skips every other line; a missing column fails the query. Both are
# loud and lose nothing, and removing the file puts it back as it was.
# `acc` rows are answered INVITEs and BYEs; `missed` rows are INVITEs that failed (docs/call-record-agreement.md).
# Only rows at least S seconds old are printed, so the rows of one call arrive together.
#
# The arguments are three whole numbers and nothing else: nothing the agent says can reach the SQL as anything
# but a number. The database is the voice VM's MySQL container, reached with `docker exec` (root, no password,
# nothing published outside the VM). The rows are personal data: this script prints them to the agent only.
set -euo pipefail
umask 077

usage() { echo "usage: ratel-call-export --after-acc N --after-missed N --settle S" >&2; exit 2; }
[ "$#" -eq 6 ] || usage
[ "$1" = "--after-acc" ] && [ "$3" = "--after-missed" ] && [ "$5" = "--settle" ] || usage
for value in "$2" "$4" "$6"; do
  [[ "$value" =~ ^[0-9]{1,12}$ ]] || usage
done
acc="$2"; missed="$4"; settle="$6"

columns="id, method, sip_code, callid, from_tag, from_user, to_user, UNIX_TIMESTAMP(time), start_ts"
if [ -e "${RATEL_CALL_EXPORT_ROUTE_SWITCH:-/etc/ratel-meter/call-export-with-route}" ]; then
  columns="$columns, route"
fi
exec docker exec mysql mysql -uroot -N -B scscf -e "
SELECT 'acc', $columns FROM acc
  WHERE id > $acc AND time <= NOW() - INTERVAL $settle SECOND ORDER BY id LIMIT 5000;
SELECT 'missed', $columns FROM missed_calls
  WHERE id > $missed AND time <= NOW() - INTERVAL $settle SECOND ORDER BY id LIMIT 5000;"
