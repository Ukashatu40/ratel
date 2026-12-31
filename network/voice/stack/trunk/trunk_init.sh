#!/bin/sh
# Starts the trunk gateway (ADR 0018): fills the placeholders in kamailio_trunk.cfg from the
# environment (~/docker_open5gs/.env through the compose file), checks the result, then runs it.
#
# Variables (env.example has them with placeholder values):
#   DOCKER_HOST_IP          the voice VM's public address; the carrier side listens here
#   TRUNK_IMS_IP            the host's address on the ratel_ims bridge (172.22.0.1)
#   SCSCF_IP, ICSCF_IP      the S-CSCF and I-CSCF on the bridge
#   TRUNK_CARRIER_SIP_A/B   the carrier's signalling addresses (the same one twice if it has one)
#   TRUNK_CARRIER_NAME_A/B  the name each address goes by on call records, such as ICN (letters
#                           and digits, up to 12). Unset: "A" and "B", so calls are never held up
#                           by a missing label.
#   TRUNK_POLICY_URL        authenticated voice-only HTTPS ingress on bss-app
#   RTPENGINE_TRUNK_NG      the trunk rtpengine's control address (default 127.0.0.1:2224)
#   TRUNK_DB_DIR            where topos keeps its db_text tables (default /var/lib/kamailio_trunk/dbtext)
set -eu

for v in DOCKER_HOST_IP TRUNK_IMS_IP SCSCF_IP ICSCF_IP TRUNK_CARRIER_SIP_A TRUNK_CARRIER_SIP_B; do
	val=""
	eval "val=\${$v:-}"
	if ! printf '%s' "$val" | grep -Eq '^[0-9]{1,3}(\.[0-9]{1,3}){3}$'; then
		echo "trunk_init: $v must be an IPv4 address" >&2
		exit 1
	fi
done

name_a="${TRUNK_CARRIER_NAME_A:-A}"
name_b="${TRUNK_CARRIER_NAME_B:-B}"
for val in "$name_a" "$name_b"; do
	if ! printf '%s' "$val" | grep -Eq '^[A-Za-z0-9]{1,12}$'; then
		echo "trunk_init: a carrier name must be 1 to 12 letters or digits" >&2
		exit 1
	fi
done

policy="${TRUNK_POLICY_URL:-}"
# No static fallback. Plain HTTP is permitted only for loopback fixtures.
if ! printf '%s' "$policy" | grep -Eq '^(https://[a-zA-Z0-9.-]+(:[0-9]{1,5})?|http://127[.]0[.]0[.]1:[0-9]{1,5})/v1/pay/calls/interconnect$' ||
   [ "$(printf '%s' "$policy" | wc -l)" -ne 0 ]; then
	echo "trunk_init: expected the interconnect policy URL" >&2
	exit 1
fi

ng="${RTPENGINE_TRUNK_NG:-127.0.0.1:2224}"
src="${TRUNK_CFG_SRC:-/mnt/trunk/kamailio_trunk.cfg}"
dst_dir="${TRUNK_CFG_DIR:-/etc/kamailio_trunk}"
mkdir -p "$dst_dir"

# topos keeps the stripped IMS headers in two db_text tables. Their definitions come with Kamailio.
db_dir="${TRUNK_DB_DIR:-/var/lib/kamailio_trunk/dbtext}"
mkdir -p "$db_dir"
schema=""
for d in /usr/local/share/kamailio/dbtext/kamailio /usr/share/kamailio/dbtext/kamailio; do
	if [ -f "$d/topos_d" ] && [ -f "$d/topos_t" ]; then schema="$d"; break; fi
done
if [ -z "$schema" ]; then
	echo "trunk_init: the db_text table definitions for topos were not found" >&2
	exit 1
fi
for t in topos_d topos_t version; do
	cp "$schema/$t" "$db_dir/$t"
done
# Many topos fields are legitimately empty (no To tag yet on a new call, and so on). The SQL tables
# default them to '', but db_text treats an empty value as null and refuses the row, which makes
# topos send the message unstripped. Allow empty text in both tables.
sed -i '1s/(string)/(string,null)/g' "$db_dir/topos_d" "$db_dir/topos_t"
sed -e "s#TRUNK_PUBLIC_IP#${DOCKER_HOST_IP}#g" \
	-e "s#TRUNK_IMS_IP#${TRUNK_IMS_IP}#g" \
	-e "s#SCSCF_IP#${SCSCF_IP}#g" \
	-e "s#ICSCF_IP#${ICSCF_IP}#g" \
	-e "s#CARRIER_SIP_A#${TRUNK_CARRIER_SIP_A}#g" \
	-e "s#CARRIER_SIP_B#${TRUNK_CARRIER_SIP_B}#g" \
	-e "s#CARRIER_NAME_A#${name_a}#g" \
	-e "s#CARRIER_NAME_B#${name_b}#g" \
	-e "s#TRUNK_POLICY_URL#${policy}#g" \
	-e "s#RTPENGINE_TRUNK_NG#${ng}#g" \
	-e "s#TRUNK_DB_DIR#${db_dir}#g" \
	"$src" > "$dst_dir/kamailio_trunk.cfg"

kamailio="$(command -v kamailio || echo /usr/local/sbin/kamailio)"
"$kamailio" -c -f "$dst_dir/kamailio_trunk.cfg"
exec "$kamailio" -DD -E -f "$dst_dir/kamailio_trunk.cfg"
