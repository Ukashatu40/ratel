#!/bin/bash
# Two processes and one network namespace. No dependence on the call media relay.
set -euo pipefail
cd "$(dirname "$0")"
test "$(id -u)" != 0
test -z "${CALL_CHARGING_FROM+x}"
sha256sum --quiet -c en/SHA256SUMS
case "${1:-}" in
 --ims)
    test "${RATEL_VOICE_MODE:-}" = failure-only
    core=172.22.0.43
    other=127.0.0.1
    ;;
 --isolated-trial)
    test "$(ls /sys/class/net)" = lo
    core=127.0.0.5
    other=127.0.0.6
    ;;
 *) exit 2 ;;
esac
rtpengine --config-file=none --codecs > /tmp/capabilities 2>&1
grep -Eq '^[ ]*AMR: fully supported' /tmp/capabilities
grep -Eq '^[ ]*AMR-WB: fully supported' /tmp/capabilities
rtpengine --config-file=none --foreground --log-stderr --table=-1 --log-level=4 \
  --num-threads=2 --interface="core/$core" --interface="trunk/$other" \
  --listen-ng=127.0.0.1:2225 --port-min=41000 --port-max=41499 \
  --timeout=20 --silent-timeout=20 --offer-timeout=12 --delete-delay=0 \
  --pidfile=/tmp/ann-rtp.pid &
relay=$!
server=''
finish() {
    if test -n "$server"; then kill -TERM "$server" 2>/dev/null || true; fi
    kill -TERM "$relay" 2>/dev/null || true
    wait || true
}
trap finish EXIT
trap 'exit 0' TERM INT
for i in {1..50}; do
    if python3 -B health.py --relay-only 2>/dev/null; then break; fi
    sleep .1
done
python3 -B health.py --relay-only
python3 -Bu server.py "$1" &
server=$!
wait -n "$relay" "$server"
exit 1
