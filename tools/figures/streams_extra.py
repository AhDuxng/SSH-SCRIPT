#!/usr/bin/env python3
"""Hai hình bổ sung theo từng stream, cùng kiểu với `workloads.py`.

    python3 tools/figures/streams_extra.py

1. Burst W2 theo stream: `w2-mux-tt/pi_runs_reno/{4kb,8kb,16kb}/high`
   (cặp Pi → Pi, SSH3 Reno; biến duy nhất đổi là BURST của tbf). Mỗi mức burst
   một hàng, trục x là từng stream của kịch bản 1, 2, 4 stream.
   → figures/w2-fig/w2_burst_streams_mean_pi_to_pi_lan.{pdf,png,csv}

2. Heatmap mean: hàng = workload · kịch bản · giao thức · stream, cột = cặp
   thiết bị · điều kiện mạng. Số giống hệt các CSV của `workloads.py`. W1 của AI
   agent là thời gian tool call theo stream (in nghiêng, dấu †), các ô khác là
   độ trễ theo định nghĩa gốc; W4 là độ trễ phím.
   → figures/heatmap/streams_workloads_testbeds_mean.{pdf,png,csv}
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

import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
import workloads  # noqa: E402
from style import INK, PROFILE_SHORT, PROTOCOL_STYLE  # noqa: E402

OUT = data.REPO / "figures"
BURSTS = ("4kb", "8kb", "16kb")
WRITTEN: list[str] = []


# --------------------------------------------------------------------------- burst
def burst_units() -> pd.DataFrame:
    frames = []
    for burst in BURSTS:
        path = data.REPO / "w2-mux-tt" / "pi_runs_reno" / burst / "high" / "results" / "transfers.csv"
        frame = pd.read_csv(path, low_memory=False)
        frame = frame[frame["status"] == "completed"].copy()
        frame["value"] = pd.to_numeric(frame["completion_latency_ms"], errors="coerce")
        frame["category"] = frame["scenario"] + "#" + frame["stream_index"].astype(int).astype(str)
        frames.append(frame.assign(testbed="burst", condition=burst, cluster=frame["trial_id"])
                      [["testbed", "condition", "protocol", "category", "cluster", "value"]])
    return pd.concat(frames, ignore_index=True)


def build_burst() -> None:
    table = workloads.mean_table(burst_units())
    table["metric"] = "native_latency_ms"
    row = workloads.Row("burst", "", BURSTS)
    fig = workloads.figure(table, workloads.multi_stream_axis("w2"), "Output latency (ms)", row)
    stem = OUT / "w2-fig" / "w2_burst_streams_mean_pi_to_pi_lan"
    workloads.save(table, fig, stem)
    WRITTEN.extend([f"{stem}.csv", f"{stem}.pdf", f"{stem}.png"])


# --------------------------------------------------------------------------- heatmap
COLUMNS = [("pi-pi", c) for c in data.PROFILES] + [("pi-pc-lan", c) for c in data.PROFILES] \
    + [("pi-aws", "real")] + [("agent", c) for c in data.PROFILES]
# Nhãn cột heatmap ngắn: ô chỉ rộng ~0,5 in mà chữ 12,5 pt.
HEAT_X = {"low": "Low", "medium": "Med.", "high": "High", "real": "Real"}
COLUMN_GROUPS = (("pi-pi", "Pi → Pi\nemulated path"), ("pi-pc-lan", "Pi → PC\nemulated path"),
                 ("pi-aws", "Pi → cloud server\nInternet"), ("agent", "AI agent\nPC → Pi"))
SCENARIO_NAMES = {1: "1 stream", 2: "2 streams", 4: "4 streams"}


def heatmap_table() -> pd.DataFrame:
    parts = []
    for workload in ("w1", "w2", "w3", "w4"):
        units = workloads.w4_frames() if workload == "w4" else workloads.plot_frames(workload)
        table = workloads.mean_table(units)
        table["workload"] = workload.upper()
        table["metric"] = np.where(table["workload"].isin(("W1", "W2")) & (table["testbed"] == "agent"),
                                   "tool_call_per_stream_ms", "native_latency_ms")
        if workload == "w4":
            table["metric"] = table["category"].str.split("#").str[1].map(workloads.W4_METRIC)
        parts.append(table)
    return pd.concat(parts, ignore_index=True)


def heatmap_rows():
    """(workload, kịch bản, giao thức, category, nhãn kịch bản, nhãn hàng)."""
    rows = []
    for key in ("w1", "w2", "w3"):
        for scenario, count in zip(data.WORKLOADS[key].categories, (1, 2, 4)):
            for protocol in data.PROTOCOLS:
                if protocol == "mosh" and count > 1:
                    continue
                for stream in range(count):
                    label = PROTOCOL_STYLE[protocol]["label"]
                    if count > 1:
                        label += f" · stream {stream + 1}"
                    rows.append((key.upper(), SCENARIO_NAMES[count], protocol,
                                 f"{scenario}#{stream}", label))
    w4_streams = {"W4-CMD": ("interactive", "command"), "W4-OUTPUT": ("interactive", "output"),
                  "W4-MIX": ("interactive", "command", "output")}
    names = {"interactive": "key", "command": "cmd", "output": "out"}
    for scenario, streams in w4_streams.items():
        for protocol in ("ssh3", "ssh"):
            for stream in streams:
                rows.append(("W4", scenario.replace("W4-", ""), protocol, f"{scenario}#{stream}",
                             f"{PROTOCOL_STYLE[protocol]['label']} · {names[stream]}"))
    return rows


def _spans(values):
    spans, start = [], 0
    for i in range(1, len(values) + 1):
        if i == len(values) or values[i] != values[start]:
            spans.append((values[start], start, i - 1))
            start = i
    return spans


ROW_IN = 0.235        # chiều cao một hàng cho chữ 10,5 pt
CELL_FONT = 9.5       # chữ số trong ô
LEFT_IN = 2.05        # nhãn workload (xoay) + nhãn kịch bản (xoay) + nhãn hàng
TOP_IN, BOTTOM_IN = 0.6, 0.85


def draw_heatmap(rows, grid, marks, norm, cmap):
    width = style.DOUBLE_COLUMN
    height = TOP_IN + ROW_IN * len(rows) + BOTTOM_IN
    fig = plt.figure(figsize=(width, height))
    ax = fig.add_axes([LEFT_IN / width, BOTTOM_IN / height, (width - LEFT_IN - 0.05) / width,
                       ROW_IN * len(rows) / height])
    # Ô rộng ~0,5 in: số ≥ 1 000 ghi một chữ số thập phân để không tràn ô
    # (CSV vẫn giữ hai chữ số).
    charts.heatmap(ax, grid, [r[4] for r in rows],
                   [HEAT_X.get(c, c) for _, c in COLUMNS], cmap, norm,
                   fmt=lambda v: f"{v:.1f}" if v >= 1000 else f"{v:.2f}",
                   text_size=CELL_FONT)
    for text in ax.texts:
        x, y = text.get_position()
        if marks[int(round(y))][int(round(x))] == "tool_call_per_stream_ms":
            text.set_text(text.get_text() + workloads.TOOL_CALL_MARK)
            text.set_fontstyle("italic")
    workload_spans = _spans([r[0] for r in rows])
    scenario_spans = _spans([(r[0], r[1]) for r in rows])
    for _, first, _ in workload_spans[1:]:
        ax.axhline(first - 0.5, color=INK, linewidth=0.9)
    for _, first, _ in scenario_spans:
        if first and all(first != w[1] for w in workload_spans):
            ax.axhline(first - 0.5, color=INK, linewidth=0.4)
    # Nhãn kịch bản và workload đặt theo inch tính từ mép trái trục, xoay dọc.
    from matplotlib.transforms import blended_transform_factory, offset_copy
    base = blended_transform_factory(ax.transAxes, ax.transData)
    scenario_x = offset_copy(base, fig=fig, x=-(LEFT_IN - 0.40) * 72, units="points")
    bracket_x = offset_copy(base, fig=fig, x=-(LEFT_IN - 0.53) * 72, units="points")
    workload_x = offset_copy(base, fig=fig, x=-(LEFT_IN - 0.13) * 72, units="points")
    for (_, name), first, last in scenario_spans:
        ax.text(0, (first + last) / 2, name, transform=scenario_x, ha="center", va="center",
                rotation=90)
        ax.plot([0, 0], [first - 0.35, last + 0.35], transform=bracket_x,
                color=style.INK_MUTED, linewidth=0.6, clip_on=False)
    for name, first, last in workload_spans:
        ax.text(0, (first + last) / 2, name, transform=workload_x, ha="center", va="center",
                rotation=90, fontweight="bold")
    column = 0
    for key, title in COLUMN_GROUPS:
        span = sum(1 for t, _ in COLUMNS if t == key)
        if column:
            ax.axvline(column - 0.5, color=INK, linewidth=0.9)
        ax.text(column + span / 2 - 0.5, -0.7, title, ha="center", va="bottom",
                fontweight="bold")
        column += span
    cax = fig.add_axes([(LEFT_IN + 1.0) / width, 0.18 / height, (width - LEFT_IN - 2.0) / width,
                        0.1 / height])
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), cax=cax,
                       orientation="horizontal")
    ticks = [t for t in (10, 100, 1000)
             if norm.vmin <= t <= norm.vmax]
    bar.set_ticks(ticks)
    bar.set_ticklabels([str(t) for t in ticks])
    bar.minorticks_off()
    bar.ax.set_title("Mean (ms), log scale", pad=3)
    bar.outline.set_linewidth(0.4)
    return fig


def build_heatmap() -> None:
    table = heatmap_table()
    rows = heatmap_rows()
    lookup = {(r.workload, r.protocol, r.category, r.testbed, r.condition): (r.mean_ms, r.metric)
              for r in table.itertuples()}
    grid, marks = [], []
    for workload, _, protocol, category, _ in rows:
        line, mark = [], []
        for testbed, condition in COLUMNS:
            value, metric = lookup.get((workload, protocol, category, testbed, condition),
                                       (np.nan, ""))
            line.append(value)
            mark.append(metric)
        grid.append(line)
        marks.append(mark)
    finite = [v for line in grid for v in line if np.isfinite(v)]
    norm = LogNorm(vmin=min(finite) * 0.9, vmax=max(finite) * 1.05, clip=True)
    cmap = charts.sequential_cmap("#4D78A8", "latency")

    stem_dir = OUT / "heatmap"
    stem_dir.mkdir(parents=True, exist_ok=True)
    # 59 hàng chữ 9 pt cao hơn một trang, nên tách hai hình; thang màu dùng chung.
    for part, keep in (("w1_w2", ("W1", "W2")), ("w3_w4", ("W3", "W4"))):
        index = [i for i, r in enumerate(rows) if r[0] in keep]
        fig = draw_heatmap([rows[i] for i in index], [grid[i] for i in index],
                           [marks[i] for i in index], norm, cmap)
        WRITTEN.extend(style.save(fig, stem_dir / f"streams_workloads_testbeds_mean_{part}"))

    out = []
    for (workload, scenario, protocol, category, label), line, mark in zip(rows, grid, marks):
        for (testbed, condition), value, metric in zip(COLUMNS, line, mark):
            out.append(dict(workload=workload, scenario=scenario, protocol=protocol,
                            category=category, testbed=testbed, condition=condition,
                            metric=metric, mean_ms=value))
    stem = stem_dir / "streams_workloads_testbeds_mean"
    frame = pd.DataFrame(out)
    frame["mean_ms"] = frame["mean_ms"].round(2)
    frame.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")


# --------------------------------------------------------------------------- ΔM
def build_delta() -> None:
    """ΔM = (SSH3 − SSH)/SSH × 100 của mean, mỗi panel một cặp thiết bị.

    Mean gộp mọi stream của kịch bản (như harness); dùng lại `testbeds.delta_heatmap`.
    """
    import testbeds
    latencies = {w: testbeds.ordered(data.summary_table(
        testbeds.units(w), keys=("testbed", "condition", "protocol", "scenario")))
        for w in ("w1", "w2", "w3", "w4")}
    change = testbeds.delta_table(latencies)
    stem = OUT / "heatmap" / "ssh3_vs_ssh_mean_testbeds"
    stem.parent.mkdir(parents=True, exist_ok=True)
    rounded = change.copy()
    for column in ("ssh3", "ssh", "change_pct"):
        rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")
    WRITTEN.extend(style.save(testbeds.delta_heatmap(change), stem))


def main() -> int:
    style.apply()
    build_burst()
    build_heatmap()
    build_delta()
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
