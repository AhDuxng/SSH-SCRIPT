# W2 không loss và đường thật: dữ liệu chờ ở đâu phía client SSH3?
# Với mỗi lượt truyền 100 KiB (đủ nội dung) của SSH3 trong Q_qlog_W2:
#   A = thời gian từ gói đầu đến gói cuối mang STREAM frame của stream đó trong qlog client
#       (transport:packet_received, quic-go ghi sau khi giải mã gói), trong cửa sổ
#       [send_time, last_byte_time + 1 ms] của lượt truyền;
#   B = completion_latency_ms − first_byte_latency_ms của script đo (results/transfers.csv).
# Ghi analysis/tables/V2_qlog_client_wait.csv. Chạy: python3 analysis/qlog_client_wait_v2.py
from __future__ import annotations

import glob
import json
import os
import re
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
CELLS = (("path2_second", "low"), ("path1_main", "low"), ("path3_cloud", None))


def main() -> int:
    rows = []
    for path, profile in CELLS:
        for scenario in ("W2-S1", "W2-S2", "W2-S4"):
            cell = ROOT / "results" / path / "Q_qlog_W2" / scenario
            prof = profile or sorted(os.listdir(cell))[0]
            cell = cell / prof
            t = pd.read_csv(cell / "results" / "transfers.csv")
            t = t[(t.protocol == "ssh3") & (t.content_complete == 1)]
            b = t.completion_latency_ms - t.first_byte_latency_ms
            a = []
            for f in sorted(glob.glob(str(cell / "qlog" / "client" / "*.sqlog"))):
                tag = re.match(r"(o\d+_ssh3_w2-s\d_r\d+)", os.path.basename(f)).group(1)
                ref, ev = None, {}
                for line in open(f, errors="replace"):
                    if ref is None and '"reference_time"' in line:
                        ref = json.loads(line)["trace"]["common_fields"]["reference_time"]
                        continue
                    if '"transport:packet_received"' not in line:
                        continue
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    for x in e["data"].get("frames", []):
                        if x.get("frame_type") == "stream" and x.get("length", 0) > 0:
                            ev.setdefault(int(x["stream_id"]), []).append(ref + e["time"])
                for _, r in t[t.trial_tag == tag].iterrows():
                    arr = np.array(ev.get(int(r.transport_stream_id), []))
                    w = arr[(arr >= r.send_time_ns / 1e6) & (arr <= r.last_byte_time_ns / 1e6 + 1.0)]
                    if len(w) >= 40:
                        a.append(w[-1] - w[0])
            rows.append(dict(path=path, profile=prof, scenario=scenario, transfers=len(b), matched=len(a),
                             qlog_first_to_last_packet_ms=np.mean(a), script_first_to_last_byte_ms=b.mean()))
    out = ROOT / "analysis" / "tables" / "V2_qlog_client_wait.csv"
    pd.DataFrame(rows).to_csv(out, index=False, float_format="%.2f")
    print(pd.DataFrame(rows).round(2).to_string())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
