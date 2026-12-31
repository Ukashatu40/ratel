#!/usr/bin/env bash
# Proves deploy/core-up/ratel-gate.nft and the gate agent in throwaway network namespaces (ADR 0016).
# Run as root on a Linux test machine with nft and python3, from a checkout, NEVER on core-up:
#   sudo PYTHON=.venv/bin/python deploy/core-up/ratel-gate-lab.sh
# It builds phone -> core (ogstun) -> net, loads ratel-meter.nft and ratel-gate.nft in "core",
# applies a block with the real agent code, and checks what passes. Documentation addresses only.
# Everything it creates is removed on exit. Expected: every line ends as its label says.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
PY=${PYTHON:-python3}
case "$PY" in /*) ;; *) PY="$ROOT/$PY" ;; esac
WORK=$(mktemp -d)
cleanup() {
  for n in gl-phone gl-core gl-net; do ip netns del "$n" 2>/dev/null || true; done
  jobs -p | xargs -r kill 2>/dev/null || true
  rm -rf "$WORK"
}
trap cleanup EXIT
for n in gl-phone gl-core gl-net; do ip netns add "$n"; ip -n "$n" link set lo up; done
ip link add p0 netns gl-phone type veth peer name ogstun netns gl-core
ip link add ext netns gl-core type veth peer name eth0 netns gl-net
ip -n gl-phone addr add 10.45.0.5/16 dev p0
ip -n gl-phone addr add 10.45.0.6/16 dev p0
ip -n gl-phone link set p0 up
ip -n gl-phone route add default via 10.45.0.1
ip -n gl-core addr add 10.45.0.1/16 dev ogstun
ip -n gl-core link set ogstun up
ip -n gl-core addr add 198.51.100.1/24 dev ext
ip -n gl-core link set ext up
ip netns exec gl-core sysctl -qw net.ipv4.ip_forward=1
for a in 2 3 4; do ip -n gl-net addr add "198.51.100.$a/24" dev eth0; done
ip -n gl-net link set eth0 up
ip -n gl-net route add default via 198.51.100.1

# In "net": a web server on .2:80 and .2:443, the RatelPay host on .3:443, DNS on .4:53 (UDP).
cat > "$WORK/servers.py" <<'PY'
import socket, threading
def tcp(host, port):
    s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((host, port)); s.listen()
    while True:
        c, _ = s.accept(); c.sendall(b"ok"); c.close()
def udp(host, port):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((host, port))
    while True:
        _, a = s.recvfrom(512); s.sendto(b"ok", a)
for f, h, p in ((tcp, "198.51.100.2", 80), (tcp, "198.51.100.2", 443),
                (tcp, "198.51.100.3", 443), (udp, "198.51.100.4", 53)):
    threading.Thread(target=f, args=(h, p), daemon=True).start()
threading.Event().wait()
PY
cat > "$WORK/try.py" <<'PY'
import socket, sys
src, kind, host, port = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
try:
    if kind == "tcp":
        s = socket.socket(); s.settimeout(1.5); s.bind((src, 0)); s.connect((host, port))
    else:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(1.5); s.bind((src, 0))
        s.sendto(b"q", (host, port))
    ok = s.recv(2) == b"ok"
except OSError:
    ok = False
print("passes" if ok else "dropped")
PY
cat > "$WORK/apply.py" <<'PY'
import sys
from meter_agent.gate import DataBlocks, GateAgent, GateConfig, NftablesGateApplier
class Blocks:
    def fetch(self): return DataBlocks("lab", ("621000000000005",))
class Book:
    def refresh(self): return True
    def addresses(self): return {"10.45.0.5": "621000000000005", "10.45.0.6": "621000000000006"}
agent = GateAgent(Blocks(), Book(), NftablesGateApplier(), GateConfig(sys.argv[1], ("198.51.100.3",)))
agent.run_once()
print("blocked now:", agent.applied)
PY
ip netns exec gl-net python3 "$WORK/servers.py" &
sleep 1
check() {
  local args
  read -r -a args <<< "$2"
  printf '%-46s %s\n' "$1" "$(ip netns exec gl-phone python3 "$WORK/try.py" "${args[@]}")"
}
counted() {
  ip netns exec gl-core nft -j list set inet ratel_meter up | python3 -c '
import json, sys
total = 0
for x in json.load(sys.stdin)["nftables"]:
    for e in x.get("set", {}).get("elem", []):
        el = e.get("elem", {}) if isinstance(e, dict) else {}
        if el.get("val") == "10.45.0.5":
            total = el.get("counter", {}).get("bytes", 0)
print(total)'
}
agent() { ip netns exec gl-core env PYTHONPATH="$ROOT/services" "$PY" "$WORK/apply.py" "$1"; }

ip netns exec gl-core nft -f "$ROOT/deploy/core-up/ratel-meter.nft"
ip netns exec gl-core nft -f "$ROOT/deploy/core-up/ratel-gate.nft"
check "nothing blocked: .5 to web :80 passes" "10.45.0.5 tcp 198.51.100.2 80"
agent enforce
before=$(counted)
check "blocked .5 to web :80 is dropped" "10.45.0.5 tcp 198.51.100.2 80"
check "blocked .5 to another host :443 is dropped" "10.45.0.5 tcp 198.51.100.2 443"
after=$(counted)
check "blocked .5 to RatelPay :443 passes" "10.45.0.5 tcp 198.51.100.3 443"
check "blocked .5 to DNS (UDP 53) passes" "10.45.0.5 udp 198.51.100.4 53"
check "not blocked .6 to web :80 passes" "10.45.0.6 tcp 198.51.100.2 80"
if [ "$before" = "$after" ]; then echo "dropped packets were not counted by ratel_meter: yes"
else echo "dropped packets were not counted by ratel_meter: NO ($before then $after)"; fi
agent report
check "report mode: .5 to web :80 passes" "10.45.0.5 tcp 198.51.100.2 80"
