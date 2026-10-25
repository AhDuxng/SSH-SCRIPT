#!/usr/bin/env python3
"""Các stream trong CÙNG một kết nối bị ảnh hưởng cùng nhau hay riêng lẻ (W2, W3).

    python3 tools/figures/stream_coupling.py

Chỉ dùng các workload mà harness đồng bộ mọi stream trước mỗi đơn vị đo
(barrier): W2 trước mỗi lần in, W3 trước mỗi phím. Độ lệch thời điểm gửi giữa
các stream trong một vòng: W2 ≤ 2.8 ms, W3 ≤ 2.4 ms (profile high, 4 stream).
W1 KHÔNG dùng: barrier chỉ có ở đầu trial, mỗi stream sau đó chạy lệnh nối
tiếp độc lập, nên lệnh thứ k của các stream lệch nhau 115–246 ms (trung vị,
medium/high) và không đồng thời.

(a) W3, 4 trình soạn thảo. Một phím "bị trễ" khi độ trễ > 100 ms (≈ 2.5 × RTT
    cơ sở 40 ms; profile low không có phím nào vượt ngưỡng, nên ngưỡng nằm trên
    dao động bình thường). Với mỗi vòng có ít nhất một phím bị trễ, đếm số
    stream bị trễ trong vòng đó (1–4). Head-of-line blocking của TCP làm một
    lần mất gói giữ lại dữ liệu của mọi channel nằm sau đoạn bị mất, nên vòng
    bị ảnh hưởng thường có nhiều stream cùng trễ; QUIC chỉ giữ stream có frame
    nằm trong gói bị mất.
(b) W2, 4 stream. Trong mỗi vòng, sắp xếp thời gian hoàn tất của bốn lần
    truyền; điểm là trung bình của stream hoàn tất thứ 1, 2, 3, 4 và byte đầu
    tiên của CHÍNH stream đó, thanh sai số là 95 % CI bootstrap theo trial.

Ghi vào `figures/stream_coupling/` (không đụng `figures/paper/`).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from matplotlib.lines import Line2D

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import data  # noqa: E402
import style  # noqa: E402
from style import PROFILE_LABELS, PROTOCOL_STYLE  # noqa: E402

OUT = data.REPO / "figures" / "stream_coupling"
PATHS = (("pi_runs_LAN", "Second LAN path (Pi → PC)"), ("pi_runs", "Main path (Pi → Pi)"))
THRESHOLD_MS = 100.0
SENSITIVITY_MS = (80.0, 100.0, 150.0)
PROTOCOLS = ("ssh3", "ssh")
SHADES = {1: "#f0f0f0", 2: "#bdbdbd", 3: "#7a7a7a", 4: "#2b2b2b"}
AGENT_ROOT = data.REPO / "AI_Agent_terminal" / "results-new-pc"


def boot(groups, func, rounds=data.BOOTSTRAP_ROUNDS):
    rng = np.random.default_rng(data.SEED)
    draws = np.empty(rounds)
    for i in range(rounds):
        pick = rng.integers(0, len(groups), len(groups))
        draws[i] = func([groups[j] for j in pick])
    return [float(v) for v in np.percentile(draws, [2.5, 97.5])]


def w3_rounds(frame: pd.DataFrame, keys) -> pd.DataFrame:
    """Một dòng cho mỗi vòng (mọi stream đều có phím đã hiện hoặc timeout)."""
    frame = frame[frame["protocol"].isin(PROTOCOLS) & (frame["scenario"] == "W3-I4")].copy()
    frame["lat"] = pd.to_numeric(frame["latency_ms"], errors="coerce")
    # Phím timeout (không hiện trong 2 s) chắc chắn bị trễ.
    frame["lat"] = frame["lat"].fillna(np.inf)
    rows = []
    for key, group in frame.groupby(["protocol", *keys]):
        if len(group) != 4:
            continue
        rows.append(dict(zip(["protocol", *keys], key), cluster=key[1],
                         lats=np.sort(group["lat"].to_numpy(float))))
    return pd.DataFrame(rows)


def w3_summary(rounds: pd.DataFrame, labels: dict) -> list[dict]:
    out = []
    for protocol, group in rounds.groupby("protocol"):
        for threshold in SENSITIVITY_MS:
            k = group["lats"].apply(lambda v: int((v > threshold).sum()))
            affected = k[k > 0]
            row = dict(labels, protocol=protocol, threshold_ms=threshold, rounds=len(k),
                       affected_rounds=len(affected),
                       affected_pct=100 * len(affected) / len(k),
                       delayed_key_pct=100 * k.sum() / (4 * len(k)))
            for n in range(1, 5):
                row[f"k{n}_pct"] = 100 * (affected == n).mean() if len(affected) else np.nan
            row["mean_delayed_streams"] = affected.mean() if len(affected) else np.nan
            clusters = [k[group["cluster"] == c].to_numpy() for c in group["cluster"].unique()]
            if len(affected):
                low, high = boot(clusters, lambda gs: np.concatenate(gs)[np.concatenate(gs) > 0].mean()
                                 if (np.concatenate(gs) > 0).any() else np.nan)
            else:
                low = high = np.nan
            row.update(mean_ci_low=low, mean_ci_high=high)
            out.append(row)
    return out


def w2_ranks(path: str, profile: str) -> list[dict]:
    frame = pd.read_csv(data.REPO / "w2-mux-tt" / path / profile / "results" / "transfers.csv",
                        low_memory=False)
    frame = frame[frame["protocol"].isin(PROTOCOLS) & (frame["scenario"] == "W2-S4")].copy()
    frame["lat"] = pd.to_numeric(frame["completion_latency_ms"], errors="coerce")
    frame["fb"] = pd.to_numeric(frame["first_byte_latency_ms"], errors="coerce")
    frame.loc[frame["status"] != "completed", "lat"] = np.nan
    out = []
    for protocol, group in frame.groupby("protocol"):
        per_trial, dropped = {}, 0
        for (trial, _), r in group.groupby(["trial_id", "sample_index"]):
            if len(r) != 4 or not np.all(np.isfinite(r["lat"])):
                dropped += 1
                continue
            order = np.argsort(r["lat"].to_numpy())
            per_trial.setdefault(trial, []).append(
                np.concatenate([r["lat"].to_numpy()[order], r["fb"].to_numpy()[order]]))
        clusters = [np.array(v) for v in per_trial.values()]
        allr = np.concatenate(clusters)
        for rank in range(4):
            for kind, col in (("completion", rank), ("first_byte", 4 + rank)):
                low, high = boot(clusters, lambda gs, c=col: np.concatenate(gs)[:, c].mean())
                out.append(dict(path=path, profile=profile, protocol=protocol, kind=kind,
                                rank=rank + 1, value=float(allr[:, col].mean()),
                                ci_low=low, ci_high=high, rounds=len(allr), dropped=dropped))
        ratio = allr[:, 0] / allr[:, 3]
        out.append(dict(path=path, profile=profile, protocol=protocol, kind="first_over_last",
                        rank=0, value=float(ratio.mean()), ci_low=np.nan, ci_high=np.nan,
                        rounds=len(allr), dropped=dropped))
    return out


def figure(w3: pd.DataFrame, w2: pd.DataFrame):
    fig = plt.figure(figsize=(style.DOUBLE_COLUMN, 5.3))
    top = fig.add_gridspec(1, 4, left=0.08, right=0.99, top=0.86, bottom=0.57, wspace=0.12)
    bottom = fig.add_gridspec(1, 3, left=0.08, right=0.99, top=0.43, bottom=0.08, wspace=0.22)
    panels = [(p, prof) for p, _ in PATHS for prof in ("medium", "high")]
    part = w3[w3["threshold_ms"] == THRESHOLD_MS]
    for i, (path, profile) in enumerate(panels):
        ax = fig.add_subplot(top[0, i])
        for x, protocol in enumerate(PROTOCOLS):
            row = part[(part["path"] == path) & (part["profile"] == profile) &
                       (part["protocol"] == protocol)].iloc[0]
            bottom_ = 0.0
            for n in range(1, 5):
                h = float(row[f"k{n}_pct"])
                ax.bar(x, h, 0.62, bottom=bottom_, facecolor=SHADES[n], edgecolor="white",
                       linewidth=0.5, zorder=2)
                bottom_ += h
            ax.bar(x, 100, 0.62, facecolor="none", edgecolor=PROTOCOL_STYLE[protocol]["edge"],
                   linewidth=1.1, zorder=3)
            ax.text(x, 102, f"{row['mean_delayed_streams']:.2f}\n({row['affected_pct']:.1f}%)",
                    ha="center", va="bottom", fontsize=6.3, color=style.label_color(protocol))
        ax.set_xticks(range(len(PROTOCOLS)))
        ax.set_xticklabels([PROTOCOL_STYLE[p]["label"] for p in PROTOCOLS])
        ax.set_xlim(-0.6, len(PROTOCOLS) - 0.4)
        ax.set_ylim(0, 128)
        ax.set_yticks([0, 25, 50, 75, 100])
        short = "Second LAN" if path == "pi_runs_LAN" else "Main path"
        ax.set_title(f"{short}, {profile}", pad=3, fontsize=7.5)
        if i == 0:
            ax.set_ylabel("(a) W3: affected rounds\nby delayed streams (%)")
        else:
            ax.tick_params(labelleft=False)
    handles = [Patch(facecolor=SHADES[n], edgecolor="#6f6f6f", label=f"{n} delayed")
               for n in range(1, 5)]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.53, 0.905), ncol=4,
               handlelength=1.6, columnspacing=1.4, fontsize=7)

    sub = w2[w2["path"] == "pi_runs_LAN"]
    x = np.arange(1, 5)
    for i, profile in enumerate(data.PROFILES):
        ax = fig.add_subplot(bottom[0, i])
        peak = 0.0
        for protocol in PROTOCOLS:
            s = PROTOCOL_STYLE[protocol]
            for kind, filled, lw in (("completion", True, 1.4), ("first_byte", False, 0.9)):
                rows = sub[(sub["profile"] == profile) & (sub["protocol"] == protocol) &
                           (sub["kind"] == kind)].sort_values("rank")
                y = rows["value"].to_numpy(float)
                err = [y - rows["ci_low"].to_numpy(float), rows["ci_high"].to_numpy(float) - y]
                ax.errorbar(x, y, yerr=err, color=s["color"], linestyle=s["linestyle"],
                            linewidth=lw, marker=s["marker"], markersize=4 if filled else 3.4,
                            markerfacecolor=s["color"] if filled else "white",
                            markeredgecolor=s["edge"], markeredgewidth=0.7, elinewidth=0.6,
                            capsize=1.6, alpha=1 if filled else 0.85, zorder=3)
                peak = max(peak, float(rows["ci_high"].max()))
        ax.set_xticks(x)
        ax.set_xlim(0.6, 4.4)
        ax.set_ylim(0, peak * 1.12)
        ax.grid(True, axis="y")
        ax.set_title(PROFILE_LABELS[profile], pad=3, fontsize=7.5)
        ax.set_xlabel("Finishing order in the round")
        if i == 0:
            ax.set_ylabel("(b) W2: output latency (ms)")
    handles = style.protocol_handles(list(PROTOCOLS), kind="line") + [
        Line2D([0], [0], color="#555555", marker="o", markerfacecolor="#555555", lw=1.4,
               label="Last byte (completion)"),
        Line2D([0], [0], color="#555555", marker="o", markerfacecolor="white", lw=0.9,
               label="First byte")]
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.53, 0.445), ncol=4,
               handlelength=2.4, columnspacing=1.6, fontsize=7)
    return fig


def save_csv(frame: pd.DataFrame, stem: Path) -> None:
    rounded = frame.copy()
    for column in rounded.columns:
        if pd.api.types.is_float_dtype(rounded[column]):
            rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")


def main() -> int:
    style.apply()
    OUT.mkdir(parents=True, exist_ok=True)
    w3_rows, w2_rows = [], []
    for path, _ in PATHS:
        for profile in data.PROFILES:
            keys = pd.read_csv(data.REPO / "w3-mux-tt" / path / profile / "results" /
                               "keystrokes.csv", low_memory=False)
            w3_rows += w3_summary(w3_rounds(keys, ["trial_id", "char_index"]),
                                  dict(source="script", path=path, profile=profile))
            w2_rows += w2_ranks(path, profile)
    for profile in data.PROFILES:  # đối chiếu: agent, mỗi tool call là một vòng W3 mới
        keys = pd.read_csv(AGENT_ROOT / profile / "w3" / "w3_keystrokes.csv", low_memory=False)
        w3_rows += w3_summary(w3_rounds(keys, ["session_tag", "call_no", "char_index"]),
                              dict(source="agent", path="agent_pc_to_pi", profile=profile))
    w3 = pd.DataFrame(w3_rows)
    w2 = pd.DataFrame(w2_rows)
    save_csv(w3, OUT / "w3_codelay_4streams")
    save_csv(w2, OUT / "w2_finishing_order_4streams")
    stem = OUT / "fig_stream_coupling_4streams"
    style.save(figure(w3[w3["source"] == "script"], w2), stem)
    print("ok", stem)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
