# Khoảng tin cậy 95 % của ΔM cho Remote AI Agent (tool-call time, PC 2), lấy mẫu lại theo block.
# Cùng thủ tục với delta_ci.py: 2000 replicate, rút block có hoàn lại, SSH và SSH3 của một block
# đi cùng nhau, mean gộp mọi tool call (rejected == 0, gồm cả call failed như panel (d) của Fig. 2),
# percentile 2.5/97.5. Mỗi cấu hình có 10 block.

from __future__ import annotations

import numpy as np
import pandas as pd

import data

ROUNDS = 2000
SEED = 20261008
ROOT = data.REPO / "AI_Agent_terminal" / "results-new-pc"


def main() -> int:
    frames = []
    for profile in ("low", "medium", "high"):
        for workload in ("w1", "w2", "w3", "w4"):
            frame = pd.read_csv(ROOT / profile / workload / "calls.csv")
            frame["profile"] = profile
            frames.append(frame)
    calls = pd.concat(frames, ignore_index=True)
    calls = calls[calls["rejected"] == 0]
    rng = np.random.default_rng(SEED)
    rows = []
    for (profile, scenario), group in calls.groupby(["profile", "scenario"], sort=False):
        ssh3 = group[group["protocol"] == "ssh3"]
        ssh = group[group["protocol"] == "ssh"]
        if ssh3.empty or ssh.empty:
            continue
        point = 100 * (ssh3["t_tool_ms"].mean() - ssh["t_tool_ms"].mean()) / ssh["t_tool_ms"].mean()
        blocks = sorted(set(group["block_id"]))
        by3 = {b: g["t_tool_ms"].to_numpy() for b, g in ssh3.groupby("block_id")}
        by1 = {b: g["t_tool_ms"].to_numpy() for b, g in ssh.groupby("block_id")}
        draws = []
        for _ in range(ROUNDS):
            pick = rng.choice(blocks, len(blocks))
            a = np.concatenate([by3.get(b, np.empty(0)) for b in pick])
            c = np.concatenate([by1.get(b, np.empty(0)) for b in pick])
            draws.append(100 * (a.mean() - c.mean()) / c.mean())
        low, high = np.percentile(draws, [2.5, 97.5])
        rows.append(dict(profile=profile, scenario=scenario, blocks=len(blocks), n_ssh=len(ssh),
                         n_ssh3=len(ssh3), change_pct=point, ci_low=low, ci_high=high,
                         excludes_zero=int(low > 0 or high < 0)))
    out = data.REPO / "figures" / "heatmap" / "agent_tool_call_delta_ci.csv"
    pd.DataFrame(rows).to_csv(out, index=False, float_format="%.2f")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
