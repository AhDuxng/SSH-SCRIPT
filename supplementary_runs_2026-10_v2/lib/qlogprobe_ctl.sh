#!/usr/bin/env bash
# Chạy trên server: bật/tắt qlog probe cho các lần chạy bổ sung.

set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"

cmd="${1:?start|stop}"
port="${2:-4433}"
dir="${3:-/tmp/ssh3-qlogprobe}"
pidfile=/tmp/qlogprobe.pid
logfile=/tmp/qlogprobe.log

case "$cmd" in
start)
  unit=""
  exec_line=""
  for want in active any; do
    for u in ssh3-server ssh3; do
      s="$(systemctl show -p ExecStart --value "$u.service" 2>/dev/null || true)"
      st="$(systemctl show -p ActiveState --value "$u.service" 2>/dev/null || true)"
      if [[ "$s" == *argv* && ( "$want" == any || "$st" == active ) ]]; then unit="$u"; exec_line="$s"; break 2; fi
    done
  done
  if [[ -z "$unit" ]]; then
    echo "[probe] Không tìm thấy ExecStart của ssh3-server.service hoặc ssh3.service." >&2
    echo "[probe] Hãy mở server thủ công: sudo QLOGDIR=$dir <lệnh ssh3-server> -bind 0.0.0.0:$port -url-path /qlogprobe" >&2
    exit 3
  fi
  wd="$(systemctl show -p WorkingDirectory --value "$unit.service" 2>/dev/null || true)"
  wd="${wd:-/}"
  argv="$(sed -n 's/.*argv\[\]=\([^;]*\) ;.*/\1/p' <<<"$exec_line")"
  argv="$(sed -E 's/ -{1,2}bind[ =][^ ]+//; s/ -{1,2}url-path[ =][^ ]+//' <<<"$argv")"
  argv="$argv -bind 0.0.0.0:$port -url-path /qlogprobe"
  echo "[probe] unit gốc: $unit.service   WorkingDirectory: $wd"
  echo "[probe] lệnh: $argv"
  if ss -Hlun "sport = :$port" | grep -q .; then
    echo "[probe] Cổng UDP $port đang bận. Đặt PROBE_PORT khác." >&2
    exit 5
  fi
  sudo rm -rf "$dir"
  sudo mkdir -p "$dir"
  sudo bash -c "cd '$wd' && QLOGDIR='$dir' setsid nohup $argv >'$logfile' 2>&1 </dev/null & echo \$! >'$pidfile'"
  sleep 2
  real=""
  for p in $(pgrep -x ssh3-server || true); do
    tr '\0' ' ' </proc/"$p"/cmdline | grep -q -- "-bind 0.0.0.0:$port -url-path /qlogprobe" && real="$p"
  done
  [[ -n "$real" ]] && echo "$real" | sudo tee "$pidfile" >/dev/null
  pid="$(cat "$pidfile")"
  if ! sudo kill -0 "$pid" 2>/dev/null; then
    echo "[probe] Server không chạy. Log:" >&2
    sudo cat "$logfile" >&2 || true
    exit 4
  fi
  echo "[probe] đang chạy, pid $pid, qlog -> $dir"
  ;;
stop)
  for _ in $(seq 1 90); do
    open=0
    for f in "$dir"/*.sqlog; do
      [[ -e "$f" ]] || continue
      sudo tail -c 400 "$f" | grep -q '"transport:connection_closed"' || open=$((open + 1))
    done
    [[ "$open" -eq 0 ]] && break
    sleep 1
  done
  echo "[probe] kết nối còn mở khi dừng: $open"
  if [[ -f "$pidfile" ]]; then
    pid="$(cat "$pidfile")"
    sudo kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
      sudo kill -0 "$pid" 2>/dev/null || break
      sleep 0.5
    done
    if sudo kill -0 "$pid" 2>/dev/null; then
      echo "[probe] SIGTERM chưa dừng được server, gửi SIGKILL (tệp qlog cuối có thể bị cụt)" >&2
      sudo kill -KILL "$pid" || true
    fi
    sudo rm -f "$pidfile"
  fi
  sudo chown -R "$(id -un)" "$dir" 2>/dev/null || true
  echo "[probe] đã dừng. Tệp qlog:"
  ls -la "$dir" | head -20
  ;;
*)
  echo "dùng: $0 start|stop <port> <qlog-dir>" >&2
  exit 2
  ;;
esac
