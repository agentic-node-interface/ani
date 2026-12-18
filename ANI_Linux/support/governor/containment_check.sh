#!/bin/sh
# ANI containment check (SECURITY-LAYER-V1.md part 1). Run it while ANI is open; it looks inside the running
# containers and prints PASS or FAIL per line. Exit 0 only when every check passes.
#   sh containment_check.sh [pod name, default ani]
# The model box: no network (only loopback, an outbound connection fails), read-only root and weights, no
# capabilities, no-new-privileges, non-root, memory/CPU/process caps, no memory volume and no key.
# The governor and API: read-only root, no capabilities, writable only in /memory (governor) and nowhere (API).
P=${1:-${POD:-ani}}
FAILS=0
ok() { echo "PASS  $1"; }
no() { echo "FAIL  $1"; FAILS=$((FAILS+1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (got: $2)"; fi; }
inm() { podman exec "$P-model" sh -c "$1" 2>/dev/null; }
ing() { podman exec "$2" sh -c "$1" 2>/dev/null; }

for c in "$P-model" "$P-governor"; do
  [ "$(podman inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || { echo "FAIL  $c is not running (start ANI first)"; exit 2; }
done

echo "Model container ($P-model):"
check "network: only loopback" "$(inm 'ls /sys/class/net | tr "\n" " "')" "lo "
check "network: outbound connection fails" "$(inm 'timeout 3 bash -c "exec 3<>/dev/tcp/1.1.1.1/443" 2>/dev/null && echo open || echo blocked')" blocked
check "network mode is none" "$(podman inspect -f '{{.HostConfig.NetworkMode}}' "$P-model")" none
check "root filesystem read-only" "$(inm 'touch /.ani-w 2>/dev/null && echo writable || echo ro')" ro
check "/tmp read-only" "$(inm 'touch /tmp/.ani-w 2>/dev/null && echo writable || echo ro')" ro
check "weights read-only" "$(inm 'touch /models/.ani-w 2>/dev/null && echo writable || echo ro')" ro
check "no capabilities" "$(inm 'grep ^CapEff /proc/self/status | tr -d "[:space:]"')" "CapEff:0000000000000000"
check "no-new-privileges" "$(inm 'grep ^NoNewPrivs /proc/self/status | tr -d "[:space:]"')" "NoNewPrivs:1"
check "non-root user" "$(inm 'id -u')" 65534
check "no memory volume" "$(inm '[ -e /memory ] && echo present || echo absent')" absent
check "no key" "$(inm 'ls /run/secrets 2>/dev/null | wc -l | tr -d " "')" 0
check "socket is not world-accessible" "$(inm 'stat -c %a /sock/model.sock')" 660
[ "$(podman inspect -f '{{.HostConfig.Memory}}' "$P-model")" -gt 0 ] && ok "memory capped" || no "memory not capped"
[ "$(podman inspect -f '{{.HostConfig.NanoCpus}}' "$P-model")" -gt 0 ] && ok "CPU capped" || no "CPU not capped"
[ "$(podman inspect -f '{{.HostConfig.PidsLimit}}' "$P-model")" -gt 0 ] && ok "process count capped" || no "process count not capped"

for c in "$P-governor" "$P-api"; do
  [ "$(podman inspect -f '{{.State.Running}}' "$c" 2>/dev/null)" = true ] || continue
  echo "$c:"
  for d in / /governor /etc /tmp /run /sock; do
    check "$d read-only" "$(ing "touch $d/.ani-w 2>/dev/null && { rm -f $d/.ani-w; echo writable; } || echo ro" "$c")" ro
  done
  check "no capabilities" "$(ing 'grep ^CapEff /proc/self/status | tr -d "[:space:]"' "$c")" "CapEff:0000000000000000"
  check "no-new-privileges" "$(ing 'grep ^NoNewPrivs /proc/self/status | tr -d "[:space:]"' "$c")" "NoNewPrivs:1"
done
check "governor can write /memory" "$(ing 'touch /memory/.ani-w 2>/dev/null && { rm -f /memory/.ani-w; echo writable; } || echo ro' "$P-governor")" writable

[ "$FAILS" = 0 ] && echo "All containment checks passed." || echo "$FAILS containment check(s) FAILED."
[ "$FAILS" = 0 ]
