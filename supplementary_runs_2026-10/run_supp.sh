#!/usr/bin/env bash
# Chạy bổ sung E1–E5 (xem README.md). Chạy TRÊN Pi client của đường giả lập thứ hai
# (100.72.249.11 -> pc1 192.168.2.101), trong ~/SSH-SCRIPT/supplementary_runs_2026-10:
#   bash run_supp.sh E1|E2|E3|E4|E5|all|E4b|S2|round2|clear
#
# - Không sửa mã W1–W4, stream_mux hay set_network.sh: chỉ gọi run_wN.sh gốc với config
#   trong configs/ và đè khoá bằng biến môi trường.
# - Mỗi "ô" (một lần gọi run_wN.sh) có thư mục riêng trong results/. Ô đã tồn tại thì bỏ qua,
#   nên chạy lại cùng lệnh sẽ tiếp tục từ ô còn thiếu và không ghi đè gì.
# - Mỗi ô ghi: results/ (schema gốc), run.log, run_info.json, time_client.txt,
#   snapshots/{before,after}_{client,server}.txt (nstat -az, tc -s, CPU tiến trình),
#   cùng dữ liệu riêng của thí nghiệm (qlog/, cpu/, tcpinfo/, pcap/).
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"

SUPP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SUPP/.." && pwd)"
RES="$SUPP/results"
LIB="$SUPP/lib"
MANIFEST="$RES/manifest.csv"
QLOG_BIN="$HOME/ssh3-qlogdiag/ssh3-mux-stdio"   # client chẩn đoán: đóng QUIC trước khi thoát
PROBE_PORT=4433
REMOTE_QDIR=/tmp/ssh3-qlogprobe
RLIB=/tmp/supp_lib

cfg() { sed -n "s/^$1=//p" "$2" | tail -1; }
SRV="$(cfg SERVER_USER "$SUPP/configs/w2.env")@$(cfg SERVER_HOST "$SUPP/configs/w2.env")"
SRV_HOST="${SRV#*@}"
SSH_OPTS=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o BatchMode=yes)
route_field() { ip -o route get "$1" | awk -v f="$2" '{for(i=1;i<=NF;i++) if($i==f) print $(i+1)}' | head -1; }
IF_C="$(route_field "$SRV_HOST" dev)"
SRC_C="$(route_field "$SRV_HOST" src)"
remote() { ssh "${SSH_OPTS[@]}" "$SRV" "export PATH=\$PATH:/usr/sbin:/sbin; $*"; }
IF_S="$(remote "ip -o route get $SRC_C" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"

log() { echo "[supp $(date +%T)] $*"; }

push_lib() {
  remote "mkdir -p $RLIB"
  scp -q "${SSH_OPTS[@]}" "$LIB/sampler.sh" "$LIB/netem_lossonly.sh" "$LIB/qlogprobe_ctl.sh" \
    "$REPO/set_network.sh" "$SRV:$RLIB/"
}

net_apply() {   # low|medium|high|lossonly|clear, ở cả hai đầu
  case "$1" in
    lossonly) bash "$LIB/netem_lossonly.sh" "$IF_C" apply >/dev/null
              remote "bash $RLIB/netem_lossonly.sh $IF_S apply" >/dev/null ;;
    clear)    bash "$REPO/set_network.sh" "$IF_C" clear >/dev/null
              remote "bash $RLIB/set_network.sh $IF_S clear" >/dev/null ;;
    *)        bash "$REPO/set_network.sh" "$IF_C" "$1" >/dev/null
              remote "bash $RLIB/set_network.sh $IF_S $1" >/dev/null ;;
  esac
}

SNAP_CMD='echo "## date $(date -u +%FT%T.%NZ) host $(hostname)";
python3 -c "import time; print(\"## clock realtime_ns monotonic_ns\", time.time_ns(), time.perf_counter_ns())" 2>/dev/null || true;
echo "## nstat -asz"; nstat -asz;
echo "## tc -s qdisc show dev IFACE"; tc -s qdisc show dev IFACE;
echo "## cpu /proc/stat"; grep "^cpu" /proc/stat;
echo "## processes (pid ppid comm cputime_s etime_s)"; ps -eo pid=,ppid=,comm=,times=,etimes= | grep -E " (sshd|ssh3-server|ssh3-mux-stdio|ssh|mosh-server|mosh-client|python3?|vim|nano)\b" || true'
snapshot() {    # $1 = thư mục ô, $2 = before|after
  mkdir -p "$1/snapshots"
  bash -c "${SNAP_CMD//IFACE/$IF_C}" >"$1/snapshots/$2_client.txt" 2>&1 || true
  remote "${SNAP_CMD//IFACE/$IF_S}" >"$1/snapshots/$2_server.txt" 2>&1 || true
}

# Đặt các biến C_* rồi gọi run_cell:
#   C_REL  đường dẫn ô trong results/      C_WL   w1|w2|w3
#   C_NET  low|medium|high|lossonly        C_ENV  mảng KEY=VALUE truyền cho run_wN.sh
#   C_QLOG/C_CPU/C_TCPINFO/C_PCAP = 1 để bật
run_cell() {
  local dir="$RES/$C_REL" rc=0 start end
  if [[ -e "$dir" ]]; then log "BỎ QUA $C_REL (đã có)"; return 0; fi
  mkdir -p "$dir"
  log "BẮT ĐẦU $C_REL  net=$C_NET  ${C_ENV[*]}"
  start="$(date -u +%FT%TZ)"
  net_apply "$C_NET"
  snapshot "$dir" before
  local env=("${C_ENV[@]}" "RESULT_DIR=$dir/results")
  if [[ "${C_QLOG:-0}" == 1 ]]; then
    # Chuyển hướng ngay trên server: subshell chạy nền của qlogprobe_ctl.sh giữ stdout, nếu
    # stdout là kênh ssh thì lệnh ssh không bao giờ trả về.
    remote "bash $RLIB/qlogprobe_ctl.sh start $PROBE_PORT $REMOTE_QDIR >/tmp/supp_probe.log 2>&1 </dev/null; rc=\$?; cat /tmp/supp_probe.log; exit \$rc" >"$dir/qlogprobe_start.log" 2>&1
    env+=(SSH3_QLOG=1 "SSH3_QLOG_DIR=$dir/qlog/client" "SSH3_PORT=$PROBE_PORT" SSH3_PATH=/qlogprobe
          "SSH3_MUX_BIN=$QLOG_BIN" AUTO_BUILD_SSH3_MUX=0)
  fi
  if [[ "${C_CPU:-0}" == 1 ]]; then
    mkdir -p "$dir/cpu"
    bash "$LIB/sampler.sh" start cpu "$dir/cpu/proc_stat_client.txt" /tmp/supp_cpu.pid
    remote "bash $RLIB/sampler.sh start cpu /tmp/supp_cpu_server.txt /tmp/supp_cpu.pid"
  fi
  if [[ "${C_TCPINFO:-0}" == 1 ]]; then
    mkdir -p "$dir/tcpinfo"
    remote "bash $RLIB/sampler.sh start tcpinfo /tmp/supp_tcpinfo_server.txt /tmp/supp_tcpinfo.pid"
  fi
  if [[ "${C_PCAP:-0}" == 1 ]]; then
    mkdir -p "$dir/pcap"
    bash "$LIB/sampler.sh" start pcap "$dir/pcap/client_ssh.pcap" /tmp/supp_pcap.pid "$IF_C" "host $SRV_HOST and tcp port 22"
    remote "bash $RLIB/sampler.sh start pcap /tmp/supp_server_ssh.pcap /tmp/supp_pcap.pid $IF_S 'host $SRC_C and tcp port 22'"
  fi

  ( cd "$REPO/${C_WL}-mux-tt" && env "${env[@]}" \
      /usr/bin/time -v -o "$dir/time_client.txt" bash "run_${C_WL}.sh" "$SUPP/configs/${C_WL}.env" ) \
      >"$dir/run.log" 2>&1 || rc=$?

  if [[ "${C_PCAP:-0}" == 1 ]]; then
    bash "$LIB/sampler.sh" stop pcap /tmp/supp_pcap.pid
    remote "bash $RLIB/sampler.sh stop pcap /tmp/supp_pcap.pid; sudo chown \$(id -un) /tmp/supp_server_ssh.pcap"
    scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_server_ssh.pcap" "$dir/pcap/server_ssh.pcap"
    remote "rm -f /tmp/supp_server_ssh.pcap"; sudo chown "$(id -un)" "$dir/pcap/client_ssh.pcap"
  fi
  if [[ "${C_TCPINFO:-0}" == 1 ]]; then
    remote "bash $RLIB/sampler.sh stop tcpinfo /tmp/supp_tcpinfo.pid; sudo chown \$(id -un) /tmp/supp_tcpinfo_server.txt; gzip -f /tmp/supp_tcpinfo_server.txt"
    scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_tcpinfo_server.txt.gz" "$dir/tcpinfo/ss_tin_server.txt.gz"
    remote "rm -f /tmp/supp_tcpinfo_server.txt.gz"
  fi
  if [[ "${C_CPU:-0}" == 1 ]]; then
    bash "$LIB/sampler.sh" stop cpu /tmp/supp_cpu.pid
    remote "bash $RLIB/sampler.sh stop cpu /tmp/supp_cpu.pid"
    scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_cpu_server.txt" "$dir/cpu/proc_stat_server.txt"
    remote "rm -f /tmp/supp_cpu_server.txt"
  fi
  if [[ "${C_QLOG:-0}" == 1 ]]; then
    remote "bash $RLIB/qlogprobe_ctl.sh stop $PROBE_PORT $REMOTE_QDIR >/tmp/supp_probe.log 2>&1 </dev/null; cat /tmp/supp_probe.log" >"$dir/qlogprobe_stop.log" 2>&1 || true
    mkdir -p "$dir/qlog/server"
    scp -q -r "${SSH_OPTS[@]}" "$SRV:$REMOTE_QDIR/." "$dir/qlog/server/" || true
  fi
  snapshot "$dir" after
  end="$(date -u +%FT%TZ)"
  # Lý do mã thoát khác 0: bước tổng hợp của run_wN.sh cần cả ssh và ssh3 để lập bảng so sánh,
  # nên ô chỉ có một giao thức thoát 1 SAU khi đã lưu đủ dữ liệu.
  local note=ok
  if [[ "$rc" != 0 ]]; then
    note=error
    grep -q "không có dòng tổng hợp cho\|no summary rows" "$dir/run.log" && note=compare_step_needs_ssh_and_ssh3_data_saved
  fi

  local done_n=0 total_n=0
  if [[ -f "$dir/results/trials.csv" ]]; then
    read -r done_n total_n < <(python3 - "$dir/results/trials.csv" <<'EOF'
import csv, sys
rows = list(csv.DictReader(open(sys.argv[1])))
print(sum(r.get("status") == "completed" for r in rows), len(rows))
EOF
)
  fi
  python3 - "$dir/run_info.json" <<EOF
import json
json.dump({
  "cell": "$C_REL", "workload": "$C_WL", "network": "$C_NET",
  "env": $(printf '%s\n' "${env[@]}" | python3 -c 'import json,sys; print(json.dumps([l.rstrip("\n") for l in sys.stdin]))'),
  "qlog": ${C_QLOG:-0}, "cpu_sampler": ${C_CPU:-0}, "tcpinfo_sampler": ${C_TCPINFO:-0}, "pcap": ${C_PCAP:-0},
  "client": "$(hostname) $IF_C $SRC_C", "server": "$SRV $IF_S",
  "start_utc": "$start", "end_utc": "$end", "harness_exit": $rc, "exit_note": "$note",
  "trials_completed": $done_n, "trials_total": $total_n,
}, open("$dir/run_info.json", "w"), indent=2, ensure_ascii=False)
EOF
  [[ -f "$MANIFEST" ]] || echo "experiment,cell,workload,network,protocols,scenarios,editors,trials_per_combination,samples_per_stream,qlog,cpu,tcpinfo,pcap,start_utc,end_utc,harness_exit,exit_note,trials_completed,trials_total" >"$MANIFEST"
  kv() { printf '%s\n' "${env[@]}" | sed -n "s/^$1=//p" | tail -1 | tr ',' ';'; }
  echo "${C_REL%%/*},$C_REL,$C_WL,$C_NET,$(kv PROTOCOLS),$(kv SCENARIOS),$(kv EDITORS),$(kv TRIALS_PER_COMBINATION),$(kv SAMPLES_PER_STREAM_PER_TRIAL),${C_QLOG:-0},${C_CPU:-0},${C_TCPINFO:-0},${C_PCAP:-0},$start,$end,$rc,$note,$done_n,$total_n" >>"$MANIFEST"
  log "XONG $C_REL  exit=$rc ($note)  trial=$done_n/$total_n"
  C_QLOG=0 C_CPU=0 C_TCPINFO=0 C_PCAP=0
}

# E1. Chỉ mất gói, không jitter, đối chứng với medium có jitter 4 ms. W2-S1 + W2-S4, SSH + SSH3,
# 4 trial x 10 lần truyền mỗi channel. SSH và SSH3 xen kẽ trong cùng một lịch (độ trễ đo bằng
# binary chính, cổng 443, không qlog); qlog SSH3 chạy riêng để không làm nhiễu độ trễ.
e1() {
  local arm net
  for arm in medium_jitter4ms_loss1.5_control:medium nojitter_loss1.5:lossonly; do
    net="${arm#*:}"; arm="${arm%%:*}"
    C_REL="E1_loss_only_no_jitter/$arm/latency_ssh_vs_ssh3" C_WL=w2 C_NET="$net"
    C_ENV=(PROTOCOLS=ssh3,ssh SCENARIOS=W2-S1,W2-S4 TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10)
    run_cell
    C_REL="E1_loss_only_no_jitter/$arm/qlog_ssh3" C_WL=w2 C_NET="$net" C_QLOG=1
    C_ENV=(PROTOCOLS=ssh3 SCENARIOS=W2-S1,W2-S4 TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10)
    run_cell
  done
}

# E2. tcp_info của SSH (ss -tin ~10 ms ở server, cổng 22). W2-S1/S4, chỉ SSH, ba profile, 4 trial.
e2() {
  local p sc
  for p in low medium high; do
    for sc in W2-S1 W2-S4; do
      C_REL="E2_ssh_tcp_info/$p/$sc" C_WL=w2 C_NET="$p" C_TCPINFO=1
      C_ENV=(PROTOCOLS=ssh "SCENARIOS=$sc" TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10)
      run_cell
    done
  done
}

# E3. CPU từng nhân (/proc/stat mỗi 1 s ở hai đầu). W2-S1/S4, low, SSH rồi SSH3, 2 trial x 50.
e3() {
  local sc proto
  for sc in W2-S1 W2-S4; do
    for proto in ssh ssh3; do
      C_REL="E3_cpu_per_core_low/$sc/$proto" C_WL=w2 C_NET=low C_CPU=1
      C_ENV=("PROTOCOLS=$proto" "SCENARIOS=$sc" TRIALS_PER_COMBINATION=2 SAMPLES_PER_STREAM_PER_TRIAL=50)
      run_cell
    done
  done
}

# E4. Bộ đếm timer TCP (nstat ở hai đầu, trong snapshots/) + qlog SSH3. W1-S1 và W3-I1, high,
# 2 trial mỗi giao thức (W3: mỗi editor). Mosh là đối chứng: không có TCP trong đường dữ liệu.
e4() {
  local proto name q
  for proto in ssh ssh3 mosh; do
    name="$proto"; q=0; [[ "$proto" == ssh3 ]] && { name=ssh3_qlog; q=1; }
    C_REL="E4_tcp_timer_counters_high/W1-S1/$name" C_WL=w1 C_NET=high C_QLOG=$q
    C_ENV=("PROTOCOLS=$proto" SCENARIOS=W1-S1 TRIALS_PER_COMBINATION=2)
    run_cell
    C_REL="E4_tcp_timer_counters_high/W3-I1/$name" C_WL=w3 C_NET=high C_QLOG=$q
    C_ENV=("PROTOCOLS=$proto" SCENARIOS=W3-I1 EDITORS=vim,nano TRIALS_PER_COMBINATION=2)
    run_cell
  done
}

# E5. pcap Vim/Nano khi mất gói. W3-I1, SSH, high, 1 trial mỗi editor, tcpdump ở client (và server).
e5() {
  local ed
  for ed in vim nano; do
    C_REL="E5_pcap_editor_high/W3-I1_ssh/$ed" C_WL=w3 C_NET=high C_PCAP=1
    C_ENV=(PROTOCOLS=ssh SCENARIOS=W3-I1 "EDITORS=$ed" TRIALS_PER_COMBINATION=1)
    run_cell
  done
}

# ---- Đợt 2 (13/10/2026): củng cố E4/E5 và bổ sung đủ 1/2/4 stream -------------------------

# E1, E2, E3 cho W2-S2 (đợt 1 chỉ có S1 và S4). Cùng cấu hình với đợt 1.
e1_s2() {
  local arm net
  for arm in medium_jitter4ms_loss1.5_control:medium nojitter_loss1.5:lossonly; do
    net="${arm#*:}"; arm="${arm%%:*}"
    C_REL="E1_loss_only_no_jitter/$arm/latency_ssh_vs_ssh3_W2-S2" C_WL=w2 C_NET="$net"
    C_ENV=(PROTOCOLS=ssh3,ssh SCENARIOS=W2-S2 TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10)
    run_cell
    C_REL="E1_loss_only_no_jitter/$arm/qlog_ssh3_W2-S2" C_WL=w2 C_NET="$net" C_QLOG=1
    C_ENV=(PROTOCOLS=ssh3 SCENARIOS=W2-S2 TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10)
    run_cell
  done
}
e2_s2() {
  local p
  for p in low medium high; do
    C_REL="E2_ssh_tcp_info/$p/W2-S2" C_WL=w2 C_NET="$p" C_TCPINFO=1
    C_ENV=(PROTOCOLS=ssh SCENARIOS=W2-S2 TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10)
    run_cell
  done
}
e3_s2() {
  local proto
  for proto in ssh ssh3; do
    C_REL="E3_cpu_per_core_low/W2-S2/$proto" C_WL=w2 C_NET=low C_CPU=1
    C_ENV=("PROTOCOLS=$proto" SCENARIOS=W2-S2 TRIALS_PER_COMBINATION=2 SAMPLES_PER_STREAM_PER_TRIAL=50)
    run_cell
  done
}

# E4b. Phục hồi bằng timer, đo THEO KẾT NỐI (thay cho nstat toàn máy của E4).
# Profile high, W1-S1/S2/S4 và W3-I1/I2/I4, 5 trial (W3: 5 trial mỗi editor).
#   ssh      : ss -tin trên server cho cổng 22 (backoff, rto, cwnd, retrans) + pcap ở hai đầu.
#   ssh3_qlog: qlog hai đầu (PTO hết hạn, độ dài timer PTO, gói khai báo mất).
# pcap SSH của W3 kèm mốc đồng hồ trong snapshots/ là dữ liệu cho E5b (echo Vim/Nano theo phím).
e4b() {
  local sc wl
  for sc in W1-S1 W1-S2 W1-S4 W3-I1 W3-I2 W3-I4; do
    wl="$(tr '[:upper:]' '[:lower:]' <<<"${sc%%-*}")"
    local extra=()
    [[ "$wl" == w3 ]] && extra=(EDITORS=vim,nano)
    C_REL="E4b_timer_recovery_per_socket_high/$sc/ssh" C_WL="$wl" C_NET=high C_TCPINFO=1 C_PCAP=1
    C_ENV=(PROTOCOLS=ssh "SCENARIOS=$sc" TRIALS_PER_COMBINATION=5 "${extra[@]}")
    run_cell
    C_REL="E4b_timer_recovery_per_socket_high/$sc/ssh3_qlog" C_WL="$wl" C_NET=high C_QLOG=1
    C_ENV=(PROTOCOLS=ssh3 "SCENARIOS=$sc" TRIALS_PER_COMBINATION=5 "${extra[@]}")
    run_cell
  done
}

cleanup() {
  net_apply clear || true
  remote "bash $RLIB/qlogprobe_ctl.sh stop $PROBE_PORT $REMOTE_QDIR >/dev/null 2>&1 </dev/null" || true
}

mkdir -p "$RES"
C_QLOG=0 C_CPU=0 C_TCPINFO=0 C_PCAP=0
log "client $(hostname) $IF_C $SRC_C | server $SRV $IF_S"
push_lib
trap cleanup EXIT
case "${1:-}" in
  E1) e1 ;; E2) e2 ;; E3) e3 ;; E4) e4 ;; E5) e5 ;;
  all) e1; e2; e3; e4; e5 ;;
  E4b) e4b ;; S2) e1_s2; e2_s2; e3_s2 ;;
  round2) e4b; e1_s2; e2_s2; e3_s2 ;;
  clear) ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
log "HOÀN TẤT ${1:-}"
