#!/usr/bin/env bash
# AI agent (AI_Agent_terminal/agent_self) theo quy chuẩn rút gọn, kèm CPU từng nhân.
# Chạy TRÊN PC pc1 (client, có Ollama + qwen2.5:3b); máy đích là Pi 192.168.2.100 (vai trò đảo
# ngược so với W1–W4, cùng liên kết của đường Pi->PC).
#   bash run_agent_v2.sh [low medium high]
#
# Cỡ chạy (do người dùng chốt ~10 giờ cho 3 profile): TRIALS=2 mỗi cấu hình; W1/W2 20 tool call
# mỗi phiên (AGENT_SELF_TOTAL=20); W3/W4 6 tool call (6 dòng probe, cố định).
# Mỗi ô (profile × workload) ghi: agent/ (schema gốc của agent_self), cpu/proc_stat_{client,server}.txt,
# snapshots/{before,after}_{client,server}.txt (nstat, tc, tcp_metrics, /proc/stat, CPU tiến trình
# gồm cả ollama), run.log, run_info.json, và một dòng trong results/manifest.csv.
# Không sửa mã AI_Agent_terminal hay set_network.sh. Ô đã có thì bỏ qua.
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"

SUPP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SUPP/.." && pwd)"
AGENT="$REPO/AI_Agent_terminal"
PL=path2_second_agent
RES="$SUPP/results/$PL/AI_agent"
MANIFEST="$SUPP/results/manifest_agent.csv"
LIB="$SUPP/lib"
TRIALS=2
TOTAL=20
cfg() { sed -n "s/^$1=//p" "$AGENT/config.env" | tail -1; }
SRV="$(cfg SERVER_USER)@$(cfg SERVER_HOST)"
SRV_HOST="${SRV#*@}"
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o LogLevel=ERROR)
remote() { ssh "${SSH_OPTS[@]}" "$SRV" "export PATH=\$PATH:/usr/sbin:/sbin; $*" </dev/null; }
IF_C="$(ip -o route get "$SRV_HOST" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"
SRC_C="$(ip -o route get "$SRV_HOST" | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}' | head -1)"
IF_S="$(remote "ip -o route get $SRC_C" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"
RLIB=/tmp/supp_v2_agent_lib
log() { echo "[agent-v2 $(date +%T)] $*"; }

remote "mkdir -p $RLIB"
scp -q "${SSH_OPTS[@]}" "$LIB/sampler.sh" "$REPO/set_network.sh" "$SRV:$RLIB/"

net_apply() {
  bash "$REPO/set_network.sh" "$IF_C" "$1" >/dev/null
  remote "bash $RLIB/set_network.sh $IF_S $1" >/dev/null
}
SNAP_CMD='echo "## date $(date -u +%FT%T.%NZ) host $(hostname)";
python3 -c "import time; print(\"## clock realtime_ns monotonic_ns\", time.time_ns(), time.perf_counter_ns())" 2>/dev/null || true;
echo "## nstat -asz"; nstat -asz;
echo "## tc -s qdisc show dev IFACE"; tc -s qdisc show dev IFACE;
echo "## ip tcp_metrics show"; ip tcp_metrics show 2>/dev/null || true;
echo "## cpu /proc/stat"; grep "^cpu" /proc/stat;
echo "## processes (pid ppid comm cputime_s etime_s)"; ps -eo pid=,ppid=,comm=,times=,etimes= | grep -E " (ollama|ollama_llama_se|llama-server|sshd|ssh3-server|ssh3-mux-stdio|ssh|mosh-server|mosh-client|python3?|vim|nano)\b" || true'
snapshot() {
  mkdir -p "$1/snapshots"
  bash -c "${SNAP_CMD//IFACE/$IF_C}" >"$1/snapshots/$2_client.txt" 2>&1 || true
  remote "${SNAP_CMD//IFACE/$IF_S}" >"$1/snapshots/$2_server.txt" 2>&1 || true
}

run_cell() {   # $1 profile, $2 workload (w1..w4)
  local p="$1" wl="$2" dir="$RES/$1/$2" rc=0 start end
  if [[ -e "$dir" ]]; then log "BỎ QUA $p/$wl (đã có)"; return 0; fi
  mkdir -p "$dir/cpu"
  log "BẮT ĐẦU $p/$wl  TRIALS=$TRIALS AGENT_SELF_TOTAL=$TOTAL"
  start="$(date -u +%FT%TZ)"
  net_apply "$p"
  snapshot "$dir" before
  bash "$LIB/sampler.sh" start cpu "$dir/cpu/proc_stat_client.txt" /tmp/supp_v2_agent_cpu.pid
  remote "bash $RLIB/sampler.sh start cpu /tmp/supp_v2_agent_cpu_server.txt /tmp/supp_v2_agent_cpu.pid"
  ( cd "$AGENT" && env "${EXTRA_ENV[@]}" TRIALS=$TRIALS AGENT_SELF_TOTAL=$TOTAL AGENT_SELF_RESULT_DIR="$dir/agent" \
      /usr/bin/time -v -o "$dir/time_client.txt" bash agent_self/run.sh "$wl" config.env ) \
      >"$dir/run.log" 2>&1 || rc=$?
  bash "$LIB/sampler.sh" stop cpu /tmp/supp_v2_agent_cpu.pid
  remote "bash $RLIB/sampler.sh stop cpu /tmp/supp_v2_agent_cpu.pid"
  scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_v2_agent_cpu_server.txt" "$dir/cpu/proc_stat_server.txt" || true
  remote "rm -f /tmp/supp_v2_agent_cpu_server.txt"
  snapshot "$dir" after
  end="$(date -u +%FT%TZ)"
  local done_n=0 total_n=0
  if [[ -f "$dir/agent/agents.csv" ]]; then
    read -r done_n total_n < <(python3 - "$dir/agent/agents.csv" <<'EOF'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
print(sum(r.get("status") == "completed" for r in rows), len(rows))
EOF
)
  fi
  python3 - <<EOF
import json
json.dump({"protocol_version": "v2-agent: TRIALS=$TRIALS; W1/W2 AGENT_SELF_TOTAL=$TOTAL; W3/W4 6 tool call; low/medium/high",
           "path": "$PL", "cell": "AI_agent/$p/$wl", "workload": "$wl", "network": "$p",
           "client": "$(hostname) $IF_C $SRC_C (agent + Ollama $(cfg LLM_MODEL))", "server": "$SRV $IF_S",
           "start_utc": "$start", "end_utc": "$end", "exit": $rc,
           "sessions_completed": $done_n, "sessions_total": $total_n},
          open("$dir/run_info.json", "w"), indent=2, ensure_ascii=False)
EOF
  [[ -f "$MANIFEST" ]] || echo "path,experiment,cell,workload,network,trials,agent_self_total,start_utc,end_utc,exit,sessions_completed,sessions_total" >"$MANIFEST"
  echo "$PL,AI_agent,AI_agent/$p/$wl,$wl,$p,$TRIALS,$TOTAL,$start,$end,$rc,$done_n,$total_n" >>"$MANIFEST"
  log "XONG $p/$wl exit=$rc phiên=$done_n/$total_n"
}

cleanup() {
  bash "$REPO/set_network.sh" "$IF_C" clear >/dev/null 2>&1 || true
  remote "bash $RLIB/set_network.sh $IF_S clear" >/dev/null 2>&1 || true
}
trap cleanup EXIT
EXTRA_ENV=()

# Smoke-test trước khi chạy ~10 giờ: 1 phiên W1-S1 qua SSH ở profile low, ghi vào results_smoke/.
# Hỏng (không có phiên completed hoặc thiếu file CPU) thì dừng ngay.
smoke_agent() {
  local keep_res="$RES" keep_man="$MANIFEST" keep_t="$TRIALS" keep_n="$TOTAL" d
  RES="$SUPP/results_smoke/agent_$(date +%Y%m%dT%H%M%S)"; MANIFEST="$SUPP/results_smoke/manifest_agent_smoke.csv"
  TRIALS=1; TOTAL=5; EXTRA_ENV=(AGENT_SELF_SCENARIOS=W1-S1 PROTOCOLS=ssh)
  run_cell low w1
  d="$RES/low/w1"
  RES="$keep_res"; MANIFEST="$keep_man"; TRIALS="$keep_t"; TOTAL="$keep_n"; EXTRA_ENV=()
  local ok
  ok="$(python3 - "$d" <<'EOF'
import csv, os, sys
d = sys.argv[1]
try:
    rows = list(csv.DictReader(open(f"{d}/agent/agents.csv")))
    good = sum(r.get("status") == "completed" for r in rows) >= 1
except Exception:
    good = False
for f in ("cpu/proc_stat_client.txt", "cpu/proc_stat_server.txt"):
    p = os.path.join(d, f)
    good = good and os.path.exists(p) and os.path.getsize(p) > 0
print("ok" if good else "fail")
EOF
)"
  if [[ "$ok" != ok ]]; then log "SMOKE-TEST HỎNG ($d) — dừng, không chạy chiến dịch"; exit 3; fi
  log "SMOKE-TEST ĐẠT ($d)"
}
smoke_agent

log "client $(hostname) $IF_C $SRC_C | server $SRV $IF_S"
profiles=("$@"); [[ ${#profiles[@]} -gt 0 ]] || profiles=(low medium high)
for p in "${profiles[@]}"; do
  for wl in w1 w2 w3 w4; do run_cell "$p" "$wl"; done
done
log "HOÀN TẤT agent"
