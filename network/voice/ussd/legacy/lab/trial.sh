#!/bin/bash
# Only inside a NEW, disconnected user + network namespace on server two.
set -euo pipefail
umask 077
ulimit -c 0
[[ $PWD == /tmp/ratel-legacy555.???????? ]]
[[ $(readlink /proc/self/ns/net) != "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show |wc -l) == 1 && -z $(ip route) && -e /sys/class/net/lo ]]
unset DATABASE_URL RATEL_TEST_POSTGRES_URI RATEL_TEST_MONGO_URI
if [[ $(id -u) == 0 ]]; then ip link set lo up; fi
test -z "$(ip route show default)"
test -z "$(ip -6 route show default)"
export HOME="$PWD" TMPDIR="$PWD" PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$PWD/network/voice/ussd"
msc="$PWD/build/msc"
python=$(command -v python3.12 || echo /opt/python-3.12/bin/python3.12)
root="$PWD"
lab="$PYTHONPATH/legacy/lab"
dir=$(mktemp -d "$PWD/trial.XXXXXXXX")
cd "$dir"
if [[ ${1:-} == billing ]]; then
    test "$(id -u)" != 0
    export PATH="/usr/lib/postgresql/16/bin:$PATH" RATEL_ENV=test
    export PYTHONPATH="$PYTHONPATH:$root/services:$root"
    python="$root/env/bin/python"
    initdb -D "$dir/pg" -A peer --auth-host=reject --no-locale -E UTF8 >init.log
    pg_ctl -D "$dir/pg" -l "$dir/pg.log" -o "-k $dir -c listen_addresses='' -c dynamic_shared_memory_type=mmap -p 56483" -w start
    trap 'pg_ctl -D "$dir/pg" -w -m fast stop' EXIT
    export DATABASE_URL="postgresql+psycopg:///postgres?host=$dir&port=56483"
    openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=127.0.0.1 \
        -addext subjectAltName=IP:127.0.0.1 -keyout trial.key -out trial.crt 2>/dev/null
    export SSL_CERT_FILE="$dir/trial.crt"
    (cd "$root" && "$python" -m alembic -c services/app/alembic.ini upgrade head) >migrate.log 2>&1
    if [[ -x "$root/pgbuild/build/msc-pg" ]]; then
        # Optional lab-only bundle when the billing VM has no Osmocom packages.
        export PATH="$root/bin555/usr/bin:$PATH"
        export LD_LIBRARY_PATH="$root/bin555"
        ln -s "$root/bin555/usr/lib/x86_64-linux-gnu/dbd" dbd
        msc="$root/pgbuild/build/msc-pg"
    fi
fi
echo "New SGs lab isolated with loopback only"
: > stp.cfg
cat >hlr.cfg <<'END'
hlr
 subscriber-create-on-demand no-msisdn cs+ps
END
secret=$(python3 -c 'import secrets;print(secrets.token_hex(4))')
cat >msc.cfg <<END
network
 network country code 999
 mobile network code 70
 short name Lab
 long name Lab
msc
 mgw remote-ip 127.0.0.1
sgs
 local-ip 127.0.0.1
 local-port 29118
 vlr-name vlr.lab
smpp
 local-tcp-ip 127.0.0.1 2775
 policy closed
 esme ratel555
  password $secret
  deliver-src-imsi
END
pids=()
cleanup() {
  for p in "${pids[@]}";do kill "$p" 2>/dev/null || true; done
  wait || true
  if [[ -d pg ]]; then pg_ctl -D "$dir/pg" -w -m fast stop; fi
}
trap cleanup EXIT
osmo-stp -c stp.cfg >stp.log 2>&1 & pids+=($!)
osmo-hlr -c hlr.cfg -l hlr.db >hlr.log 2>&1 & pids+=($!)
sleep 1
"$msc" -c msc.cfg -l sms.db >msc.log 2>&1 & pids+=($!)
sleep 2
for p in "${pids[@]}";do kill -0 "$p"; done
SMPP_PASSWORD="$secret" "$python" -Bu "$lab/radio.py"
