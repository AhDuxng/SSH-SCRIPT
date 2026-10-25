#!/usr/bin/env bash
# Các lần chạy bổ sung NGẮN cho bài báo (08/10/2026). Chỉ để lấy số liệu minh chứng,
# không thay số liệu chính.
#
# Chạy TRÊN MÁY CLIENT của đường đo, trong ~/SSH-SCRIPT, sau khi đã chép config:
#   ENV=experiment_envs/pi-100.72.249.11_to_pc-192.168.2.101
#   for w in w2 w3; do cp "$ENV/$w-mux-tt.env" "$w-mux-tt/config.env"; done
#
# Lệnh con:
#   qlog  <profile...>   W2-S4, SSH3, 4 trial x 10 lần truyền/channel, qlog ở client và server
#   qlog-real            như trên nhưng KHÔNG đặt netem (dùng cho đường Internet thật)
#   cpu   [profile]      W2-S1, SSH rồi SSH3, đọc /proc/stat và CPU tiến trình ở hai đầu
#   echo  [profile]      W3-I1, SSH, Vim rồi Nano, 1 trial, tcpdump ở client
#   clear                gỡ netem ở hai đầu
#
# Biến môi trường:
#   LABEL       thư mục kết quả của đường đo trong mỗi workload (mặc định pi_runs_LAN)
#   PROBE_PORT  cổng UDP của ssh3-server có qlog (mặc định 4433)
#   QLOG_SCENARIO  kịch bản W2 cho qlog (mặc định W2-S4 -> qlog/; W2-S1 -> qlog_s1/, W2-S2 -> qlog_s2/)
#
# An toàn:
#   - Không lưu và không đọc mật khẩu. Mỗi khi sudo hỏi, bạn tự gõ.
#   - Không sửa set_network.sh (chỉ gọi nó, và chép nguyên bản sang /tmp của server).
#   - Không ghi vào stream_mux/bin/.
#   - Không ghi đè kết quả cũ: dừng lại nếu thư mục đích đã tồn tại.
set -euo pipefail

export PATH="$PATH:/usr/sbin:/sbin"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO"
HERE="$REPO/tools/sample_runs"

cfg() { sed -n "s/^$1=//p" "$2" | tail -1 | tr -d '"'"'"''; }
W2CFG=w2-mux-tt/config.env
W3CFG=w3-mux-tt/config.env
[[ -f "$W2CFG" ]] || { echo "Thiếu $W2CFG" >&2; exit 2; }
SRV_USER="$(cfg SERVER_USER "$W2CFG")"
SRV_HOST="$(cfg SERVER_HOST "$W2CFG")"
SRV="$SRV_USER@$SRV_HOST"
SSH_OPTS=(-o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR)
PROBE_PORT="${PROBE_PORT:-4433}"
REMOTE_QDIR=/tmp/ssh3-qlogprobe
LABEL="${LABEL:-pi_runs_LAN}"
PY="$(cfg PYTHON_BIN "$W2CFG")"; PY="${PY:-python3}"

route_field() { ip -o route get "$1" | awk -v f="$2" '{for(i=1;i<=NF;i++) if($i==f) print $(i+1)}' | head -1; }
IF_C="$(route_field "$SRV_HOST" dev)"
SRC_C="$(route_field "$SRV_HOST" src)"
IF_S="$(ssh "${SSH_OPTS[@]}" "$SRV" "ip -o route get $SRC_C" | awk '{for(i=1;i<=NF;i++) if($i=="dev") print $(i+1)}' | head -1)"
echo "[plan] client $(hostname) iface=$IF_C src=$SRC_C | server $SRV iface=$IF_S | LABEL=$LABEL"

RPATH='PATH="$PATH:/usr/sbin:/sbin";'
remote() { ssh "${SSH_OPTS[@]}" "$SRV" "$RPATH $*"; }
remote_tty() { ssh -t "${SSH_OPTS[@]}" "$SRV" "$RPATH $*"; }

net_both() {   # $1 = low|medium|high|clear
  echo "[net] $1 ở client ($IF_C)"
  bash ./set_network.sh "$IF_C" "$1"
  scp -q "${SSH_OPTS[@]}" set_network.sh "$SRV:/tmp/set_network.sh"
  echo "[net] $1 ở server ($IF_S)"
  remote_tty "bash /tmp/set_network.sh $IF_S $1"
}

fresh_dir() {  # dừng nếu thư mục đã tồn tại, để không ghi đè dữ liệu cũ
  if [[ -e "$1" ]]; then echo "[stop] $1 đã tồn tại. Đổi tên hoặc chuyển nó đi rồi chạy lại." >&2; exit 6; fi
  mkdir -p "$1"
}

probe() {      # $1 = start|stop
  scp -q "${SSH_OPTS[@]}" "$HERE/qlogprobe_ctl.sh" "$SRV:/tmp/qlogprobe_ctl.sh"
  remote_tty "bash /tmp/qlogprobe_ctl.sh $1 $PROBE_PORT $REMOTE_QDIR"
}

qlog_one() {   # $1 = profile hoặc real
  local profile="$1" rc=0 scen="${QLOG_SCENARIO:-W2-S4}" sub=qlog
  [[ "$scen" == W2-S4 ]] || sub="qlog_$(tr '[:upper:]' '[:lower:]' <<<"${scen#W2-}")"
  local out="$LABEL/$sub/$1"
  fresh_dir "w2-mux-tt/$out"
  [[ "$profile" == real ]] || net_both "$profile"
  probe start
  (
    cd w2-mux-tt
    SSH3_QLOG=1 SSH3_QLOG_DIR="$out/client" SSH3_PORT="$PROBE_PORT" SSH3_PATH=/qlogprobe \
    PROTOCOLS=ssh3 SCENARIOS="$scen" TRIALS_PER_COMBINATION=4 SAMPLES_PER_STREAM_PER_TRIAL=10 \
    RESULT_DIR="$out/results" bash run_w2.sh config.env 2>&1 | tee "$out/run.log"
  ) || rc=$?
  probe stop
  mkdir -p "w2-mux-tt/$out/server"
  rsync -az -e "ssh ${SSH_OPTS[*]}" "$SRV:$REMOTE_QDIR/" "w2-mux-tt/$out/server/" \
    || scp -q -r "${SSH_OPTS[@]}" "$SRV:$REMOTE_QDIR/." "w2-mux-tt/$out/server/"
  remote "tc -s qdisc show dev $IF_S" > "w2-mux-tt/$out/tc_server.txt" 2>&1 || true
  tc -s qdisc show dev "$IF_C" > "w2-mux-tt/$out/tc_client.txt" 2>&1 || true
  ( cd w2-mux-tt && "$PY" tools/analyze_qlog_streams.py "$out/server" > "$out/analyze_qlog_streams_server.txt" 2>&1 ) || true
  echo "[qlog] $profile xong (mã thoát run_w2 = $rc). Kết quả: w2-mux-tt/$out"
}

proc_cpu() {   # in tổng jiffies của dòng cpu trong /proc/stat: user nice system idle iowait irq softirq steal
  head -1 /proc/stat
}
SRV_CPU_CMD='head -1 /proc/stat; for u in ssh3-server ssh3; do p=$(systemctl show -p MainPID --value $u.service 2>/dev/null); [ -n "$p" ] && [ "$p" != 0 ] && { echo "ssh3pid $p $(cut -d" " -f14-17 /proc/$p/stat)"; break; }; done; p=$(pgrep -o -x sshd); [ -n "$p" ] && echo "sshdpid $p $(cut -d" " -f14-17 /proc/$p/stat)"; getconf CLK_TCK; nproc'

cpu_run() {    # $1 = profile (mặc định low)
  local profile="${1:-low}" proto
  local out="$LABEL/cpu/$profile"
  fresh_dir "w2-mux-tt/$out"
  net_both "$profile"
  for proto in ssh ssh3; do
    {
      echo "# $proto $(date -u +%FT%TZ) before"; echo "[client]"; proc_cpu; nproc; echo "[server]"; remote "$SRV_CPU_CMD"
    } > "w2-mux-tt/$out/cpu_${proto}_before.txt"
    (
      cd w2-mux-tt
      export PROTOCOLS="$proto" SCENARIOS=W2-S1 TRIALS_PER_COMBINATION=2 SAMPLES_PER_STREAM_PER_TRIAL=50
      timer=()
      [[ -x /usr/bin/time ]] && timer=(/usr/bin/time -v -o "$out/time_client_${proto}.txt")
      RESULT_DIR="$out/$proto" "${timer[@]}" bash run_w2.sh config.env 2>&1 | tee "$out/run_${proto}.log"
    ) || true
    {
      echo "# $proto $(date -u +%FT%TZ) after"; echo "[client]"; proc_cpu; nproc; echo "[server]"; remote "$SRV_CPU_CMD"
    } > "w2-mux-tt/$out/cpu_${proto}_after.txt"
  done
  net_both clear
  echo "[cpu] xong. Kết quả: w2-mux-tt/$out"
}

echo_run() {   # $1 = profile (mặc định low)
  local profile="${1:-low}" ed tpid
  local out="$LABEL/echo_bytes/$profile"
  [[ -f "$W3CFG" ]] || { echo "Thiếu $W3CFG" >&2; exit 2; }
  command -v tcpdump >/dev/null || { echo "Cần tcpdump trên client: sudo apt install tcpdump" >&2; exit 2; }
  fresh_dir "w3-mux-tt/$out"
  net_both "$profile"
  sudo -v
  for ed in vim nano; do
    mkdir -p "w3-mux-tt/$out/$ed"
    sudo tcpdump -i "$IF_C" -s 128 -n -w "w3-mux-tt/$out/$ed/ssh_client.pcap" "host $SRV_HOST and tcp port 22" &
    tpid=$!
    sleep 2
    (
      cd w3-mux-tt
      PROTOCOLS=ssh SCENARIOS=W3-I1 EDITORS="$ed" TRIALS_PER_COMBINATION=1 \
      RESULT_DIR="$out/$ed/results" bash run_w3.sh config.env 2>&1 | tee "$out/$ed/run.log"
    ) || true
    sleep 1
    sudo kill -INT "$tpid" 2>/dev/null || true
    wait "$tpid" 2>/dev/null || true
    sudo chown "$(id -un)" "w3-mux-tt/$out/$ed/ssh_client.pcap" || true
  done
  net_both clear
  echo "[echo] xong. Kết quả: w3-mux-tt/$out"
}

sub="${1:-}"; shift || true
case "$sub" in
  qlog)      [[ $# -gt 0 ]] || set -- low medium high
             for p in "$@"; do qlog_one "$p"; done
             net_both clear ;;
  qlog-real) qlog_one real ;;
  cpu)       cpu_run "${1:-low}" ;;
  echo)      echo_run "${1:-low}" ;;
  clear)     net_both clear ;;
  *) sed -n '2,25p' "$0"; exit 2 ;;
esac
