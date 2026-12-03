#!/bin/sh
# Pin the exact Caddy address at startup and fail closed if it changes.
set -eu
resolve_caddy() {
    records=$(getent ahostsv4 caddy) || return 1
    printf '%s\n' "$records" | awk '
        $2 == "STREAM" { seen[$1] = 1 }
        END {
            for (addr in seen) {
                count++
                n = split(addr, octets, ".")
                if (n != 4) exit 1
                for (i = 1; i <= 4; i++) {
                    if (octets[i] !~ /^[0-9]+$/ || octets[i] + 0 > 255) exit 1
                }
                result = addr
            }
            if (count != 1) exit 1
            print result
        }'
}
trusted=$(resolve_caddy) || { echo 'Cannot pin a unique Caddy IPv4 address' >&2; exit 1; }
umask 077
mkdir -p /run/finanse-live
chmod 700 /run/finanse-live
printf 'set_real_ip_from %s;\n' "$trusted" > /run/finanse-live/caddy-realip.conf
printf '%s 1;\n' "$trusted" > /run/finanse-live/caddy-trusted.conf
nginx -t
nginx -g 'daemon off;' &
nginx_pid=$!
stop_nginx() {
    kill -TERM "$nginx_pid" 2>/dev/null || true
    wait "$nginx_pid" 2>/dev/null || true
}
trap 'stop_nginx; exit 0' TERM INT QUIT
while kill -0 "$nginx_pid" 2>/dev/null; do
    sleep 2 &
    wait $! || true
    current=$(resolve_caddy) || { echo 'Caddy DNS unavailable; stopping frontend' >&2; stop_nginx; exit 1; }
    if [ "$current" != "$trusted" ]; then
        echo 'Caddy address changed; stopping frontend for a safe restart' >&2
        stop_nginx
        exit 1
    fi
done
wait "$nginx_pid"
