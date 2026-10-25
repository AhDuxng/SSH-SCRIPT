"""Khoảng tin cậy 95 % của ΔM = (SSH3 − SSH)/SSH × 100 (mean), lấy mẫu lại theo block.

Mỗi block của lịch randomized complete-block chứa một trial SSH và một trial SSH3 của
cùng cấu hình, nên lấy lại nguyên block giữ SSH và SSH3 đi cặp. Điểm ước lượng trùng với
`figures/heatmap/ssh3_vs_ssh_mean_testbeds.csv` (mean gộp mọi mẫu hoàn tất, như testbeds.py).

    python3 tools/figures/delta_ci.py   # ghi figures/heatmap/ssh3_vs_ssh_mean_testbeds_delta_ci.csv
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import data
import testbeds

ROUNDS = 2000
SEED = 20261008


def main() -> int:
    rng = np.random.default_rng(SEED)
    rows = []
    for workload in ("w1", "w2", "w3", "w4"):
        frame = testbeds.units(workload)
        frame = frame[np.isfinite(frame["value"])]
        for (testbed, condition, scenario), group in frame.groupby(
                ["testbed", "condition", "scenario"]):
            ssh3 = group[group["protocol"] == "ssh3"]
            ssh = group[group["protocol"] == "ssh"]
            if ssh3.empty or ssh.empty:
                continue
            point = 100 * (ssh3["value"].mean() - ssh["value"].mean()) / ssh["value"].mean()
            blocks = sorted(set(group["block_id"]))
            by3 = {b: g["value"].to_numpy() for b, g in ssh3.groupby("block_id")}
            by1 = {b: g["value"].to_numpy() for b, g in ssh.groupby("block_id")}
            draws = []
            for _ in range(ROUNDS):
                pick = rng.choice(blocks, len(blocks))
                a = np.concatenate([by3.get(b, np.empty(0)) for b in pick])
                c = np.concatenate([by1.get(b, np.empty(0)) for b in pick])
                if a.size and c.size:
                    draws.append(100 * (a.mean() - c.mean()) / c.mean())
            low, high = np.percentile(draws, [2.5, 97.5])
            rows.append(dict(workload=workload.upper(), testbed=testbed, condition=condition,
                             scenario=scenario, blocks=len(blocks), change_pct=point,
                             ci_low=low, ci_high=high,
                             excludes_zero=int(low > 0 or high < 0)))
    out = data.REPO / "figures" / "heatmap" / "ssh3_vs_ssh_mean_testbeds_delta_ci.csv"
    pd.DataFrame(rows).to_csv(out, index=False, float_format="%.2f")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
