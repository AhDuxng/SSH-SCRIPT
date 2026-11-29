"""Khoảng tin cậy 95% của ΔM = (SSH3 − SSH)/SSH × 100 cho các ô bổ sung v2 có cả SSH và SSH3
trong cùng một lượt chạy (block). Cùng phương pháp với tools/figures/delta_ci.py:
rút block có hoàn lại, block mang theo cả trial SSH và trial SSH3 của nó, tính lại ΔM từ mean
của các mẫu đã rút, lấy phân vị 2.5 và 97.5 của 2000 giá trị.

Đầu ra: analysis/tables/V2_delta_block_ci.csv (chỉ thêm file mới, không đổi các bảng V2_* khác).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "results"
OUT = ROOT / "analysis" / "tables" / "V2_delta_block_ci.csv"
ROUNDS = 2000
SEED = 20261008
FILES = {"w1": ("samples.csv", "latency_ms"), "w2": ("transfers.csv", "completion_latency_ms"),
         "w3": ("keystrokes.csv", "latency_ms")}


def main() -> int:
    rng = np.random.default_rng(SEED)
    rows = []
    for info_path in sorted(RES.glob("path*/**/run_info.json")):
        info = json.loads(info_path.read_text())
        wl = info.get("workload")
        if wl not in FILES:
            continue
        name, col = FILES[wl]
        f = info_path.parent / "results" / name
        if not f.exists():
            continue
        t = pd.read_csv(f)
        t = t[t["status"] == "completed"].copy()
        t["value"] = pd.to_numeric(t[col], errors="coerce")
        t = t[np.isfinite(t["value"])]
        if set(t["protocol"]) < {"ssh", "ssh3"}:
            continue
        for sc, g in t.groupby("scenario"):
            a3 = {k: x["value"].to_numpy() for k, x in g[g["protocol"] == "ssh3"].groupby("block_id")}
            a1 = {k: x["value"].to_numpy() for k, x in g[g["protocol"] == "ssh"].groupby("block_id")}
            if not a3 or not a1:
                continue
            blocks = sorted(set(a3) | set(a1))
            m3 = np.concatenate(list(a3.values())).mean()
            m1 = np.concatenate(list(a1.values())).mean()
            draws = []
            for _ in range(ROUNDS):
                pick = rng.choice(blocks, len(blocks))
                x = np.concatenate([a3.get(b, np.empty(0)) for b in pick])
                y = np.concatenate([a1.get(b, np.empty(0)) for b in pick])
                if x.size and y.size:
                    draws.append(100 * (x.mean() - y.mean()) / y.mean())
            lo, hi = np.percentile(draws, [2.5, 97.5])
            profile = "real_internet" if info.get("network") == "none" else info.get("network", "")
            rows.append(dict(path=info["path"], experiment=info["cell"].split("/")[0], profile=profile,
                             workload=wl.upper(), scenario=sc, cell=info["cell"], blocks=len(blocks),
                             ssh_mean_ms=m1, ssh3_mean_ms=m3, change_pct=100 * (m3 - m1) / m1,
                             ci_low=lo, ci_high=hi, excludes_zero=int(lo > 0 or hi < 0)))
    pd.DataFrame(rows).to_csv(OUT, index=False, float_format="%.2f")
    print(OUT, len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
