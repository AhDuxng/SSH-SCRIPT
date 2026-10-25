#!/usr/bin/env bash
# Chạy W5 trên MỘT loại mạng. Chạy từ thư mục w5-mux-tt trên Pi 1.
set -euo pipefail

CONFIG="${1:-config.env}"
cd "$(dirname "$0")"

if [[ ! -f "$CONFIG" ]]; then
    echo "không có tệp cấu hình: $CONFIG" >&2
    exit 1
fi

PYTHON_BIN="$(sed -n 's/^PYTHON_BIN=//p' "$CONFIG" | tail -1)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
[[ -x "$PYTHON_BIN" ]] || PYTHON_BIN="python3"

# Binary SSH3 chỉ được dựng trên máy đo; không bao giờ đẩy từ máy dev sang.
if grep -q '^PROTOCOLS=.*ssh3' "$CONFIG" && \
   [[ "$(sed -n 's/^AUTO_BUILD_SSH3_MUX=//p' "$CONFIG" | tail -1)" == "1" ]]; then
    SSH3_CC="$(sed -n 's/^SSH3_CC=//p' "$CONFIG" | tail -1)" \
        bash ../stream_mux/scripts/build_ssh3_mux.sh
fi

exec "$PYTHON_BIN" src/run_w5.py "$CONFIG"
