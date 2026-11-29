#!/usr/bin/env python3
# So sánh kết quả agent_self W1–W4 giữa PC cũ (pc1, LLM trên CPU) và PC mới (netpc, GPU): mỗi workload một hình, hàng = stream, cột = PC.

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))

import plot_loss_lines as base
from harness.plotting import PROTOCOL_STYLE, save_figure, use_paper_style
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D

ROW_LABEL = {
    "w1": {"S1": "(a) 1 stream · tool call", "S2": "(b) 2 streams", "S4": "(c) 4 streams"},
    "w2": {"S1": "(a) 1 stream", "S2": "(b) 2 streams", "S4": "(c) 4 streams"},
    "w3": {"I1": "(a) 1 stream", "I2": "(b) 2 streams", "I4": "(c) 4 streams"},
    "w4": {"key": "(a) W4-MIX · editor keystroke", "cmd": "(b) W4-MIX · background command",
           "out": "(c) W4-MIX · background cat 1 MiB"},
}
TITLE = {"w1": "W1 · mean command latency", "w2": "W2 · mean time to full 100 KiB output",
         "w3": "W3 · mean keystroke latency (Vim and Nano)", "w4": "W4 · mean latency per stream of W4-MIX"}


def tables(results: Path, workload: str, testbed: str):
    rows = []
    for key, _, metric, frame in base.panels_for(results, workload):
        if key == "total":
            continue
        stats, _ = base.summarize(frame, "value", key, workload, metric)
        for row in stats:
            row["testbed"] = testbed
        rows += stats
    return pd.DataFrame(rows)


def draw(ax, table):
    x = range(len(base.PROFILES))
    for protocol in base.PROTOCOLS:
        d = table[table["protocol"] == protocol].set_index("profile").reindex(base.PROFILES)
        if d["mean_ms"].isna().all():
            continue
        color = PROTOCOL_STYLE[protocol]["color"]
        ax.errorbar(list(x), d["mean_ms"], yerr=[d["mean_ms"] - d["ci_low_ms"], d["ci_high_ms"] - d["mean_ms"]],
                    color=color, marker=base.MARKER[protocol], markersize=4, linewidth=1.3,
                    capsize=2, elinewidth=0.8)
        for xi, (_, row) in zip(x, d.iterrows()):
            if row["completion_pct"] < 95:
                ax.annotate(f"{row['completion_pct']:.0f}%", (xi, row["mean_ms"]), textcoords="offset points",
                            xytext=(4, 3), fontsize=6, color=color)
    ax.set_xticks(list(x), base.X_LABELS, fontsize=6.5)
    ax.set_xlim(-0.3, len(base.PROFILES) - 0.7)
    ax.set_ylim(bottom=0)


def figure(workload: str, data: pd.DataFrame, out: Path):
    panels = list(ROW_LABEL[workload])
    columns = (("old", "AI agent, PC cũ (CPU) →\nRaspberry Pi"), ("new", "AI agent, PC mới (GPU) →\nRaspberry Pi"))
    fig, axes = plt.subplots(len(panels), 2, figsize=(4.0, 2.1 * len(panels)), sharey="row", squeeze=False)
    for r, panel in enumerate(panels):
        for c, (testbed, label) in enumerate(columns):
            ax = axes[r, c]
            draw(ax, data[(data["panel"] == panel) & (data["testbed"] == testbed)])
            ax.set_title(label, fontsize=7)
            if c == 0:
                metric = data[data["panel"] == panel]["metric"].iloc[0]
                ax.set_ylabel("Tool-call time (ms)" if metric == "t_tool_ms" else "Latency (ms)", fontsize=7)
        axes[r, 0].annotate(ROW_LABEL[workload][panel], xy=(1.12, 0), xycoords="axes fraction",
                            xytext=(0, -24), textcoords="offset points", ha="center", va="top",
                            fontsize=8, fontweight="bold")
    present = [p for p in base.PROTOCOLS if p in set(data["protocol"])]
    handles = [Line2D([], [], color=PROTOCOL_STYLE[p]["color"], marker=base.MARKER[p], label=base.LABEL[p])
               for p in present]
    fig.legend(handles=handles, loc="upper center", ncol=len(handles), fontsize=7, bbox_to_anchor=(0.5, 1.0))
    fig.suptitle(TITLE[workload], y=1.035, fontsize=8.5)
    fig.supxlabel("Loss per direction", fontsize=7.5)
    fig.tight_layout(h_pad=3.2, w_pad=1.5, rect=(0, 0, 1, 0.97))
    save_figure(fig, out, f"{workload}_old_vs_new_pc")


def main(argv) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("old")
    parser.add_argument("new")
    parser.add_argument("out")
    args = parser.parse_args(argv[1:])
    use_paper_style()
    out = Path(args.out)
    frames = []
    for workload in ("w1", "w2", "w3", "w4"):
        data = pd.concat([tables(Path(args.old), workload, "old"), tables(Path(args.new), workload, "new")],
                         ignore_index=True)
        figure(workload, data, out)
        frames.append(data)
    pd.concat(frames).to_csv(out / "old_vs_new_pc.csv", index=False, float_format="%.3f")
    print(f"đã ghi hình và CSV vào {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
