#!/usr/bin/env bash
# E1: cùng tbf với set_network.sh (rate 40mbit, burst 16kb, latency 400ms) và cùng netem
# limit 1000 + delay 20ms, nhưng KHÔNG có jitter: chỉ còn mất gói 1.5%.
# set_network.sh không bị sửa; script này đặt thẳng bằng tc.
#   bash netem_lossonly.sh <iface> apply|clear
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
IFACE="${1:?iface}"
case "${2:-apply}" in
  apply)
    sudo tc qdisc del dev "$IFACE" root 2>/dev/null || true
    sudo tc qdisc add dev "$IFACE" root handle 1: tbf rate 40mbit burst 16kb latency 400ms
    sudo tc qdisc add dev "$IFACE" parent 1:1 handle 10: netem limit 1000 delay 20ms loss 1.5%
    ;;
  clear)
    sudo tc qdisc del dev "$IFACE" root 2>/dev/null || true
    ;;
esac
echo "=== tc qdisc statistics on $IFACE ==="
tc -s qdisc show dev "$IFACE"
