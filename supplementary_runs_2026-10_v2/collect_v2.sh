#!/usr/bin/env bash
# Chạy TRÊN MAC: in tiến độ của ba máy chạy đo và kéo kết quả về results/ (chỉ thêm, không xoá).
#   SSHPW=<mật khẩu Pi> bash collect_v2.sh
# Mật khẩu chỉ dùng qua SSH_ASKPASS trong phiên này, không ghi ra đĩa.
# Chỉ kéo đơn vị (thí nghiệm × profile × đường) đã đủ mọi ô, theo units_v2.py.
#   Pi1 100.76.167.75 : path1_main, path3_cloud      (Tailscale, mật khẩu)
#   Pi2 192.168.2.100 : path2_second                  (đi qua pc1 bằng cáp LAN, khoá của pc1)
#   pc1 100.106.52.7  : path2_second_agent (AI agent) (khoá của Mac)
set -uo pipefail
SUPP="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RES="$SUPP/results"; mkdir -p "$RES/manifests"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
printf '#!/bin/sh\nprintf "%%s\\n" "$SSHPW"\n' >"$TMP/askpass"; chmod 700 "$TMP/askpass"
export SSH_ASKPASS="$TMP/askpass" SSH_ASKPASS_REQUIRE=force DISPLAY=:0
O=(-o ConnectTimeout=20 -o ServerAliveInterval=10 -o ServerAliveCountMax=3)
PC1=trungnt@100.106.52.7; PI1=trungnt@100.76.167.75; PI2=trungnt@192.168.2.100
R=SSH-SCRIPT/supplementary_runs_2026-10_v2/results

# macOS không có `timeout`: chạy lệnh với giới hạn giây, quá hạn thì giết (tránh treo cả lượt kiểm tra).
lim() {
  local s="$1"; shift
  "$@" & local pid=$!
  ( sleep "$s"; kill "$pid" 2>/dev/null ) & local w=$!
  wait "$pid"; local rc=$?
  kill "$w" 2>/dev/null; wait "$w" 2>/dev/null
  return $rc
}

pull() {   # $1 nguồn "host:thư mục", $2 tên máy, $3... nhãn đường (path1_main path3_cloud | path2_second | agent)
  # CHỈ kéo các đơn vị (thí nghiệm × profile × đường) đã đủ mọi ô; ô dở dang để nguyên trên máy đo.
  local src="$1" name="$2" host="${1%%:*}" dir="${1#*:}" i; shift 2
  lim 60 ssh "${O[@]}" "$host" "test -d $dir" </dev/null 2>/dev/null || { echo "(chưa có $src)"; return 0; }
  lim 120 ssh "${O[@]}" "$host" "cd $dir && find . -name run_info.json" </dev/null >"$TMP/$name.done" 2>/dev/null || return 0
  : >"$TMP/$name.files"
  for lab in "$@"; do python3 "$SUPP/units_v2.py" "$lab" "$TMP/$name.done" >>"$TMP/$name.files"; done
  echo "$name: $(wc -l <"$TMP/$name.done" | tr -d ' ') ô đã xong trên máy, $(wc -l <"$TMP/$name.files" | tr -d ' ') ô thuộc đơn vị đã đủ -> kéo"
  [[ -s "$TMP/$name.files" ]] || return 0
  for i in 1 2 3 4 5 6 7 8; do
    lim 900 rsync -a -r --partial --timeout=30 -e "ssh ${O[*]}" --files-from="$TMP/$name.files" "$src/" "$RES/" </dev/null && break
    sleep 5
  done
  for m in manifest.csv manifest_agent.csv; do
    lim 120 rsync -a --timeout=30 -e "ssh ${O[*]}" "$src/$m" "$RES/manifests/${name}_$m" </dev/null 2>/dev/null || true
  done
}

echo "=== Tiến độ ($(date '+%F %T'))"
lim 120 ssh "${O[@]}" $PI1 'for f in /var/tmp/supp_v2_chain_pi1.log /var/tmp/supp_v2_path1.log /var/tmp/supp_v2_path1_W4.log /var/tmp/supp_v2_path3.log /var/tmp/supp_v2_chain_pi1b.log /var/tmp/supp_v2_path1_E4LM.log; do [ -f $f ] && { echo "-- Pi1 $f"; grep -E "XONG|HOÀN TẤT|chain" $f | tail -2; }; done; pgrep -fa "[r]un_supp_v2" | cut -c1-90' </dev/null 2>&1
lim 120 ssh "${O[@]}" -o BatchMode=yes $PC1 "ssh -o BatchMode=yes -o ConnectTimeout=10 $PI2 'for f in /var/tmp/supp_v2_chain_pi2.log /var/tmp/supp_v2_path2.log /var/tmp/supp_v2_path2_W4.log /var/tmp/supp_v2_chain_pi2b.log /var/tmp/supp_v2_path2_E4LM.log; do [ -f \$f ] && { echo \"-- Pi2 \$f\"; grep -E \"XONG|HOÀN TẤT|chain\" \$f | tail -2; }; done; pgrep -fa \"[r]un_supp_v2\" | cut -c1-90'; for f in /var/tmp/supp_v2_chain_pc1.log /var/tmp/supp_v2_agent.log; do [ -f \$f ] && { echo \"-- pc1 \$f\"; grep -E \"XONG|HOÀN TẤT|chain\" \$f | tail -2; }; done" </dev/null 2>&1

echo "=== Kéo kết quả"
pull "$PI1:$R" pi1 path1_main path3_cloud
# Pi2: pc1 sao chép qua cáp LAN trước, Mac kéo từ pc1
lim 900 ssh "${O[@]}" -o BatchMode=yes $PC1 "mkdir -p /tmp/supp_v2_mirror_pi2 && timeout 840 rsync -a --timeout=60 -e 'ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=10' $PI2:$R/ /tmp/supp_v2_mirror_pi2/" </dev/null || echo "(sao chép Pi2 -> pc1 chưa xong lần này)"
pull "$PC1:/tmp/supp_v2_mirror_pi2" pi2 path2_second
pull "$PC1:$R" pc1 agent
du -sh "$RES"
find "$RES" -name run_info.json | wc -l | xargs echo "Số ô đã có trên Mac:"
