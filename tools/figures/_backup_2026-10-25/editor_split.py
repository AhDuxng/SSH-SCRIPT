"""Thống kê W3/W4 tách theo trình soạn thảo (Vim, Nano) cho phần Results.

Ghi ba CSV vào figures/editor/:
  editor_stats.csv   mean, CI 95 % (bootstrap theo trial/phiên CỦA RIÊNG editor đó),
                     σ, median, P95, % hoàn thành / stall / timeout của phím gõ
  editor_delta.csv   ΔM = (SSH3 − SSH)/SSH × 100 cho từng editor, CI bootstrap theo block
                     (giữ cặp SSH/SSH3 của cùng block)
  editor_gap.csv     chênh lệch Nano so với Vim = (Nano − Vim)/Vim × 100 cho từng giao thức,
                     CI bootstrap theo block (giữ cặp Vim/Nano của cùng block)

Quy tắc chọn mẫu giống testbeds.units(): phím có độ trễ (kể cả stall), phím timeout không có
độ trễ. Agent (W5): cụm = session_tag, không có block nên editor_delta/editor_gap chỉ tính
cho W3/W4 script-driven.

    cd tools/figures && python3 editor_split.py
"""
from __future__ import annotations

import numpy as np
import pandas as pd

import agent
import data
import testbeds

ROUNDS_MEAN = 1000
ROUNDS_BLOCK = 2000
SEED = 20261008
OUT = data.REPO / "figures" / "editor"


def _boot_mean(groups, rng):
    draws = [np.concatenate([groups[i] for i in rng.integers(0, len(groups), len(groups))]).mean()
             for _ in range(ROUNDS_MEAN)]
    return np.percentile(draws, [2.5, 97.5])


def _boot_ratio(a: pd.DataFrame, b: pd.DataFrame, rng):
    """100 × (mean(a) − mean(b)) / mean(b), lấy lại nguyên block cho cả a và b."""
    blocks = sorted(set(a["block_id"]) | set(b["block_id"]))
    by_a = {k: g["value"].to_numpy() for k, g in a.groupby("block_id")}
    by_b = {k: g["value"].to_numpy() for k, g in b.groupby("block_id")}
    draws = []
    for _ in range(ROUNDS_BLOCK):
        pick = rng.choice(blocks, len(blocks))
        x = np.concatenate([by_a.get(k, np.empty(0)) for k in pick])
        y = np.concatenate([by_b.get(k, np.empty(0)) for k in pick])
        if x.size and y.size:
            draws.append(100 * (x.mean() - y.mean()) / y.mean())
    return np.percentile(draws, [2.5, 97.5])


def units(workload: str) -> pd.DataFrame:
    script = testbeds.units(workload)
    script["cluster"] = script["trial_id"]
    native = agent.native_units(workload).rename(columns={"profile": "condition"})
    native["testbed"] = "agent"
    native["cluster"] = native["session_tag"]
    return pd.concat([script, native], ignore_index=True)


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(SEED)
    stats, delta, gap = [], [], []
    for workload in ("w3", "w4"):
        frame = units(workload)
        for key, group in frame.groupby(["testbed", "condition", "protocol", "scenario", "editor"]):
            done = group[np.isfinite(group["value"])]
            if done.empty:
                continue
            values = done["value"].to_numpy(float)
            low, high = _boot_mean([g.to_numpy(float) for _, g in done.groupby("cluster")["value"]], rng)
            stats.append(dict(zip(("testbed", "condition", "protocol", "scenario", "editor"), key),
                              workload=workload.upper(), clusters=done["cluster"].nunique(),
                              keystrokes=len(group), mean_ms=values.mean(), ci_low=low, ci_high=high,
                              sd_ms=values.std(ddof=1), median_ms=np.median(values),
                              p95_ms=np.percentile(values, 95),
                              completed_pct=100 * (group["completed"].astype(int) == 1).mean(),
                              stall_pct=100 * (group["stall"].astype(int) == 1).mean(),
                              timeout_pct=100 * (group["timeout"].astype(int) == 1).mean()))
        script = frame[(frame["testbed"] != "agent") & np.isfinite(frame["value"])]
        for (tb, cond, sc, ed), group in script.groupby(["testbed", "condition", "scenario", "editor"]):
            a, b = group[group["protocol"] == "ssh3"], group[group["protocol"] == "ssh"]
            if a.empty or b.empty:
                continue
            low, high = _boot_ratio(a, b, rng)
            point = 100 * (a["value"].mean() - b["value"].mean()) / b["value"].mean()
            delta.append(dict(workload=workload.upper(), testbed=tb, condition=cond, scenario=sc,
                              editor=ed, ssh3_mean_ms=a["value"].mean(), ssh_mean_ms=b["value"].mean(),
                              change_pct=point, ci_low=low, ci_high=high,
                              excludes_zero=int(low > 0 or high < 0)))
        for (tb, cond, pr, sc), group in script.groupby(["testbed", "condition", "protocol", "scenario"]):
            a, b = group[group["editor"] == "nano"], group[group["editor"] == "vim"]
            if a.empty or b.empty:
                continue
            low, high = _boot_ratio(a, b, rng)
            point = 100 * (a["value"].mean() - b["value"].mean()) / b["value"].mean()
            gap.append(dict(workload=workload.upper(), testbed=tb, condition=cond, protocol=pr,
                            scenario=sc, nano_mean_ms=a["value"].mean(), vim_mean_ms=b["value"].mean(),
                            nano_vs_vim_pct=point, ci_low=low, ci_high=high,
                            excludes_zero=int(low > 0 or high < 0)))
    for name, rows in (("editor_stats", stats), ("editor_delta", delta), ("editor_gap", gap)):
        pd.DataFrame(rows).to_csv(OUT / f"{name}.csv", index=False, float_format="%.2f")
        print(OUT / f"{name}.csv", len(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
