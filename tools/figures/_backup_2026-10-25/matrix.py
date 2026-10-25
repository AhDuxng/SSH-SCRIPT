#!/usr/bin/env python3
"""Ma trận độ trễ mean của TỪNG STREAM, mọi kịch bản, mọi cặp thiết bị.

    python3 tools/figures/matrix.py

Hàng: workload · giao thức · kịch bản · stream (W4 chỉ đo phím trên stream
tương tác). Cột: ba cặp thiết bị của `testbeds.py` theo từng điều kiện mạng,
cộng kịch bản AI agent (PC → Pi, `AI_Agent_terminal/results`). Ô không có dữ
liệu ghi N/A: Mosh chỉ có một stream, W4 không có Mosh, agent W1-S1 chạy client
gốc nên chỉ có thời gian cả tool call (gồm dựng phiên): ô đó ghi số đó, in nghiêng, dấu †.

Ghi `figures/paper/fig25_stream_latency_matrix.{pdf,png,csv}`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.colors import LogNorm

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent  # noqa: E402
import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
import testbeds  # noqa: E402
from style import INK, PROFILE_SHORT, PROTOCOL_STYLE  # noqa: E402

STEM = data.REPO / "figures" / "paper" / "fig25_stream_latency_matrix"
STREAM_COLUMN = {"w1": "stream_index", "w2": "stream_index", "w3": "stream_role",
                 "w4": "stream_role"}
STREAM_COUNT = {"W1-S1": 1, "W1-S2": 2, "W1-S4": 4, "W2-S1": 1, "W2-S2": 2, "W2-S4": 4,
                "W3-I1": 1, "W3-I2": 2, "W3-I4": 4, "W4-CMD": 1, "W4-OUTPUT": 1, "W4-MIX": 1}
GROUPS = [("pi-pi", c) for c in data.PROFILES] + [("pi-pc-lan", c) for c in data.PROFILES] \
    + [("pi-aws", "real")] + [("agent", c) for c in data.PROFILES]
GROUP_TITLES = {"pi-pi": "Pi → Pi\nwired LAN", "pi-pc-lan": "Pi → PC\nwired LAN",
                "pi-aws": "Pi → cloud server\nInternet", "agent": "AI agent, PC → Pi\nwired LAN"}


def stream_number(series: pd.Series) -> pd.Series:
    return series.astype(str).str.extract(r"(\d+)$")[0].astype(int)


def cells() -> pd.DataFrame:
    frames = []
    for workload in data.WORKLOADS:
        frame = testbeds.units(workload)
        frame["stream"] = stream_number(frame[STREAM_COLUMN[workload]])
        frames.append(frame[["testbed", "condition", "protocol", "scenario", "stream", "value"]]
                      .assign(workload=workload.upper()))
        native = agent.native_units(workload)
        native["stream"] = stream_number(native[STREAM_COLUMN[workload]])
        frames.append(native[["profile", "protocol", "scenario", "stream", "value"]]
                      .rename(columns={"profile": "condition"})
                      .assign(testbed="agent", workload=workload.upper()))
    # W1-S1 của agent chạy client gốc (`ssh host 'lệnh'`), nên chỉ có thời gian cả
    # tool call (khởi động client → nối → lệnh → ngắt). Ghi vào ma trận, đánh dấu †.
    calls = agent.ok_calls("w1")
    calls = calls[calls["scenario"] == "W1-S1"]
    frames.append(calls[["profile", "protocol", "scenario", "value"]]
                  .rename(columns={"profile": "condition"})
                  .assign(testbed="agent", workload="W1", stream=0))
    units = pd.concat(frames, ignore_index=True).dropna(subset=["value"])
    table = (units.groupby(["workload", "protocol", "scenario", "stream", "testbed", "condition"])
             ["value"].agg(mean="mean", n="size").reset_index())
    return table


def row_order() -> list[tuple[str, str, str, int, str]]:
    rows = []
    for key, spec in data.WORKLOADS.items():
        for category, label in zip(spec.categories, spec.category_labels):
            for protocol in data.PROTOCOLS:
                if protocol == "mosh" and STREAM_COUNT[category] > 1 or \
                        protocol == "mosh" and key == "w4":
                    continue
                for stream in range(STREAM_COUNT[category]):
                    name = PROTOCOL_STYLE[protocol]["label"]
                    if key == "w4":
                        text = f"{name} · {label}"
                    elif STREAM_COUNT[category] == 1:
                        text = f"{name} · 1 stream"
                    else:
                        text = f"{name} · {STREAM_COUNT[category]} str · #{stream + 1}"
                    rows.append((key.upper(), protocol, category, stream, text))
    return rows


def draw(table: pd.DataFrame):
    rows = row_order()
    lookup = {(r.workload, r.protocol, r.scenario, r.stream, r.testbed, r.condition): r.mean
              for r in table.itertuples()}
    grid = [[lookup.get((w, p, s, k, t, c), np.nan) for t, c in GROUPS] for w, p, s, k, _ in rows]
    finite = [v for line in grid for v in line if np.isfinite(v)]
    norm = LogNorm(vmin=min(finite) * 0.9, vmax=max(finite) * 1.05, clip=True)
    cmap = charts.sequential_cmap("#6A51A3", "latency")
    fig, ax = plt.subplots(figsize=(style.DOUBLE_COLUMN, 0.15 * len(rows) + 1.25))
    charts.heatmap(ax, grid, [r[4] for r in rows], [PROFILE_SHORT.get(c, "No emul.")
                                                    for _, c in GROUPS], cmap, norm,
                   text_size=6.5)
    for i, (workload, _, scenario, _, _) in enumerate(rows):
        if workload != "W1" or scenario != "W1-S1":
            continue
        for j, (testbed, _) in enumerate(GROUPS):
            if testbed != "agent":
                continue
            for text in ax.texts:
                if text.get_position() == (j, i):
                    text.set_text(text.get_text() + "†")
                    text.set_fontstyle("italic")
    ax.tick_params(axis="y", labelsize=7)
    ax.tick_params(axis="x", labelsize=7.5)
    # Ranh giới workload (ngang) và cặp thiết bị (dọc), nhãn nhóm ở trên và bên trái.
    starts = [i for i in range(len(rows)) if i == 0 or rows[i][0] != rows[i - 1][0]]
    for i in starts[1:]:
        ax.axhline(i - 0.5, color=INK, linewidth=0.9)
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(rows)
        ax.text(-0.32, (start + end - 1) / 2, rows[start][0], transform=ax.get_yaxis_transform(),
                ha="center", va="center", rotation=90, fontsize=9, fontweight="bold")
    column = 0
    for testbed in ("pi-pi", "pi-pc-lan", "pi-aws", "agent"):
        span = sum(1 for t, _ in GROUPS if t == testbed)
        if column:
            ax.axvline(column - 0.5, color=INK, linewidth=0.9)
        ax.text(column + span / 2 - 0.5, -0.9, GROUP_TITLES[testbed], ha="center", va="bottom",
                fontsize=7.5, fontweight="bold")
        column += span
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax, shrink=0.5,
                       pad=0.015, aspect=40)
    ticks = [t for t in (10, 20, 50, 100, 200, 500, 1000, 2000, 5000) if norm.vmin <= t <= norm.vmax]
    bar.set_ticks(ticks)
    bar.set_ticklabels([str(t) for t in ticks])
    bar.minorticks_off()
    bar.set_label("Mean latency (ms), log scale")
    bar.outline.set_linewidth(0.4)
    return fig, rows, grid


def main() -> int:
    style.apply()
    table = cells()
    fig, rows, grid = draw(table)
    out = []
    for (workload, protocol, scenario, stream, _), line in zip(rows, grid):
        for (testbed, condition), value in zip(GROUPS, line):
            n = table[(table["workload"] == workload) & (table["protocol"] == protocol) &
                      (table["scenario"] == scenario) & (table["stream"] == stream) &
                      (table["testbed"] == testbed) & (table["condition"] == condition)]["n"]
            metric = ("tool_call_ms" if testbed == "agent" and scenario == "W1-S1"
                      else "native_latency_ms")
            out.append(dict(workload=workload, protocol=protocol, scenario=scenario,
                            stream=stream + 1, testbed=testbed, condition=condition,
                            metric=metric, mean_ms=value, n=int(n.iloc[0]) if len(n) else 0))
    frame = pd.DataFrame(out)
    frame["mean_ms"] = frame["mean_ms"].round(2)
    frame.to_csv(f"{STEM}.csv", index=False, float_format="%.2f")
    style.save(fig, STEM)
    print(f"ma trận {len(rows)} hàng × {len(GROUPS)} cột, ghi {STEM}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
