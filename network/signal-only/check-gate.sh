#!/bin/bash
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
case "${1:-lab}" in
  lab)
    test -z "$(ip route show default)"
    test -z "$(ip -6 route show default)" ;;
  installed)
    test "$(id -u)" = 0
    cd /opt/ratel-signal/v1
    sha256sum --check --strict --quiet release.sha256
    if ! nft list table inet ratel_pending >/dev/null 2>&1; then
      nft -f gate.nft
    fi ;;
  *) exit 64 ;;
esac
nft -j list table inet ratel_pending | python3 -I -B -c '
import sys,json
items=json.load(sys.stdin)["nftables"]
hooks={r["chain"]["name"]:r["chain"]["hook"] for r in items if "chain" in r and r["chain"]["prio"]==-60}
found=[]
for item in items:
 if "rule" not in item: continue
 rule=item["rule"]
 match,counter,action=rule["expr"]
 if "drop" not in action or "counter" not in counter: raise SystemExit(1)
 m=match["match"]
 if m["right"]=={"range":["10.45.64.0","10.45.111.255"]} and m["op"]=="==" and m["left"]["payload"]["protocol"]=="ip":
  found.append((hooks[rule["chain"]],m["left"]["payload"]["field"]))
if sorted(found)!=sorted([("input","saddr"),("output","daddr"),("forward","saddr"),("forward","daddr")]):raise SystemExit(1)'
