#!/usr/bin/env python3
"""Tỉ lệ hoàn thành, độ đầy đủ output và CDF độ trễ phím (W3, W4).

    python3 tools/figures/reliability.py

1. figures/reliability/completion_rate.{pdf,png,csv}
   figures/reliability/output_completeness.{pdf,png,csv}
   Heatmap: hàng = workload · giao thức (gộp mọi kịch bản và mọi stream: tổng đơn
   vị đạt / tổng đơn vị), cột = cặp thiết bị · điều kiện.
   Hoàn thành: W1 lệnh hoàn tất, W2 lượt truyền hoàn tất, W3/W4 phím hiện ra (kể
   cả phím kẹt, như harness); W1 1 stream của AI agent: tool call chạy xong.
   Đầy đủ: W1 nội dung lệnh khớp (Mosh không kiểm được), W2 payload khớp, W4 tệp
   lưu ra khớp probe. W3 không kiểm nội dung; agent W1 1 stream và agent W4 không
   ghi phép kiểm này. Các ô đó ghi N/A.

2. figures/w3-fig/w3_keystroke_cdf_<thiết bị>, figures/w4-fig/w4_keystroke_cdf_<thiết bị>
   Hàng = điều kiện mạng, cột = kịch bản; mọi stream của kịch bản gộp lại.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent  # noqa: E402
import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
import testbeds  # noqa: E402
import workloads  # noqa: E402
from style import INK, PROFILE_LABELS, PROFILE_SHORT, PROTOCOL_STYLE  # noqa: E402

OUT = data.REPO / "figures"
COLUMNS = [("pi-pi", c) for c in data.PROFILES] + [("pi-pc-lan", c) for c in data.PROFILES] \
    + [("pi-aws", "real")] + [("agent", c) for c in data.PROFILES]
# Nhãn cột heatmap ngắn: ô chỉ rộng ~0,5 in mà chữ 12,5 pt.
HEAT_X = {"low": "Low", "medium": "Med.", "high": "High", "real": "Real"}
COLUMN_GROUPS = (("pi-pi", "Pi → Pi\nemulated\npath"), ("pi-pc-lan", "Pi → PC\nemulated\npath"),
                 ("pi-aws", "Pi → cloud\nserver\nInternet"), ("agent", "AI agent\nPC → Pi"))
SCENARIO_LABEL = {"W1-S1": "1 stream", "W1-S2": "2 streams", "W1-S4": "4 streams",
                  "W2-S1": "1 stream", "W2-S2": "2 streams", "W2-S4": "4 streams",
                  "W3-I1": "1 stream", "W3-I2": "2 streams", "W3-I4": "4 streams",
                  "W4-CMD": "W4-CMD", "W4-OUTPUT": "W4-OUTPUT", "W4-MIX": "W4-Multi-Workload"}
WRITTEN: list[str] = []


# --------------------------------------------------------------------------- tỉ lệ
KEYS = ["workload", "testbed", "condition", "protocol"]


def _counts(frame, testbed_col, condition_col, done, checked, complete, workload):
    """Đếm theo đơn vị: tổng, hoàn thành, kiểm được nội dung, đầy đủ."""
    return pd.DataFrame({"workload": workload.upper(), "testbed": frame[testbed_col],
                         "condition": frame[condition_col], "protocol": frame["protocol"],
                         "units": 1, "done": done.astype(int), "checked": checked.astype(int),
                         "complete": complete.astype(int)})


def unit_counts(workload: str) -> pd.DataFrame:
    """Mọi đơn vị đo của workload trên bốn cặp thiết bị, gộp mọi kịch bản và stream."""
    parts = []
    script = testbeds.units(workload)
    agent_units = agent.native_units(workload).assign(testbed="agent")
    for frame, condition_col in ((script, "condition"), (agent_units, "profile")):
        if workload in ("w3", "w4"):
            done = pd.to_numeric(frame["completed"], errors="coerce").fillna(0).astype(int) == 1
        else:
            done = frame["status"] == "completed"
        if workload == "w1":
            checked = pd.to_numeric(frame["output_verifiable"], errors="coerce").fillna(0) == 1
            complete = checked & (pd.to_numeric(frame["output_complete"], errors="coerce") == 1)
        elif workload == "w2":
            checked = pd.Series(True, index=frame.index)
            complete = pd.to_numeric(frame["output_complete"], errors="coerce") == 1
        else:
            checked = complete = pd.Series(False, index=frame.index)
        parts.append(_counts(frame, "testbed", condition_col, done, checked, complete, workload))
    if workload == "w1":
        calls = agent.read("w1", "calls.csv")
        calls = calls[(calls["scenario"] == "W1-S1") & (calls["rejected"] == 0)].assign(testbed="agent")
        none = pd.Series(False, index=calls.index)
        parts.append(_counts(calls, "testbed", "profile", calls["status"] == "completed",
                             none, none, workload))
    if workload == "w4":
        # Độ đầy đủ W4 = tệp lưu ra khớp probe, một lần kiểm mỗi trial (stream gõ phím).
        streams = testbeds.read("w4", "streams.csv")
        streams = streams[streams["stream_role"] == "interactive_0"]
        ok = pd.to_numeric(streams["complete_outputs"], errors="coerce").fillna(0) == 1
        saved = _counts(streams, "testbed", "condition", pd.Series(False, index=streams.index),
                        pd.Series(True, index=streams.index), ok, workload)
        parts.append(saved.assign(units=0))
    return pd.concat(parts, ignore_index=True)


def rate_table() -> pd.DataFrame:
    counts = pd.concat([unit_counts(w) for w in ("w1", "w2", "w3", "w4")], ignore_index=True)
    table = counts.groupby(KEYS, as_index=False)[["units", "done", "checked", "complete"]].sum()
    table["completion_pct"] = 100 * table["done"] / table["units"]
    table["completeness_pct"] = np.where(table["checked"] > 0,
                                         100 * table["complete"] / table["checked"].where(
                                             table["checked"] > 0), np.nan)
    return table


def rate_rows():
    rows = []
    for key in ("w1", "w2", "w3", "w4"):
        for protocol in data.PROTOCOLS:
            if protocol == "mosh" and key == "w4":
                continue
            rows.append((key.upper(), protocol))
    return rows


def rate_heatmap(table: pd.DataFrame, column: str, label: str, workloads_shown=None):
    rows = [r for r in rate_rows() if workloads_shown is None or r[0] in workloads_shown]
    lookup = {(r.workload, r.protocol, r.testbed, r.condition): getattr(r, column)
              for r in table.itertuples()}
    grid = [[lookup.get((w, p, t, c), np.nan) for t, c in COLUMNS] for w, p in rows]
    finite = [v for line in grid for v in line if np.isfinite(v)]
    norm = Normalize(vmin=min(finite) - 2 if finite else 0, vmax=100)
    cmap = charts.sequential_cmap("#B2182B", "failure").reversed()
    fig, ax = plt.subplots(figsize=(style.DOUBLE_COLUMN, 0.32 * len(rows) + 1.35))
    labels = [PROTOCOL_STYLE[p]["label"] for _, p in rows]
    charts.heatmap(ax, grid, labels, [HEAT_X.get(c, c) for _, c in COLUMNS],
                   cmap, norm, text_size=9)
    ax.tick_params(axis="y", labelsize=style.FONT_SIZE)
    ax.tick_params(axis="x", labelsize=style.FONT_SIZE)
    tags = [r[0] for r in rows]
    starts = [i for i in range(len(rows)) if i == 0 or tags[i] != tags[i - 1]]
    for start in starts[1:]:
        ax.axhline(start - 0.5, color=INK, linewidth=0.9)
    y_axis = ax.get_yaxis_transform()
    for i, start in enumerate(starts):
        end = (starts[i + 1] if i + 1 < len(starts) else len(rows)) - 1
        ax.text(-0.155, (start + end) / 2, tags[start], transform=y_axis, ha="center",
                va="center", fontsize=style.FONT_SIZE, fontweight="bold")
    column = 0
    for key, title in COLUMN_GROUPS:
        span = sum(1 for t, _ in COLUMNS if t == key)
        if column:
            ax.axvline(column - 0.5, color=INK, linewidth=0.9)
        ax.text(column + span / 2 - 0.5, -0.9, title, ha="center", va="bottom", fontsize=style.FONT_SIZE,
                fontweight="bold")
        column += span
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax,
                       shrink=1.0 if len(rows) < 6 else 0.8, pad=0.015, aspect=25)
    bar.set_label(label)
    bar.outline.set_linewidth(0.4)
    return fig


def build_rates() -> None:
    table = rate_table()
    stem_dir = OUT / "reliability"
    stem_dir.mkdir(parents=True, exist_ok=True)
    out = table[KEYS + ["units", "done", "checked", "complete",
                        "completion_pct", "completeness_pct"]].copy()
    for column in ("completion_pct", "completeness_pct"):
        out[column] = out[column].round(2)
    # Độ đầy đủ chỉ vẽ W2: payload 100 KiB là nơi duy nhất kiểm nội dung theo từng
    # đơn vị ở mọi giao thức và mọi cặp thiết bị.
    for name, column, label, shown, part in (
            ("completion_rate", "completion_pct", "Completion rate (%)", None, out),
            ("output_completeness", "completeness_pct", "Completeness (%)", ("W2",),
             out[out["workload"] == "W2"])):
        stem = stem_dir / name
        part.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
        WRITTEN.append(f"{stem}.csv")
        WRITTEN.extend(style.save(rate_heatmap(table, column, label, shown), stem))


# --------------------------------------------------------------------------- CDF
def keystroke_units(workload: str) -> pd.DataFrame:
    script = testbeds.units(workload)[["testbed", "condition", "protocol", "scenario", "value"]]
    native = agent.native_units(workload).rename(columns={"profile": "condition"})
    native = native.assign(testbed="agent")[["testbed", "condition", "protocol", "scenario", "value"]]
    return pd.concat([script, native], ignore_index=True).dropna(subset=["value"])


def cdf_figure(units: pd.DataFrame, workload: str, row: workloads.Row):
    spec = data.WORKLOADS[workload]
    labels = [SCENARIO_LABEL[s] for s in spec.categories]
    rows = len(row.conditions)
    fig, grid = plt.subplots(rows, 3, figsize=(style.DOUBLE_COLUMN, 1.75 * rows + 0.75),
                             sharex=True, sharey=True, squeeze=False)
    part = units[units["testbed"] == row.key]
    low, high = part["value"].min(), part["value"].max()
    present = []
    for r, condition in enumerate(row.conditions):
        for c, scenario in enumerate(spec.categories):
            ax = grid[r][c]
            cell = part[(part["condition"] == condition) & (part["scenario"] == scenario)]
            series = [(p, cell[cell["protocol"] == p]["value"].to_numpy())
                      for p in data.PROTOCOLS if (cell["protocol"] == p).any()]
            present.extend(p for p, _ in series)
            charts.cdf_axes(ax, series, "Keystroke latency (ms)" if r == rows - 1 else "")
            ax.set_xlim(max(low * 0.8, 0.1), high * 1.2)
            if r == 0:
                ax.set_title(labels[c], pad=3)
            if c == 0:
                ax.set_ylabel(f"{PROFILE_LABELS[condition]}\nCDF" if condition != "real" else "CDF")
    protocols = [p for p in data.PROTOCOLS if p in present]
    style.top_legend(fig, style.protocol_handles(protocols, kind="step"))
    fig.tight_layout(h_pad=0.5, w_pad=0.6)
    return fig


def build_cdfs() -> None:
    for workload in ("w3", "w4"):
        units = keystroke_units(workload)
        for row in workloads.ROWS:
            stem = OUT / f"{workload}-fig" / f"{workload}_keystroke_cdf_{workloads.FILE_KEYS[row.key]}"
            WRITTEN.extend(style.save(cdf_figure(units, workload, row), stem))


def main() -> int:
    style.apply()
    build_rates()
    build_cdfs()
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
