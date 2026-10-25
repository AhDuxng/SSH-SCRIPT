#!/usr/bin/env bash
# Chạy một workload "agent tự nối" từ PC (client), trong tmux:
#   bash agent_self/run.sh <w1|w2|w3|w4> [config.env]
# Biến tuỳ chọn: TRIAL_RANGE=1-2  AGENT_SELF_RESULT_DIR=artifacts/w2_self_low
set -euo pipefail
PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO_DIR="$(cd "$PROJECT_DIR/.." && pwd)"
cd "$PROJECT_DIR"
WL="${1:?dùng: bash agent_self/run.sh <w1|w2|w3|w4> [config.env]}"
CONFIG="${2:-config.env}"
[[ -f "$CONFIG" ]] || { echo "Thiếu $CONFIG" >&2; exit 2; }
get() { sed -n "s/^$1=//p" "$CONFIG" | tail -1; }
TARGET="$(get SERVER_USER)@$(get SERVER_HOST)"
MODEL="$(get LLM_MODEL)"
RESULT="${AGENT_SELF_RESULT_DIR:-artifacts/${WL}_self}"
mkdir -p "$RESULT"
LOG="$RESULT/run_$(date +%Y%m%dT%H%M%S).log"
SSH=(ssh -o BatchMode=yes -o ConnectTimeout=10)
SCP=(scp -q -o BatchMode=yes -o ConnectTimeout=10)

echo "== kiểm tra: $TARGET, model ${MODEL}, workload ${WL}"
"${SSH[@]}" "$TARGET" 'pgrep -x ssh3-server >/dev/null && echo "ssh3-server ok" || { echo "ssh3-server KHÔNG chạy"; exit 3; }; command -v mosh-server >/dev/null && echo "mosh-server ok"'
[[ -x ../stream_mux/bin/ssh3-mux-stdio ]] && echo "ssh3 client ok" || { echo "thiếu ../stream_mux/bin/ssh3-mux-stdio"; exit 2; }
curl -s --max-time 5 http://127.0.0.1:11434/api/tags | grep -q "\"${MODEL}\"" && echo "Ollama + ${MODEL} ok" || { echo "Ollama chưa có ${MODEL}"; exit 2; }

# Payload tạo bằng generator GỐC (ngoài khoảng đo), gieo lên máy đích và kiểm SHA-256.
if [[ "$WL" == "w2" ]]; then
  python3 "$REPO_DIR/w2-mux-tt/tools/generate_payloads.py" agent_self/payloads/w2 >/dev/null
  "${SSH[@]}" "$TARGET" "mkdir -p /tmp/w2_mux_tt_payloads"
  "${SCP[@]}" agent_self/payloads/w2/large_output_s*_100KB.txt agent_self/payloads/w2/SHA256SUMS "$TARGET:/tmp/w2_mux_tt_payloads/"
  "${SSH[@]}" "$TARGET" "cd /tmp/w2_mux_tt_payloads && sha256sum -c SHA256SUMS"
fi
if [[ "$WL" == "w4" ]]; then
  python3 "$REPO_DIR/w4-mux-tt/tools/generate_payload.py" agent_self/payloads/w4 >/dev/null
  "${SSH[@]}" "$TARGET" "mkdir -p /tmp/w4_mux_tt_payloads"
  "${SCP[@]}" agent_self/payloads/w4/large_output_s0_1MiB.txt agent_self/payloads/w4/SHA256SUMS "$TARGET:/tmp/w4_mux_tt_payloads/"
  "${SSH[@]}" "$TARGET" "cd /tmp/w4_mux_tt_payloads && sha256sum -c SHA256SUMS"
fi
if [[ "$WL" == "w3" || "$WL" == "w4" ]]; then
  "${SSH[@]}" "$TARGET" 'command -v vim >/dev/null && command -v nano >/dev/null && echo "vim + nano ok"'
fi

echo "== chạy, log: $LOG"
python3 agent_self/run.py "$WL" "$CONFIG" 2>&1 | tee -a "$LOG"
