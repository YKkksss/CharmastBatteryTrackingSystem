set -eu
umask 007

(
    previous=
    while kill -0 "$$" 2>/dev/null; do
        if [ -s /tmp/nginx.pid ]; then
            minute=$(date -u +%Y%m%d%H%M)
            marker=/run/pbdmps-visits/ready-$minute
            remaining=$(df -Pk /run/pbdmps-visits | awk 'NR == 2 { print $4 }')
            if [ "${remaining:-0}" -lt 8192 ]; then
                touch "/run/pbdmps-visits/loss-$minute" || true
            fi
            if [ "$minute" != "$previous" ]; then
                activation=/run/pbdmps-visits/activated-at
                if { [ -e "$activation" ] || touch "$activation"; } && { [ -e "$marker" ] || touch "$marker"; }; then
                    previous=$minute
                fi
                find /run/pbdmps-visits -maxdepth 1 -type f \( -name 'visits-*.jsonl' -o -name 'ready-*' -o -name 'loss-*' \) -mmin +59 -delete
            fi
        fi
        sleep 2
    done
) &

exec nginx -g 'daemon off;'
