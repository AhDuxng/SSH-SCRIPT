#!/usr/bin/env bash
# Chạy TRÊN MAC: tiến độ lần chạy lại đường cloud từ Pi 100.72.249.11 (24/10/2026, Wi-Fi PHENIKAA-UNI) và kéo về
# cloud_rerun_pi11_20261024/ CHỈ phần đã xong trọn (main/wN khi log có "XONG main/wN"; v2 khi xong cả phần).
#   SSHPW=<mật khẩu Pi> bash tools/collect_cloud_pi11.sh
set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"; DST="$ROOT/cloud_rerun_pi11_20261024"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
printf '#!/bin/sh\nprintf "%%s\\n" "$SSHPW"\n' >"$TMP/a"; chmod 700 "$TMP/a"
export SSH_ASKPASS="$TMP/a" SSH_ASKPASS_REQUIRE=force DISPLAY=:0
H=trungnt@100.72.249.11; O=(-o ConnectTimeout=20 -o ServerAliveInterval=10 -o ServerAliveCountMax=3)
lim() { local s="$1"; shift; "$@" & local p=$!; ( sleep "$s"; kill "$p" 2>/dev/null ) & local w=$!; wait "$p"; local rc=$?; kill "$w" 2>/dev/null; wait "$w" 2>/dev/null; return $rc; }
echo "=== Tiến độ ($(date '+%F %T'))"
L="$(lim 60 ssh "${O[@]}" $H 'cat /var/tmp/cloud_chain_pi11_20261024.log; pgrep -f "[c]loud_chain_pi11_20261024.sh" >/dev/null && echo "(đang chạy)" || echo "(KHÔNG còn chạy)"; grep -E "XONG|BẮT ĐẦU" ~/SSH-SCRIPT/cloud_rerun_pi11_20261024/v2_path3_cloud.log 2>/dev/null | tail -2' </dev/null)"
printf '%s\n' "$L" | tail -12
mkdir -p "$DST/main"
pull() { for i in 1 2 3 4 5 6; do lim 1800 rsync -a --partial --timeout=60 -e "ssh ${O[*]}" "$H:$1" "$2" </dev/null && return 0; sleep 10; done; return 1; }
for w in w1 w2 w3 w4; do
  if printf '%s\n' "$L" | grep -q "XONG main/$w "; then
    pull "SSH-SCRIPT/cloud_rerun_pi11_20261024/main/$w/" "$DST/main/$w/" && pull "SSH-SCRIPT/cloud_rerun_pi11_20261024/main/$w.log" "$DST/main/" && echo "main/$w: đã kéo"
  else echo "main/$w: chưa xong"; fi
done
if printf '%s\n' "$L" | grep -q "XONG v2 path3_cloud"; then
  mkdir -p "$DST/v2_path3_cloud"
  pull "SSH-SCRIPT/supplementary_runs_2026-10_v2/results/path3_cloud/" "$DST/v2_path3_cloud/" && pull "SSH-SCRIPT/cloud_rerun_pi11_20261024/v2_path3_cloud.log" "$DST/" && echo "v2 path3_cloud: đã kéo"
else echo "v2 path3_cloud: chưa xong"; fi
lim 60 rsync -a -e "ssh ${O[*]}" "$H:/var/tmp/cloud_chain_pi11_20261024.log" "$DST/" </dev/null 2>/dev/null
du -sh "$DST" 2>/dev/null
