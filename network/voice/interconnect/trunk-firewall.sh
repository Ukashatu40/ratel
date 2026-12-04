#!/bin/sh
# The trunk gateway's firewall on the voice VM (ADR 0018). Run on the voice VM as root:
#
#   sudo sh trunk-firewall.sh            show what would be loaded (nothing changes)
#   sudo sh trunk-firewall.sh --apply    write /etc/ratel-trunk.nft, load it, and load it at boot
#   sudo sh trunk-firewall.sh --remove   unload it and stop loading it at boot
#
# What it does, in its own table (inet ratel_trunk), next to ratel_guard and Docker's rules:
#   - SIP to the public address (udp 5060) only from the carrier's signalling addresses, dropped
#     silently from anyone else; SIP over TCP and TLS to the public address dropped;
#   - the trunk's IMS side (udp 5070) only from the ratel_ims bridge;
#   - the trunk rtpengine's audio ports on the public address stay open: rtpengine only forwards
#     on ports it has given to a call. Narrow them to the carrier's media addresses once those are
#     known from a real call (the c= line of its SDP).
# The addresses come from ~/docker_open5gs/.env (DOCKER_HOST_IP, TRUNK_CARRIER_SIP_A and _B,
# TRUNK_RTP_PORT_MIN and _MAX), so none is written in the repository.
set -eu

env_file="${TRUNK_ENV_FILE:-$HOME/docker_open5gs/.env}"
[ -r "$env_file" ] || env_file="$(getent passwd "${SUDO_USER:-ratel}" | cut -d: -f6)/docker_open5gs/.env"
get() { sed -n "s/^$1=//p" "$env_file" | tail -1 | tr -d '"'"'"; }
pub="$(get DOCKER_HOST_IP)"; a="$(get TRUNK_CARRIER_SIP_A)"; b="$(get TRUNK_CARRIER_SIP_B)"
pmin="$(get TRUNK_RTP_PORT_MIN)"; pmax="$(get TRUNK_RTP_PORT_MAX)"
pmin="${pmin:-40000}"; pmax="${pmax:-40999}"
for v in "$pub" "$a" "$b"; do
	printf '%s' "$v" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$' || { echo "not an IPv4 address in $env_file: '$v'" >&2; exit 1; }
done

rules="table inet ratel_trunk
delete table inet ratel_trunk
table inet ratel_trunk {
	set carrier_sip {
		type ipv4_addr
		elements = { $a, $b }
	}
	chain trunk_in {
		type filter hook input priority filter - 5; policy accept;
		iifname \"lo\" accept
		ip daddr $pub udp dport 5060 ip saddr @carrier_sip accept
		ip daddr $pub udp dport 5060 counter drop
		ip daddr $pub tcp dport { 5060, 5061 } counter drop
		iifname != \"br-ratel-ims\" udp dport 5070 counter drop
		ip daddr $pub udp dport $pmin-$pmax accept
	}
}"

case "${1:-}" in
"")
	printf '%s\n' "$rules"
	printf '%s\n' "$rules" | nft -c -f - && echo "(checked by nft; run again with --apply to load it)"
	;;
--apply)
	printf '%s\n' "$rules" > /etc/ratel-trunk.nft
	chmod 600 /etc/ratel-trunk.nft
	nft -c -f /etc/ratel-trunk.nft
	cat > /etc/systemd/system/ratel-trunk-nft.service <<'UNIT'
[Unit]
Description=Ratelplus trunk gateway firewall (ADR 0018)
Before=docker.service
After=nftables.service

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/sbin/nft -f /etc/ratel-trunk.nft
ExecStop=/usr/sbin/nft delete table inet ratel_trunk

[Install]
WantedBy=multi-user.target
UNIT
	systemctl daemon-reload
	systemctl enable --now ratel-trunk-nft.service
	systemctl restart ratel-trunk-nft.service
	nft list table inet ratel_trunk
	;;
--remove)
	systemctl disable --now ratel-trunk-nft.service 2>/dev/null || true
	nft delete table inet ratel_trunk 2>/dev/null || true
	echo "ratel_trunk removed (the file /etc/ratel-trunk.nft is kept)"
	;;
*)
	echo "usage: $0 [--apply|--remove]" >&2
	exit 2
	;;
esac
