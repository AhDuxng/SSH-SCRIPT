#!/usr/bin/env bash
# Lấy mẫu mức dùng GPU NVIDIA mỗi 1 s (start/stop).

case "$1" in
  start) nohup nvidia-smi --query-gpu=timestamp,utilization.gpu,utilization.memory,memory.used,power.draw,clocks.sm \
           --format=csv,noheader -l 1 >"$2" 2>/dev/null </dev/null & echo $! >"$3" ;;
  stop)  kill "$(cat "$2")" 2>/dev/null || true; rm -f "$2" ;;
esac
