#!/usr/bin/env bash
# Chạy bổ sung theo QUY CHUẨN THỐNG NHẤT (v2, 18/10/2026). Chạy TRÊN Pi client của đường đo:
#   bash run_supp_v2_next.sh <path_label> W4|Q|E2|E3|E4|E4LM|cloud_all|clear
#   E4LM = W1/W3 ở profile low và medium (cùng cách đo với E4 high), để W1/W3 đủ ba profile.
#   Bản nối tiếp của run_supp_v2.sh: thêm W4 cho mọi đường và đường cloud (path3_cloud).
#   path_label: path1_main   (Pi 100.76.167.75 -> Pi server 192.168.1.202)
#               path2_second (Pi 100.72.249.11 -> pc1 192.168.2.101)
#               path3_cloud  (Pi 100.76.167.75 -> AWS 47.129.174.173, Internet thật, KHÔNG netem)
#
# Quy chuẩn cho MỌI ô: 5 trial; W2 = 20 lần truyền mỗi channel; W1 = 100 lệnh, W3 = 100 phím
# mỗi channel (mặc định gốc); đủ 1/2/4 channel (W2-S1/S2/S4, W1-S1/S2/S4, W3-I1/I2/I4).
#
# - Không sửa mã W1–W4, stream_mux hay set_network.sh: chỉ gọi run_wN.sh gốc với
#   configs/<path_label>/wN.env và đè khoá bằng biến môi trường.
# - Ô đã tồn tại thì bỏ qua; chạy lại cùng lệnh là tiếp tục phần còn thiếu, không ghi đè.
# - Nếu sudo trên server cần mật khẩu, truyền qua biến môi trường SRV_SUDO_PW (đọc từ stdin lúc
#   phóng); mật khẩu chỉ đi qua stdin của ssh tới `sudo -S`, không ghi ra file hay dòng lệnh.
set -euo pipefail
export PATH="$PATH:/usr/sbin:/sbin"

SUPP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO="$(cd "$SUPP/.." && pwd)"
PL="${1:?path_label}"; shift
CFG="$SUPP/configs/$PL"
[[ -d "$CFG" ]] || { echo "Không có $CFG" >&2; exit 2; }
RES="${SUPP_RESULTS_ROOT:-$SUPP/results}/$PL"   # smoke-test: SUPP_RESULTS_ROOT=.../results_smoke
LIB="$SUPP/lib"
MANIFEST="${SUPP_RESULTS_ROOT:-$SUPP/results}/manifest.csv"
QLOG_BIN="$HOME/ssh3-qlogdiag/ssh3-mux-stdio"   # client chẩn đoán: đóng QUIC trước khi thoát
PROBE_PORT=4433
[[ "$PL" == path3_cloud ]] && PROBE_PORT=4434   # AWS: 4433 là service SSH3 chính
REMOTE_QDIR=/tmp/ssh3-qlogprobe
RLIB=/tmp/supp_v2_${PL}_lib
TRIALS="${SUPP_TRIALS:-5}"
W2_SAMPLES="${SUPP_W2_SAMPLES:-20}"

cfg() { sed -n "s/^$1=//p" "$2" | tail -1; }
SRV="$(cfg SERVER_USER "$CFG/w2.env")@$(cfg SERVER_HOST "$CFG/w2.env")"
SRV_HOST="${SRV#*@}"
SSH_OPTS=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR -o BatchMode=yes)
route_field() { ip -o route get "$1" | awk -v f="$2" '{for(i=1;i<=NF;i++) if($i==f) print $(i+1)}' | head -1; }
IF_C="$(route_field "$SRV_HOST" dev)"
SRC_C="$(route_field "$SRV_HOST" src)"
remote() { ssh "${SSH_OPTS[@]}" "$SRV" "export PATH=\$PATH:/usr/sbin:/sbin; $*" </dev/null; }
# Lệnh cần root trên server, chạy cả lệnh dưới root (các sudo bên trong khi đó không hỏi nữa).
rsudo() {
  local cmd="export PATH=\$PATH:/usr/sbin:/sbin; $*"
  if [[ -n "${SRV_SUDO_PW:-}" ]]; then
    printf '%s\n' "$SRV_SUDO_PW" | ssh "${SSH_OPTS[@]}" "$SRV" "sudo -S -p '' bash -c $(printf %q "$cmd")"
  else
    ssh "${SSH_OPTS[@]}" "$SRV" "sudo -n bash -c $(printf %q "$cmd")" </dev/null
  fi
}
SEEN_C="$(remote 'echo ${SSH_CLIENT%% *}')"   # IP client mà server thấy (khác SRC_C khi có NAT)
IF_S="$(remote "ip -o route get $SEEN_C" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"
SRV_HAS_TCPDUMP="$(remote 'command -v tcpdump >/dev/null && echo 1 || echo 0')"

log() { echo "[v2 $PL $(date +%T)] $*"; }

push_lib() {
  remote "mkdir -p $RLIB"
  scp -q "${SSH_OPTS[@]}" "$LIB/sampler.sh" "$LIB/netem_lossonly.sh" "$LIB/qlogprobe_ctl.sh" \
    "$REPO/set_network.sh" "$SRV:$RLIB/"
}

net_apply() {   # low|medium|high|lossonly|clear|none, ở cả hai đầu
  # Đường cloud: KHÔNG bao giờ đụng qdisc (wlan0 của Pi, ens5 của AWS).
  [[ "$PL" == path3_cloud || "$1" == none ]] && return 0
  case "$1" in
    lossonly) bash "$LIB/netem_lossonly.sh" "$IF_C" apply >/dev/null
              rsudo "bash $RLIB/netem_lossonly.sh $IF_S apply" >/dev/null ;;
    *)        bash "$REPO/set_network.sh" "$IF_C" "$1" >/dev/null
              rsudo "bash $RLIB/set_network.sh $IF_S $1" >/dev/null ;;
  esac
}

SNAP_CMD='echo "## date $(date -u +%FT%T.%NZ) host $(hostname)";
python3 -c "import time; print(\"## clock realtime_ns monotonic_ns\", time.time_ns(), time.perf_counter_ns())" 2>/dev/null || true;
echo "## nstat -asz"; nstat -asz;
echo "## tc -s qdisc show dev IFACE"; tc -s qdisc show dev IFACE;
echo "## ip tcp_metrics show"; ip tcp_metrics show 2>/dev/null || true;
echo "## cpu /proc/stat"; grep "^cpu" /proc/stat;
echo "## processes (pid ppid comm cputime_s etime_s)"; ps -eo pid=,ppid=,comm=,times=,etimes= | grep -E " (sshd|ssh3-server|ssh3-mux-stdio|ssh|mosh-server|mosh-client|python3?|vim|nano)\b" || true'
snapshot() {    # $1 = thư mục ô, $2 = before|after
  mkdir -p "$1/snapshots"
  bash -c "${SNAP_CMD//IFACE/$IF_C}" >"$1/snapshots/$2_client.txt" 2>&1 || true
  remote "${SNAP_CMD//IFACE/$IF_S}" >"$1/snapshots/$2_server.txt" 2>&1 || true
}

# Đặt các biến C_* rồi gọi run_cell:
#   C_REL  đường dẫn ô trong results/<path>/   C_WL  w1|w2|w3   C_NET low|medium|high|lossonly
#   C_ENV  mảng KEY=VALUE cho run_wN.sh        C_QLOG/C_CPU/C_TCPINFO/C_PCAP = 1 để bật
run_cell() {
  local dir="$RES/$C_REL" rc=0 start end
  if [[ -e "$dir" ]]; then log "BỎ QUA $C_REL (đã có)"; C_QLOG=0 C_CPU=0 C_TCPINFO=0 C_PCAP=0; return 0; fi
  mkdir -p "$dir"
  log "BẮT ĐẦU $C_REL  net=$C_NET  ${C_ENV[*]}"
  start="$(date -u +%FT%TZ)"
  net_apply "$C_NET"
  snapshot "$dir" before
  local env=("${C_ENV[@]}" "RESULT_DIR=$dir/results")
  if [[ "${C_QLOG:-0}" == 1 ]]; then
    # Chuyển hướng ngay trên server: subshell chạy nền của qlogprobe_ctl.sh giữ stdout.
    rsudo "bash $RLIB/qlogprobe_ctl.sh start $PROBE_PORT $REMOTE_QDIR >/tmp/supp_v2_${PL}_probe.log 2>&1; rc=\$?; cat /tmp/supp_v2_${PL}_probe.log; exit \$rc" >"$dir/qlogprobe_start.log" 2>&1
    env+=(SSH3_QLOG=1 "SSH3_QLOG_DIR=$dir/qlog/client" "SSH3_PORT=$PROBE_PORT" SSH3_PATH=/qlogprobe
          "SSH3_MUX_BIN=$QLOG_BIN" AUTO_BUILD_SSH3_MUX=0)
  fi
  if [[ "${C_CPU:-0}" == 1 ]]; then
    mkdir -p "$dir/cpu"
    bash "$LIB/sampler.sh" start cpu "$dir/cpu/proc_stat_client.txt" /tmp/supp_v2_${PL}_cpu.pid
    remote "bash $RLIB/sampler.sh start cpu /tmp/supp_v2_${PL}_cpu_server.txt /tmp/supp_v2_${PL}_cpu.pid"
  fi
  if [[ "${C_TCPINFO:-0}" == 1 ]]; then
    mkdir -p "$dir/tcpinfo"
    rsudo "bash $RLIB/sampler.sh start tcpinfo /tmp/supp_v2_${PL}_tcpinfo_server.txt /tmp/supp_v2_${PL}_tcpinfo.pid"
  fi
  local srv_pcap=0
  if [[ "${C_PCAP:-0}" == 1 ]]; then
    mkdir -p "$dir/pcap"
    bash "$LIB/sampler.sh" start pcap "$dir/pcap/client_ssh.pcap" /tmp/supp_v2_${PL}_pcap.pid "$IF_C" "host $SRV_HOST and tcp port 22"
    if [[ "$SRV_HAS_TCPDUMP" == 1 ]]; then
      srv_pcap=1
      rsudo "bash $RLIB/sampler.sh start pcap /tmp/supp_v2_${PL}_server_ssh.pcap /tmp/supp_v2_${PL}_pcap.pid $IF_S 'host $SEEN_C and tcp port 22'"
    fi
  fi

  ( cd "$REPO/${C_WL}-mux-tt" && env "${env[@]}" \
      /usr/bin/time -v -o "$dir/time_client.txt" bash "run_${C_WL}.sh" "$CFG/${C_WL}.env" ) \
      >"$dir/run.log" 2>&1 || rc=$?

  if [[ "${C_PCAP:-0}" == 1 ]]; then
    bash "$LIB/sampler.sh" stop pcap /tmp/supp_v2_${PL}_pcap.pid
    sudo chown "$(id -un)" "$dir/pcap/client_ssh.pcap"
    if [[ "$srv_pcap" == 1 ]]; then
      rsudo "bash $RLIB/sampler.sh stop pcap /tmp/supp_v2_${PL}_pcap.pid; chmod 644 /tmp/supp_v2_${PL}_server_ssh.pcap"
      scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_v2_${PL}_server_ssh.pcap" "$dir/pcap/server_ssh.pcap"
      rsudo "rm -f /tmp/supp_v2_${PL}_server_ssh.pcap"
    fi
  fi
  if [[ "${C_TCPINFO:-0}" == 1 ]]; then
    rsudo "bash $RLIB/sampler.sh stop tcpinfo /tmp/supp_v2_${PL}_tcpinfo.pid; gzip -f /tmp/supp_v2_${PL}_tcpinfo_server.txt; chmod 644 /tmp/supp_v2_${PL}_tcpinfo_server.txt.gz"
    scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_v2_${PL}_tcpinfo_server.txt.gz" "$dir/tcpinfo/ss_tin_server.txt.gz"
    rsudo "rm -f /tmp/supp_v2_${PL}_tcpinfo_server.txt.gz"
  fi
  if [[ "${C_CPU:-0}" == 1 ]]; then
    bash "$LIB/sampler.sh" stop cpu /tmp/supp_v2_${PL}_cpu.pid
    remote "bash $RLIB/sampler.sh stop cpu /tmp/supp_v2_${PL}_cpu.pid"
    scp -q "${SSH_OPTS[@]}" "$SRV:/tmp/supp_v2_${PL}_cpu_server.txt" "$dir/cpu/proc_stat_server.txt"
    remote "rm -f /tmp/supp_v2_${PL}_cpu_server.txt"
  fi
  if [[ "${C_QLOG:-0}" == 1 ]]; then
    rsudo "bash $RLIB/qlogprobe_ctl.sh stop $PROBE_PORT $REMOTE_QDIR >/tmp/supp_v2_${PL}_probe.log 2>&1; chmod -R a+rX $REMOTE_QDIR; cat /tmp/supp_v2_${PL}_probe.log" >"$dir/qlogprobe_stop.log" 2>&1 || true
    mkdir -p "$dir/qlog/server"
    scp -q -r "${SSH_OPTS[@]}" "$SRV:$REMOTE_QDIR/." "$dir/qlog/server/" || true
  fi
  snapshot "$dir" after
  end="$(date -u +%FT%TZ)"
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
  "script": "run_supp_v2_next.sh",
  "protocol_version": "v2: 5 trial; W2 20 lan truyen/channel; W1/W3 100 lenh/phim; S1/S2/S4",
  "path": "$PL", "cell": "$C_REL", "workload": "$C_WL", "network": "$C_NET",
  "env": $(printf '%s\n' "${env[@]}" | python3 -c 'import json,sys; print(json.dumps([l.rstrip("\n") for l in sys.stdin]))'),
  "qlog": ${C_QLOG:-0}, "cpu_sampler": ${C_CPU:-0}, "tcpinfo_sampler": ${C_TCPINFO:-0},
  "pcap_client": ${C_PCAP:-0}, "pcap_server": $srv_pcap,
  "client": "$(hostname) $IF_C $SRC_C", "client_seen_by_server": "$SEEN_C", "server": "$SRV $IF_S",
  "start_utc": "$start", "end_utc": "$end", "harness_exit": $rc, "exit_note": "$note",
  "trials_completed": $done_n, "trials_total": $total_n,
}, open("$dir/run_info.json", "w"), indent=2, ensure_ascii=False)
EOF
  mkdir -p "$(dirname "$MANIFEST")"
  [[ -f "$MANIFEST" ]] || echo "path,experiment,cell,workload,network,protocols,scenarios,editors,trials_per_combination,samples_per_stream,qlog,cpu,tcpinfo,pcap_client,pcap_server,start_utc,end_utc,harness_exit,exit_note,trials_completed,trials_total" >"$MANIFEST"
  kv() { printf '%s\n' "${env[@]}" | sed -n "s/^$1=//p" | tail -1 | tr ',' ';'; }
  echo "$PL,${C_REL%%/*},$C_REL,$C_WL,$C_NET,$(kv PROTOCOLS),$(kv SCENARIOS),$(kv EDITORS),$(kv TRIALS_PER_COMBINATION),$(kv SAMPLES_PER_STREAM_PER_TRIAL),${C_QLOG:-0},${C_CPU:-0},${C_TCPINFO:-0},${C_PCAP:-0},$srv_pcap,$start,$end,$rc,$note,$done_n,$total_n" >>"$MANIFEST"
  log "XONG $C_REL  exit=$rc ($note)  trial=$done_n/$total_n"
  C_QLOG=0 C_CPU=0 C_TCPINFO=0 C_PCAP=0
}

W2_SCEN=(W2-S1 W2-S2 W2-S4)

# Q. qlog SSH3 cho W2 ở cả ba profile (số mất gói khai báo, mất gói giả, PTO, cwnd).
q_qlog() {
  local p sc
  for p in "${PROFILES[@]}"; do
    for sc in "${W2_SCEN[@]}"; do
      C_REL="Q_qlog_W2/$sc/$p" C_WL=w2 C_NET="$p" C_QLOG=1
      C_ENV=(PROTOCOLS=ssh3 "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "SAMPLES_PER_STREAM_PER_TRIAL=$W2_SAMPLES")
      run_cell
    done
  done
}

# E1. Có jitter (medium gốc) so với không jitter (tc trực tiếp, cùng tbf/delay, loss 1.5%).
# Độ trễ: SSH và SSH3 xen kẽ trong một lịch, binary chính, không qlog. qlog nhánh medium = Q/medium.
e1() {
  local arm net sc
  for arm in medium_jitter4ms_loss1.5_control:medium nojitter_loss1.5:lossonly; do
    net="${arm#*:}"; arm="${arm%%:*}"
    for sc in "${W2_SCEN[@]}"; do
      C_REL="E1_loss_only_no_jitter/$arm/$sc/latency_ssh_vs_ssh3" C_WL=w2 C_NET="$net"
      C_ENV=(PROTOCOLS=ssh3,ssh "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "SAMPLES_PER_STREAM_PER_TRIAL=$W2_SAMPLES")
      run_cell
      if [[ "$net" == lossonly ]]; then
        C_REL="E1_loss_only_no_jitter/$arm/$sc/qlog_ssh3" C_WL=w2 C_NET="$net" C_QLOG=1
        C_ENV=(PROTOCOLS=ssh3 "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "SAMPLES_PER_STREAM_PER_TRIAL=$W2_SAMPLES")
        run_cell
      fi
    done
  done
}

# E2. tcp_info của SSH (ss -tin ở server cho cổng 22), ba profile.
e2() {
  local p sc
  for p in "${PROFILES[@]}"; do
    for sc in "${W2_SCEN[@]}"; do
      C_REL="E2_ssh_tcp_info/$p/$sc" C_WL=w2 C_NET="$p" C_TCPINFO=1
      C_ENV=(PROTOCOLS=ssh "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "SAMPLES_PER_STREAM_PER_TRIAL=$W2_SAMPLES")
      run_cell
    done
  done
}

# E3. CPU từng nhân (/proc/stat mỗi 1 s ở hai đầu), profile low, SSH rồi SSH3.
e3() {
  local sc proto
  for sc in "${W2_SCEN[@]}"; do
    for proto in ssh ssh3; do
      C_REL="E3_cpu_per_core_${PROFILES[0]/none/real_internet}/$sc/$proto" C_WL=w2 C_NET="${PROFILES[0]}" C_CPU=1
      C_ENV=("PROTOCOLS=$proto" "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "SAMPLES_PER_STREAM_PER_TRIAL=$W2_SAMPLES")
      run_cell
    done
  done
}

# E4. Phục hồi bằng timer theo kết nối, profile high. SSH: ss -tin + pcap; SSH3: qlog.
# pcap SSH của W3 + mốc đồng hồ trong snapshots/ là dữ liệu cho E5 (echo Vim/Nano theo phím).
e4() {   # $1 = profile (mặc định high; đường cloud luôn là none)
  local sc wl prof="${1:-high}"
  for sc in W1-S1 W1-S2 W1-S4 W3-I1 W3-I2 W3-I4; do
    wl="$(tr '[:upper:]' '[:lower:]' <<<"${sc%%-*}")"
    local extra=()
    [[ "$wl" == w3 ]] && extra=(EDITORS=vim,nano)
    local hp="$prof"; [[ "$PL" == path3_cloud ]] && hp=none
    C_REL="E4_timer_recovery_per_socket_${hp/none/real_internet}/$sc/ssh" C_WL="$wl" C_NET="$hp" C_TCPINFO=1 C_PCAP=1
    C_ENV=(PROTOCOLS=ssh "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "${extra[@]}")
    run_cell
    C_REL="E4_timer_recovery_per_socket_${hp/none/real_internet}/$sc/ssh3_qlog" C_WL="$wl" C_NET="$hp" C_QLOG=1
    C_ENV=(PROTOCOLS=ssh3 "SCENARIOS=$sc" "TRIALS_PER_COMBINATION=$TRIALS" "${extra[@]}")
    run_cell
  done
}

PROFILES=(low medium high)
[[ "$PL" == path3_cloud ]] && PROFILES=(none)

# W4. Tương tác dưới tải nền (CMD/OUTPUT/MIX × Vim/Nano), 5 trial mỗi tổ hợp.
#   ssh      : CPU từng nhân hai đầu + ss -tin ở server
#   ssh3     : CPU từng nhân hai đầu (binary chính, không qlog)
#   ssh3_qlog: qlog hai đầu (riêng, vì qlog làm chậm)
w4() {
  local p
  for p in "${PROFILES[@]}"; do
    C_REL="W4_interactive_under_load/$p/ssh" C_WL=w4 C_NET="$p" C_CPU=1 C_TCPINFO=1
    C_ENV=(PROTOCOLS=ssh "TRIALS_PER_COMBINATION=$TRIALS")
    run_cell
    C_REL="W4_interactive_under_load/$p/ssh3" C_WL=w4 C_NET="$p" C_CPU=1
    C_ENV=(PROTOCOLS=ssh3 "TRIALS_PER_COMBINATION=$TRIALS")
    run_cell
    C_REL="W4_interactive_under_load/$p/ssh3_qlog" C_WL=w4 C_NET="$p" C_QLOG=1
    C_ENV=(PROTOCOLS=ssh3 "TRIALS_PER_COMBINATION=$TRIALS")
    run_cell
  done
}

# Smoke-test: mỗi loại ô một lần, 1 trial, cỡ nhỏ. Dùng với SUPP_RESULTS_ROOT riêng.
smoke() {
  local p="${PROFILES[0]}"
  C_REL="smoke/E4_W1-S1/ssh" C_WL=w1 C_NET="$p" C_TCPINFO=1 C_PCAP=1
  C_ENV=(PROTOCOLS=ssh SCENARIOS=W1-S1 TRIALS_PER_COMBINATION=1 SAMPLES_PER_STREAM_PER_TRIAL=10); run_cell
  C_REL="smoke/E4_W1-S1/ssh3_qlog" C_WL=w1 C_NET="$p" C_QLOG=1
  C_ENV=(PROTOCOLS=ssh3 SCENARIOS=W1-S1 TRIALS_PER_COMBINATION=1 SAMPLES_PER_STREAM_PER_TRIAL=10); run_cell
  C_REL="smoke/E4_W3-I1/ssh" C_WL=w3 C_NET="$p" C_TCPINFO=1 C_PCAP=1
  C_ENV=(PROTOCOLS=ssh SCENARIOS=W3-I1 EDITORS=vim TRIALS_PER_COMBINATION=1); run_cell
  C_REL="smoke/Q_W2-S1" C_WL=w2 C_NET="$p" C_QLOG=1
  C_ENV=(PROTOCOLS=ssh3 SCENARIOS=W2-S1 TRIALS_PER_COMBINATION=1 SAMPLES_PER_STREAM_PER_TRIAL=3); run_cell
  C_REL="smoke/E3_W2-S1_ssh3" C_WL=w2 C_NET="$p" C_CPU=1
  C_ENV=(PROTOCOLS=ssh3 SCENARIOS=W2-S1 TRIALS_PER_COMBINATION=1 SAMPLES_PER_STREAM_PER_TRIAL=3); run_cell
  C_REL="smoke/W4/ssh" C_WL=w4 C_NET="$p" C_CPU=1 C_TCPINFO=1
  C_ENV=(PROTOCOLS=ssh SCENARIOS=W4-CMD EDITORS=vim TRIALS_PER_COMBINATION=1); run_cell
  C_REL="smoke/W4/ssh3_qlog" C_WL=w4 C_NET="$p" C_QLOG=1
  C_ENV=(PROTOCOLS=ssh3 SCENARIOS=W4-CMD EDITORS=vim TRIALS_PER_COMBINATION=1); run_cell
}

cleanup() {
  if [[ "$PL" != path3_cloud ]]; then
    bash "$REPO/set_network.sh" "$IF_C" clear >/dev/null 2>&1 || true
    rsudo "bash $RLIB/set_network.sh $IF_S clear" >/dev/null 2>&1 || true
  fi
  rsudo "bash $RLIB/qlogprobe_ctl.sh stop $PROBE_PORT $REMOTE_QDIR >/dev/null 2>&1" >/dev/null 2>&1 || true
}

mkdir -p "$RES"
C_QLOG=0 C_CPU=0 C_TCPINFO=0 C_PCAP=0
log "client $(hostname) $IF_C $SRC_C | server $SRV $IF_S | tcpdump_server=$SRV_HAS_TCPDUMP"
[[ -x "$QLOG_BIN" ]] || { echo "Thiếu client chẩn đoán $QLOG_BIN" >&2; exit 2; }
rsudo true || { echo "Không chạy được sudo trên server (đặt SRV_SUDO_PW?)" >&2; exit 2; }
push_lib
trap cleanup EXIT
case "${1:-}" in
  smoke) smoke ;;
  W4) w4 ;; Q) q_qlog ;; E2) e2 ;; E3) e3 ;; E4) e4 high ;;
  E4LM) [[ "$PL" == path3_cloud ]] && { echo "E4LM cần netem" >&2; exit 2; }; e4 low; e4 medium ;;
  E1) [[ "$PL" == path3_cloud ]] && { echo "E1 cần netem, không áp dụng cho đường cloud" >&2; exit 2; }; e1 ;;
  cloud_all) [[ "$PL" == path3_cloud ]] || { echo "cloud_all chỉ dành cho path3_cloud" >&2; exit 2; }
             e4; q_qlog; e2; e3; w4 ;;
  clear) ;;
  *) sed -n '2,15p' "$0"; exit 2 ;;
esac
log "HOÀN TẤT ${1:-}"
