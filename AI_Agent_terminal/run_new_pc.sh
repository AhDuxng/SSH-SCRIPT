#!/usr/bin/env bash
# AI agent trên PC mới (netpc, GPU RTX 5060) -> Pi 192.168.2.100, cùng cấu hình lần đo chính trên pc1:
#   TRIALS=10; W1/W2 AGENT_SELF_TOTAL=30; W3/W4 6 tool call; ssh3,ssh,mosh; config.env giữ nguyên.
#   bash run_new_pc.sh [low medium high]
# Kết quả: results-new-pc/<profile>/<w>/ (đúng bố cục results-old-pc) + instrumentation/ (CPU từng nhân hai đầu,
# GPU mỗi 1 s, snapshot nstat/tc/tcp_metrics/CPU tiến trình, run_info.json). Ô đã có thì bỏ qua.
# Không sửa mã có sẵn; netem đặt bằng set_network.sh nguyên bản ở cả hai đầu.
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"
AGENT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$AGENT/.." && pwd)"
RES="$AGENT/results-new-pc"
LIB="$AGENT/new_pc_lib"
TRIALS="${NEWPC_TRIALS:-10}"; TOTAL="${NEWPC_TOTAL:-30}"
cfg() { sed -n "s/^$1=//p" "$AGENT/config.env" | tail -1; }
SRV="$(cfg SERVER_USER)@$(cfg SERVER_HOST)"; SRV_HOST="${SRV#*@}"
SSH_OPTS=(-o BatchMode=yes -o ConnectTimeout=10 -o LogLevel=ERROR)
remote() { ssh "${SSH_OPTS[@]}" "$SRV" "export PATH=\$PATH:/usr/sbin:/sbin; $*" </dev/null; }
IF_C="$(ip -o route get "$SRV_HOST" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"
SRC_C="$(ip -o route get "$SRV_HOST" | awk '{for(i=1;i<=NF;i++) if($i=="src") print $(i+1)}' | head -1)"
IF_S="$(remote "ip -o route get $SRC_C" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"
RLIB=/tmp/newpc_lib
log() { echo "[new-pc $(date +%T)] $*"; }
remote "mkdir -p $RLIB"; scp -q "${SSH_OPTS[@]}" "$LIB/sampler.sh" "$REPO/set_network.sh" "$SRV:$RLIB/"

net_apply() { bash "$REPO/set_network.sh" "$IF_C" "$1" >/dev/null; remote "bash $RLIB/set_network.sh $IF_S $1" >/dev/null; }
SNAP='echo "## date $(date -u +%FT%T.%NZ) host $(hostname)";
python3 -c "import time; print(\"## clock realtime_ns monotonic_ns\", time.time_ns(), time.perf_counter_ns())" 2>/dev/null || true;
echo "## nstat -asz"; nstat -asz; echo "## tc -s qdisc show dev IFACE"; tc -s qdisc show dev IFACE;
echo "## ip tcp_metrics show"; ip tcp_metrics show 2>/dev/null || true; echo "## cpu /proc/stat"; grep "^cpu" /proc/stat;
echo "## processes (pid ppid comm cputime_s etime_s)"; ps -eo pid=,ppid=,comm=,times=,etimes= | grep -E " (ollama|llama-server|sshd|ssh3-server|ssh3-mux-stdio|ssh|mosh-server|mosh-client|python3?|vim|nano)\b" || true'
snapshot() { mkdir -p "$1"; bash -c "${SNAP//IFACE/$IF_C}" >"$1/$2_client.txt" 2>&1 || true; remote "${SNAP//IFACE/$IF_S}" >"$1/$2_server.txt" 2>&1 || true; }

run_cell() {   # $1 profile, $2 workload, [$3 thư mục gốc kết quả, $4 env thêm...]
  local p="$1" wl="$2" root="${3:-$RES}" dir rc=0 start end; shift 3 2>/dev/null || shift $#
  dir="$root/$p/$wl"; local ins="$dir/instrumentation"
  if [[ -e "$dir" ]]; then log "BỎ QUA $p/$wl (đã có)"; return 0; fi
  mkdir -p "$ins"
  log "BẮT ĐẦU $p/$wl TRIALS=$TRIALS AGENT_SELF_TOTAL=$TOTAL $*"
  start="$(date -u +%FT%TZ)"
  net_apply "$p"; snapshot "$ins/snapshots" before
  bash "$LIB/sampler.sh" start cpu "$ins/proc_stat_client.txt" /tmp/newpc_cpu.pid
  bash "$LIB/gpu_sampler.sh" start "$ins/gpu_client.csv" /tmp/newpc_gpu.pid
  remote "bash $RLIB/sampler.sh start cpu /tmp/newpc_cpu_server.txt /tmp/newpc_cpu.pid"
  ( cd "$AGENT" && env "$@" TRIALS=$TRIALS AGENT_SELF_TOTAL=$TOTAL AGENT_SELF_RESULT_DIR="$dir" \
      /usr/bin/time -v -o "$ins/time_client.txt" bash agent_self/run.sh "$wl" config.env ) >"$ins/run.log" 2>&1 || rc=$?
  bash "$LIB/sampler.sh" stop cpu /tmp/newpc_cpu.pid; bash "$LIB/gpu_sampler.sh" stop /tmp/newpc_gpu.pid
  remote "bash $RLIB/sampler.sh stop cpu /tmp/newpc_cpu.pid"
  scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/newpc_cpu_server.txt" "$ins/proc_stat_server.txt" || true
  remote "rm -f /tmp/newpc_cpu_server.txt"
  snapshot "$ins/snapshots" after; end="$(date -u +%FT%TZ)"
  local done_n=0 total_n=0
  if [[ -f "$dir/agents.csv" ]]; then
    read -r done_n total_n < <(python3 -c 'import csv,sys; r=list(csv.DictReader(open(sys.argv[1]))); print(sum(x["status"]=="completed" for x in r), len(r))' "$dir/agents.csv")
  fi
  python3 - "$ins/run_info.json" <<EOF
import json,sys
json.dump({"machine":"netpc 100.105.127.71 (RTX 5060, Ollama 0.34.1, qwen2.5:3b on GPU)","server":"$SRV $IF_S",
 "client_iface":"$IF_C $SRC_C","profile":"$p","workload":"$wl","trials":$TRIALS,"agent_self_total":$TOTAL,
 "extra_env":"$*","start_utc":"$start","end_utc":"$end","exit":$rc,"sessions_completed":$done_n,"sessions_total":$total_n},
 open(sys.argv[1],"w"),indent=2,ensure_ascii=False)
EOF
  log "XONG $p/$wl exit=$rc phiên=$done_n/$total_n"
}
cleanup() { bash "$REPO/set_network.sh" "$IF_C" clear >/dev/null 2>&1 || true; remote "bash $RLIB/set_network.sh $IF_S clear" >/dev/null 2>&1 || true; }
trap cleanup EXIT

# Smoke-test: 1 phiên W1-S1 SSH ở low, ghi ra /tmp; hỏng thì dừng ngay.
SMOKE=/tmp/newpc_smoke_$(date +%Y%m%dT%H%M%S)
keep_t=$TRIALS keep_n=$TOTAL; TRIALS=1 TOTAL=5
run_cell low w1 "$SMOKE" AGENT_SELF_SCENARIOS=W1-S1 PROTOCOLS=ssh
TRIALS=$keep_t TOTAL=$keep_n
python3 -c 'import csv,sys; r=list(csv.DictReader(open(sys.argv[1]))); sys.exit(0 if r and all(x["status"]=="completed" for x in r) else 1)' "$SMOKE/low/w1/agents.csv" \
  && [[ -s "$SMOKE/low/w1/instrumentation/gpu_client.csv" && -s "$SMOKE/low/w1/instrumentation/proc_stat_server.txt" ]] \
  || { log "SMOKE-TEST HỎNG ($SMOKE) — dừng"; exit 3; }
log "SMOKE-TEST ĐẠT ($SMOKE)"

log "client $(hostname) $IF_C $SRC_C | server $SRV $IF_S"
profiles=("$@"); [[ ${#profiles[@]} -gt 0 ]] || profiles=(low medium high)
for p in "${profiles[@]}"; do for wl in w1 w2 w3 w4; do run_cell "$p" "$wl" "$RES"; done; done
log "HOÀN TẤT new-pc"
