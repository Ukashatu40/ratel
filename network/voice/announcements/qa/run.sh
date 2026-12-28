#!/bin/bash
# Only run in an unprivileged private trial folder on server two.
set -euo pipefail
umask 077
test "$(hostname -s)" = voice
test "$(id -un)" = ratel
test "$(cut -d' ' -f3 <<<"$SSH_CONNECTION")" = "${RATEL_QA_VOICE_IP:?expected second-server address}"
[[ "$PWD" =~ ^/tmp/ratel-ann-[A-Za-z0-9]{8}/t[0-9]+$ ]]
test "$(stat -c %u .)" = "$(id -u)"
test -z "$(find . ../lib -type l -print -quit)"
sha256sum --quiet -c en/SHA256SUMS
manifest="$PWD/qa/codecs.sha256"
(cd ../lib && sha256sum --quiet -c "$manifest" && test "$(find . -maxdepth 1 -name '*.deb' | wc -l)" = 5)
echo '14202a1446384bb1b62ac9fc1f17b26ba04280054bd1665b790f62c8aada93c3  kamailio_trunk.cfg' | sha256sum -c -
D=(sudo -n docker)
uid="$(id -u):$(id -g)"
rtp=$("${D[@]}" image inspect --format '{{.Id}}' docker_rtpengine)
kam=$("${D[@]}" image inspect --format '{{.Id}}' docker_kamailio)
[[ "$rtp" == sha256:34b286c960ce* && "$kam" == sha256:efc9df818c23* ]]
name=annlab-$(basename "$(dirname "$PWD")")-$(basename "$PWD")
opt=(--pull=never --user "$uid" --label "annlab=$name" --cap-drop ALL --security-opt no-new-privileges --read-only --memory=384m --pids-limit=96 --cpus=1.5 --tmpfs /tmp:rw,exec,nosuid,nodev,size=100m --tmpfs /run:rw,nosuid,nodev,mode=1777,size=12m -v "$PWD:/qa:ro" -v "$PWD:/mnt/scscf:ro" --entrypoint /bin/sh)
media='' sip=''
doneqa(){
 code=$?
 set +e
 for id in "$sip" "$media"; do
  [[ "$id" =~ ^[a-f0-9]{64}$ ]] || continue
  if [[ "$("${D[@]}" inspect --format '{{index .Config.Labels "annlab"}}' "$id")" == "$name" ]]; then
   if (( code ));then "${D[@]}" logs --tail 4 "$id" 2>&1|cut -c1-190; fi
   "${D[@]}" rm -f "$id" >/dev/null
  fi
 done
 test -z "$("${D[@]}" ps -aq --filter "label=annlab=$name")" && echo 'QA containers removed' || exit 1
 exit "$code"
}
trap doneqa EXIT
media=$("${D[@]}" run -d --name "$name-rtp" "${opt[@]}" --network none -v "$(dirname "$PWD")/lib:/pkg:ro" -e LD_LIBRARY_PATH=/tmp/ext/usr/lib/x86_64-linux-gnu "$rtp" -ec '
for deb in /pkg/*.deb; do dpkg-deb -x "$deb" /tmp/ext; done
test "$(ls /sys/class/net)" = lo
rtpengine --config-file=none --codecs 2>&1 | grep -E "AMR(-WB)?: fully supported" | tee /tmp/codecs
test "$(wc -l </tmp/codecs)" -eq 2
exec timeout -k 3s 160s rtpengine --config-file=none --foreground --log-stderr --table=-1 --log-level=5 --num-threads=2 --interface=core/127.0.0.3 --interface=trunk/127.0.0.2 --listen-ng=127.0.0.1:2224 --port-min=40000 --port-max=40499 --pidfile=/tmp/rtp.pid')
for i in {1..32}; do
 "${D[@]}" exec "$media" test -f /tmp/rtp.pid && break
 sleep .25
done
"${D[@]}" exec "$media" test -f /tmp/rtp.pid
test "$("${D[@]}" inspect --format '{{.HostConfig.NetworkMode}}' "$media")" = none
# Boot the supervised pair, verify health, stop it before the synthetic calls.
"${D[@]}" exec "$media" bash -ec '
python3 -B /qa/qa/profile.py
if CALL_CHARGING_FROM=forbidden bash /qa/start.sh --isolated-trial; then exit 1; fi
bash /qa/start.sh --isolated-trial >/tmp/boot.log 2>&1 &
svc=$!
for i in {1..70}; do
 if python3 -B /qa/health.py --isolated-trial 2>/dev/null; then break; fi
 kill -0 "$svc" 2>/dev/null || { tail -12 /tmp/boot.log; exit 1; }
 sleep .12
done
python3 -B /qa/health.py --isolated-trial || { tail -12 /tmp/boot.log; exit 1; }
kill -TERM "$svc"
wait "$svc"
if python3 -B /qa/health.py --relay-only 2>/dev/null; then exit 1; fi
echo "PASS unprivileged service startup, charging refusal, readiness and shutdown"
'
sip=$("${D[@]}" run -d --name "$name-sip" "${opt[@]}" --network "container:$media" -e DOCKER_HOST_IP=127.0.0.2 -e TRUNK_IMS_IP=127.0.0.3 -e SCSCF_IP=127.0.0.20 -e ICSCF_IP=127.0.0.19 -e TRUNK_CARRIER_SIP_A=127.0.0.50 -e TRUNK_CARRIER_SIP_B=127.0.0.51 -e TRUNK_POLICY_URL=http://127.0.0.1:8090/v1/pay/calls/interconnect -e TRUNK_CFG_DIR=/tmp/kt -e TRUNK_DB_DIR=/tmp/db -e TRUNK_CFG_SRC=/qa/kamailio_trunk.cfg "$kam" -ec 'test "$(ls /sys/class/net)" = lo; exec timeout -k 3s 155s sh /qa/trunk_init.sh')
for i in {1..30};do
 "${D[@]}" exec "$sip" test -S /run/kamailio_trunk_ctl && break
 sleep .25
done
"${D[@]}" exec "$sip" test -S /run/kamailio_trunk_ctl
"${D[@]}" exec "$sip" sh -ec '
echo "1 sip:127.0.0.3:5070 0 0" >/tmp/dispatcher.list
python3 -B /qa/qa/render.py >/tmp/front.cfg
mkdir /tmp/config
cp /qa/kamailio_scscf.cfg /tmp/config/
sed -e "s/SCSCF_IP/127.0.0.20/g" -e "s/IMS_SLASH_DOMAIN/ims.example.test/g" -e "s/IMS_DOMAIN/ims.example.test/g" -e "s/MYSQL_IP/127.0.0.9/g" -e "s/REGISTRATION_EXPIRES_ENV/3600/g" /qa/scscf.cfg >/tmp/config/scscf.cfg
cd /tmp/config
kamailio -c -f /tmp/config/kamailio_scscf.cfg >/tmp/parse.log 2>&1 || { tail -20 /tmp/parse.log; exit 1; }
echo "PASS complete S-CSCF configuration parses with announcement hooks"
'
"${D[@]}" exec -d "$sip" sh -ec 'exec timeout 145s kamailio -DD -E -f /tmp/front.cfg -P /tmp/ann.pid >/tmp/front.log 2>&1'
for i in {1..25}; do
 "${D[@]}" exec "$sip" test -S /run/ann_ctl && break
 sleep .2
done
"${D[@]}" exec "$sip" test -S /run/ann_ctl || { "${D[@]}" exec "$sip" tail -28 /tmp/front.log; exit 1; }
"${D[@]}" exec -d "$media" sh -ec 'exec timeout 145s rtpengine --config-file=none --foreground --log-stderr --table=-1 --log-level=5 --num-threads=2 --interface=core/127.0.0.5 --interface=trunk/127.0.0.6 --listen-ng=127.0.0.1:2225 --port-min=41000 --port-max=41499 --pidfile=/tmp/ann-rtp.pid > /tmp/ann-rtp.log 2>&1'
for i in {1..24};do
 "${D[@]}" exec "$media" test -f /tmp/ann-rtp.pid && break
 sleep .2
done
"${D[@]}" exec "$media" test -f /tmp/ann-rtp.pid || { "${D[@]}" exec "$media" tail -15 /tmp/ann-rtp.log; exit 1; }
rpc(){ "${D[@]}" exec "$sip" kamcmd -s unix:/run/ann_ctl "$@"; }
test "$(rpc cfg.get system ratel_announcements)" = 0
rpc cfg.set_now_int system ratel_announcements 1
test "$(rpc cfg.get system ratel_announcements)" = 1
echo "PASS activation without a second restart"
echo "Isolated gateway + media ready; user $uid; no external interface"
if ! "${D[@]}" exec "$media" timeout 123s python3 -Bu /qa/qa/test_voice.py; then
 "${D[@]}" exec "$sip" tail -18 /tmp/front.log
 "${D[@]}" exec "$media" tail -14 /tmp/ann-rtp.log
 exit 1
fi
rpc cfg.set_now_int system ratel_announcements 0
test "$(rpc cfg.get system ratel_announcements)" = 0
echo "PASS runtime kill switch"
if "${D[@]}" exec "$media" test -f /tmp/decoded.wav; then
 "${D[@]}" exec "$media" cat /tmp/decoded.wav > decoded.wav
 sha256sum decoded.wav
fi
