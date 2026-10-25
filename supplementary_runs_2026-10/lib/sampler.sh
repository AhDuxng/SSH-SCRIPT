#!/usr/bin/env bash
# Bộ lấy mẫu chạy nền ở client hoặc server. Mỗi mẫu bắt đầu bằng dòng "### <epoch giây.nano>".
#   sampler.sh start cpu     <out> <pidfile>   /proc/stat các dòng cpu* mỗi 1 s (thay mpstat -P ALL 1)
#   sampler.sh start tcpinfo <out> <pidfile>   ss -tin cho socket cổng 22 mỗi ~10 ms (chạy dưới root)
#   sampler.sh start pcap    <out> <pidfile> <iface> <filter>   tcpdump, chỉ 128 byte đầu mỗi gói
#   sampler.sh stop  <kind>  <pidfile>
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
action="$1"; kind="$2"

case "$action:$kind" in
  start:cpu)
    out="$3"; pidfile="$4"
    nohup bash -c 'while :; do echo "### $(date +%s.%N)"; grep "^cpu" /proc/stat; sleep 1; done' \
      >"$out" 2>/dev/null </dev/null &
    echo $! >"$pidfile"
    ;;
  start:tcpinfo)
    out="$3"; pidfile="$4"
    # Một shell root duy nhất để không tốn chi phí sudo ở mỗi mẫu.
    sudo nohup bash -c 'echo $$ >"$1"; while :; do echo "### $(date +%s.%N)"; ss -tinHO state established "( sport = :22 )"; sleep 0.01; done >"$2"' \
      _ "$pidfile" "$out" >/dev/null 2>&1 </dev/null &
    sleep 0.5
    ;;
  start:pcap)
    out="$3"; pidfile="$4"; iface="$5"; filter="$6"
    sudo nohup bash -c 'tcpdump -i "$1" -s 128 -n -w "$2" "$3" & echo $! >"$4"; wait' \
      _ "$iface" "$out" "$filter" "$pidfile" >/dev/null 2>&1 </dev/null &
    sleep 2
    ;;
  stop:cpu)
    pidfile="$3"; kill "$(cat "$pidfile")" 2>/dev/null || true; rm -f "$pidfile"
    ;;
  stop:tcpinfo)
    pidfile="$3"; sudo kill "$(cat "$pidfile")" 2>/dev/null || true; sudo rm -f "$pidfile"
    ;;
  stop:pcap)
    pidfile="$3"; sleep 1; sudo kill -INT "$(cat "$pidfile")" 2>/dev/null || true; sleep 1; sudo rm -f "$pidfile"
    ;;
  *) echo "dùng: $0 start|stop cpu|tcpinfo|pcap ..." >&2; exit 2 ;;
esac
