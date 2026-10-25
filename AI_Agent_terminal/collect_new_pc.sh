#!/usr/bin/env bash
# Chạy TRÊN MAC: in tiến độ AI agent trên PC mới và kéo về results-new-pc/ CHỈ những profile đã đủ w1–w4.
#   SSHPW=<mật khẩu netpc> bash collect_new_pc.sh      (mật khẩu chỉ dùng qua SSH_ASKPASS, không ghi ra đĩa)
set -uo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
printf '#!/bin/sh\nprintf "%%s\\n" "$SSHPW"\n' >"$TMP/askpass"; chmod 700 "$TMP/askpass"
export SSH_ASKPASS="$TMP/askpass" SSH_ASKPASS_REQUIRE=force DISPLAY=:0
H=netpc@100.105.127.71; R=SSH-SCRIPT/AI_Agent_terminal/results-new-pc
O=(-o ConnectTimeout=20 -o ServerAliveInterval=10 -o ServerAliveCountMax=3)
lim() { local s="$1"; shift; "$@" & local p=$!; ( sleep "$s"; kill "$p" 2>/dev/null ) & local w=$!; wait "$p"; local rc=$?; kill "$w" 2>/dev/null; wait "$w" 2>/dev/null; return $rc; }

echo "=== Tiến độ ($(date '+%F %T'))"
lim 60 ssh "${O[@]}" $H 'grep -E "BẮT ĐẦU|XONG|HOÀN TẤT|HỎNG" /var/tmp/newpc_run.log | tail -4; pgrep -f "[r]un_new_pc.sh" >/dev/null && echo "(đang chạy)" || echo "(KHÔNG còn chạy)"; tail -c 300 $(ls -t ~/SSH-SCRIPT/AI_Agent_terminal/results-new-pc/*/*/instrumentation/run.log 2>/dev/null | head -1) 2>/dev/null | tr -d "\r" | tail -2 | cut -c1-160' </dev/null
done_list="$(lim 60 ssh "${O[@]}" $H "cd $R 2>/dev/null && ls */*/instrumentation/run_info.json 2>/dev/null" </dev/null)"
for p in low medium high; do
  n=$(printf '%s\n' "$done_list" | grep -c "^$p/w[1-4]/")
  if [[ "$n" -eq 4 ]]; then
    for i in 1 2 3 4 5 6; do
      lim 1800 rsync -a --partial --timeout=60 -e "ssh ${O[*]}" "$H:$R/$p/" "$HERE/results-new-pc/$p/" </dev/null && { echo "profile $p: đủ 4/4 -> đã kéo"; break; }
      sleep 10
    done
  else
    echo "profile $p: $n/4 ô xong -> chưa kéo"
  fi
done
du -sh "$HERE/results-new-pc" 2>/dev/null
