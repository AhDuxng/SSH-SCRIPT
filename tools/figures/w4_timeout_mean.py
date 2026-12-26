# W4: mean keystroke latency trên phím hoàn thành và trên mọi phím (timeout tính 2000 ms), ΔM tương ứng,
# khoảng tin cậy 95 % bootstrap theo block của ΔM trên mọi phím (2000 replicate, seed 20261008 cho từng ô),
# và độ dài pha gõ (phím đầu đến phím cuối) của mỗi trial. Nguồn: keystrokes.csv của ba đường.
from __future__ import annotations
import numpy as np
import pandas as pd
import data
import testbeds


def main() -> int:
    k = testbeds.read("w4", "keystrokes.csv")
    k = k[k.protocol.isin(["ssh", "ssh3"])].copy()
    k["to"] = k.status == "timeout"
    k["pen"] = np.where(k.to, 2000.0, pd.to_numeric(k.latency_ms, errors="coerce"))
    rows = []
    for (tb, cond, sc), g in k.groupby(["testbed", "condition", "scenario"]):
        s, t = g[g.protocol == "ssh"], g[g.protocol == "ssh3"]
        cm = lambda z: pd.to_numeric(z[~z.to].latency_ms, errors="coerce").mean()
        dur = lambda z: np.mean([(x.send_ns.max() - x.send_ns.min()) / 1e9 for _, x in z.groupby("trial_tag")])
        rng = np.random.default_rng(20261008)
        blocks = sorted(set(g.block_id))
        b3 = {b: x.pen.to_numpy() for b, x in t.groupby("block_id")}
        b1 = {b: x.pen.to_numpy() for b, x in s.groupby("block_id")}
        draws = []
        for _ in range(2000):
            pick = rng.choice(blocks, len(blocks))
            a = np.concatenate([b3[b] for b in pick]); c = np.concatenate([b1[b] for b in pick])
            draws.append(100 * (a.mean() - c.mean()) / c.mean())
        lo, hi = np.percentile(draws, [2.5, 97.5])
        rows.append(dict(testbed=tb, condition=cond, scenario=sc,
                         timeout_ssh_pct=100 * s.to.mean(), timeout_ssh3_pct=100 * t.to.mean(),
                         completed_ssh_ms=cm(s), completed_ssh3_ms=cm(t),
                         completed_change_pct=100 * (cm(t) - cm(s)) / cm(s),
                         all_ssh_ms=s.pen.mean(), all_ssh3_ms=t.pen.mean(),
                         all_change_pct=100 * (t.pen.mean() - s.pen.mean()) / s.pen.mean(),
                         all_ci_low=lo, all_ci_high=hi,
                         typing_ssh_s=dur(s), typing_ssh3_s=dur(t)))
    out = data.REPO / "figures" / "heatmap" / "w4_keystroke_timeout_mean.csv"
    pd.DataFrame(rows).to_csv(out, index=False, float_format="%.2f")
    print(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
