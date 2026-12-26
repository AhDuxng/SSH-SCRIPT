# ΔM của tool-call time (Remote AI Agent, PC 2) trên mọi call và chỉ trên call hoàn thành.
# Call lỗi = rc != 0, hoặc call W2 (SSH/SSH3) có transfer không đủ nội dung. Bootstrap theo block:
# 2000 replicate, seed 20261008 cho từng cấu hình, percentile 2.5/97.5. Chỉ ghi các cấu hình có call lỗi.
from __future__ import annotations
import numpy as np
import pandas as pd
import data

ROOT = data.REPO / "AI_Agent_terminal" / "results-new-pc"


def ci(g):
    rng = np.random.default_rng(20261008)
    s3, s = g[g.protocol == "ssh3"], g[g.protocol == "ssh"]
    pt = 100 * (s3.t_tool_ms.mean() - s.t_tool_ms.mean()) / s.t_tool_ms.mean()
    bl = sorted(set(g.block_id))
    b3 = {b: x.t_tool_ms.to_numpy() for b, x in s3.groupby("block_id")}
    b1 = {b: x.t_tool_ms.to_numpy() for b, x in s.groupby("block_id")}
    d = []
    for _ in range(2000):
        p = rng.choice(bl, len(bl))
        a = np.concatenate([b3.get(b, np.empty(0)) for b in p])
        k = np.concatenate([b1.get(b, np.empty(0)) for b in p])
        d.append(100 * (a.mean() - k.mean()) / k.mean())
    lo, hi = np.percentile(d, [2.5, 97.5])
    return pt, lo, hi, s.t_tool_ms.mean(), s3.t_tool_ms.mean()


def main() -> int:
    fr = []
    for pr in ("low", "medium", "high"):
        for w in ("w1", "w2", "w3", "w4"):
            f = pd.read_csv(ROOT / pr / w / "calls.csv")
            f["profile"] = pr
            f["fail"] = f.rc != 0
            if w == "w2":
                t = pd.read_csv(ROOT / pr / "w2" / "w2_transfers.csv")
                t = t[(t.protocol != "mosh") & (t.output_complete != 1)][["session_tag", "call_no"]].drop_duplicates()
                t["inc"] = 1
                f = f.merge(t, on=["session_tag", "call_no"], how="left")
                f["fail"] = f.fail | (f.inc == 1)
            fr.append(f)
    c = pd.concat(fr, ignore_index=True)
    c = c[c.rejected == 0]
    rows = []
    for (pr, sc), g in c.groupby(["profile", "scenario"], sort=False):
        if not {"ssh", "ssh3"} <= set(g.protocol):
            continue
        b = ci(g[~g.fail])
        a = ci(g)
        rows.append(dict(profile=pr, scenario=sc,
                         failed_ssh=int(g[(g.protocol == "ssh") & g.fail].shape[0]),
                         failed_ssh3=int(g[(g.protocol == "ssh3") & g.fail].shape[0]),
                         all_change_pct=a[0], all_ci_low=a[1], all_ci_high=a[2],
                         ok_change_pct=b[0], ok_ci_low=b[1], ok_ci_high=b[2],
                         ok_ssh_ms=b[3], ok_ssh3_ms=b[4]))
    out = data.REPO / "figures" / "heatmap" / "agent_tool_call_delta_completed.csv"
    pd.DataFrame(rows).to_csv(out, index=False, float_format="%.2f")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
