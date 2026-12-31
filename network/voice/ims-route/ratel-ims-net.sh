#!/bin/sh
# Keeps the voice VM's way back to the phones. Installed as /usr/local/sbin/ratel-ims-net and run by
# ratel-ims-net.service at boot and every 30 seconds (ratel-ims-net.timer). See README.md here.
#
# The phones reach the voice containers from their IMS addresses (IMS_POOL), and the answers must go
# back through core-up (CORE_UP), not the default gateway. Until 2026-12-19 that route was added once
# at boot and nothing put it back: that evening it was gone, every answer to a phone's registration
# went to the gateway, and no phone could call or text until someone found it.
#
# Each run checks two things and repairs what is missing. A repair is logged as a warning, so the
# journal shows when something removed them. A run that finds both in place prints nothing.
#   1. the route IMS_POOL via CORE_UP;
#   2. (when IMS_BRIDGE_NET and WAN_IF are set) the rule that hides the voice containers' addresses
#      toward everything except the phones, as the boot unit did before.
#
# Settings come from the environment (the unit loads /etc/ratel-ims-net.env). Exit 0: both in place.
# 1: a repair failed. 2: the settings are missing or not addresses.
set -eu

fail() { echo "<3>ratel-ims-net: $1" >&2; exit "${2:-1}"; }

IMS_POOL="${IMS_POOL:-}"
CORE_UP="${CORE_UP:-}"
IMS_BRIDGE_NET="${IMS_BRIDGE_NET:-}"
WAN_IF="${WAN_IF:-}"

cidr='^[0-9]{1,3}(\.[0-9]{1,3}){3}/[0-9]{1,2}$'
addr='^[0-9]{1,3}(\.[0-9]{1,3}){3}$'
printf '%s' "$IMS_POOL" | grep -Eq "$cidr" || fail "IMS_POOL must be a network like 10.46.0.0/16" 2
printf '%s' "$CORE_UP" | grep -Eq "$addr" || fail "CORE_UP must be core-up's IPv4 address" 2

route_ok() {
	# "show exact" prints only this network's own route; the space after the address keeps
	# 192.0.2.4 from matching 192.0.2.43.
	ip -4 route show exact "$IMS_POOL" | grep -Fq "via $CORE_UP "
}

if ! route_ok; then
	ip -4 route replace "$IMS_POOL" via "$CORE_UP" || fail "could not set the route to $IMS_POOL"
	route_ok || fail "the route to $IMS_POOL is still not via core-up after setting it"
	echo "<4>ratel-ims-net: the route to $IMS_POOL was missing or wrong and was put back"
fi

if [ -n "$IMS_BRIDGE_NET" ] || [ -n "$WAN_IF" ]; then
	printf '%s' "$IMS_BRIDGE_NET" | grep -Eq "$cidr" || fail "IMS_BRIDGE_NET must be a network" 2
	printf '%s' "$WAN_IF" | grep -Eq '^[A-Za-z0-9_.-]{1,15}$' || fail "WAN_IF must be an interface name" 2
	# Looked up by its parts, not with "iptables -C": if -C ever failed to recognise the rule, a
	# check-then-add every 30 seconds would stack a new copy each time.
	if ! iptables -w 5 -t nat -S POSTROUTING | grep -F -- "-s $IMS_BRIDGE_NET" | grep -Fq -- "-j MASQUERADE"; then
		iptables -w 5 -t nat -A POSTROUTING -s "$IMS_BRIDGE_NET" -o "$WAN_IF" ! -d "$IMS_POOL" -j MASQUERADE ||
			fail "could not add the address-hiding rule for $IMS_BRIDGE_NET"
		echo "<4>ratel-ims-net: the address-hiding rule for $IMS_BRIDGE_NET was missing and was put back"
	fi
fi
