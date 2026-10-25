#!/usr/bin/env python3
"""So sánh W1–W4 trên ba cặp thiết bị trong cùng một hình.

    python3 tools/figures/testbeds.py

Ba bộ dữ liệu (client → server):
    pi_runs         Raspberry Pi → Raspberry Pi, LAN có dây, netem low/medium/high
    pi_runs_LAN     Raspberry Pi → PC, LAN có dây, netem low/medium/high
    pi_runs_server  Raspberry Pi → cloud server, Internet, không giả lập mạng

Mỗi hình: một hàng cho mỗi kịch bản, một cột cho mỗi cặp thiết bị; mỗi cột có
trục y riêng vì độ trễ LAN và Internet khác nhau cả bậc. Ghi vào
`figures/testbeds/`, hình mean của W1–W4 chép sang `figures/paper/` (fig12–fig15).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.colors import Normalize, TwoSlopeNorm

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
from style import PROFILE_SHORT, STAT_LABELS  # noqa: E402

OUT = data.REPO / "figures" / "testbeds"
PAPER = data.REPO / "figures" / "paper"
WRITTEN: list[str] = []


@dataclass(frozen=True)
class Testbed:
    key: str
    folder: str
    title: str
    conditions: tuple[str, ...]
    short: str = ""


TESTBEDS = (
    Testbed("pi-pi", "pi_runs", "Raspberry Pi → Raspberry Pi\n(emulated path)",
            ("low", "medium", "high"), "Pi → Pi\nemulated path"),
    Testbed("pi-pc-lan", "pi_runs_LAN", "Raspberry Pi → PC\n(emulated path)",
            ("low", "medium", "high"), "Pi → PC\nemulated path"),
    Testbed("pi-aws", "pi_runs_server", "Raspberry Pi → cloud server\n(real-world Internet)", ("real",),
            "Pi → cloud server\nreal-world Internet"),
)
CONDITION_LABELS = {**PROFILE_SHORT, "real": "No emulation"}
YLABEL = {"w1": "Command latency (ms)", "w2": "Output latency (ms)",
          "w3": "Keystroke latency (ms)", "w4": "Keystroke latency (ms)"}


def results_dir(workload: str, testbed: Testbed, condition: str) -> Path:
    base = data.REPO / f"{workload}-mux-tt" / testbed.folder
    if condition != "real":
        return base / condition / "results"
    for candidate in (base / "artifacts" / "results", base / "results"):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(base)


def read(workload: str, name: str) -> pd.DataFrame:
    frames = []
    for testbed in TESTBEDS:
        for condition in testbed.conditions:
            frame = pd.read_csv(results_dir(workload, testbed, condition) / name,
                                low_memory=False)
            frame.insert(0, "condition", condition)
            frame.insert(0, "testbed", testbed.key)
            frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def units(workload: str) -> pd.DataFrame:
    """Cùng quy tắc với data.units(): W2 bỏ lượt partial, W3/W4 tính cả phím kẹt."""
    spec = data.WORKLOADS[workload]
    frame = read(workload, spec.units_file)
    frame["value"] = pd.to_numeric(frame[spec.value], errors="coerce")
    if workload == "w2":
        frame.loc[frame["status"] != "completed", "value"] = np.nan
    if workload in ("w3", "w4"):
        frame["is_completed"] = frame["completed"].astype(int) == 1
    else:
        frame["is_completed"] = frame["status"] == "completed"
    return frame


def ordered(table: pd.DataFrame) -> pd.DataFrame:
    tb = {t.key: i for i, t in enumerate(TESTBEDS)}
    cond = {c: i for i, c in enumerate(("low", "medium", "high", "real"))}
    proto = {p: i for i, p in enumerate(data.PROTOCOLS)}
    stat = {s: i for i, s in enumerate(data.STATS)}
    keyed = table.assign(_t=table["testbed"].map(tb), _c=table["condition"].map(cond),
                         _p=table["protocol"].map(proto))
    sort = ["_t", "_c", "scenario", "_p"]
    if "stat" in table:
        keyed["_s"] = table["stat"].map(stat)
        sort.append("_s")
    return keyed.sort_values(sort).drop(columns=[c for c in ("_t", "_c", "_p", "_s")
                                                 if c in keyed]).reset_index(drop=True)


def save_csv(frame: pd.DataFrame, stem: Path) -> None:
    rounded = frame.copy()
    for column in rounded.columns:
        if pd.api.types.is_float_dtype(rounded[column]):
            rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")


def save_fig(fig, stem: Path) -> None:
    WRITTEN.extend(style.save(fig, stem))


def testbed_grid(table: pd.DataFrame, workload: str, stat: str):
    """Hàng = kịch bản, cột = cặp thiết bị (rộng theo số điều kiện), trục y riêng."""
    spec = data.WORKLOADS[workload]
    protocols = [p for p in data.PROTOCOLS if p in set(table["protocol"])]
    widths = [len(t.conditions) + (0.6 if len(t.conditions) == 1 else 0) for t in TESTBEDS]
    rows = len(spec.categories)
    fig, grid = plt.subplots(rows, len(TESTBEDS), figsize=(style.DOUBLE_COLUMN, 2.05 * rows + 0.6),
                             gridspec_kw={"width_ratios": widths}, squeeze=False)
    every = {(r.protocol, r.scenario): None for r in table.itertuples()}
    slot = charts.slot_width(spec.categories, protocols, every)
    part = table[table["stat"] == stat]
    for r, (scenario, scenario_label) in enumerate(zip(spec.categories, spec.category_labels)):
        for c, testbed in enumerate(TESTBEDS):
            ax = grid[r][c]
            cells = part[(part["testbed"] == testbed.key) & (part["scenario"] == scenario)]
            lookup = {(row.protocol, row.condition): (row.value, row.ci_low, row.ci_high)
                      for row in cells.itertuples()}
            peak = charts.grouped_bars(
                ax, testbed.conditions, [CONDITION_LABELS[x] for x in testbed.conditions],
                protocols, lookup, "", slot=slot)
            ax.set_ylim(0, peak * 1.55 if peak > 0 else 1)
            if r == 0:
                ax.set_title(testbed.title, pad=4, fontsize=style.FONT_SIZE)
            if c == 0:
                ax.set_ylabel(f"{scenario_label}\n{YLABEL[workload]}")
            if r < rows - 1:
                ax.set_xticklabels([])
    style.top_legend(fig, style.protocol_handles(protocols))
    fig.tight_layout(h_pad=0.6, w_pad=0.5)
    return fig


def completion_heatmap(tables: dict[str, pd.DataFrame]):
    """Tỉ lệ hoàn thành: hàng = workload · giao thức · kịch bản, cột = cặp thiết bị · điều kiện."""
    columns = [(t, c) for t in TESTBEDS for c in t.conditions]
    col_labels = [CONDITION_LABELS[c] if c != "real" else "No emul." for _, c in columns]
    labels, grid, groups = [], [], []
    for workload, table in tables.items():
        spec = data.WORKLOADS[workload]
        groups.append(len(labels))
        for category, category_label in zip(spec.categories, spec.category_labels):
            for protocol in data.PROTOCOLS:
                sel = table[(table["protocol"] == protocol) & (table["scenario"] == category)]
                if sel.empty:
                    continue
                labels.append(f"{workload.upper()} · {style.PROTOCOL_STYLE[protocol]['label']}"
                              f" · {category_label}")
                line = []
                for testbed, condition in columns:
                    cell = sel[(sel["testbed"] == testbed.key) & (sel["condition"] == condition)]
                    line.append(float(cell["completion_pct"].iloc[0]) if len(cell) else np.nan)
                grid.append(line)
    fig, ax = plt.subplots(figsize=(style.DOUBLE_COLUMN, 0.27 * len(labels) + 1.4))
    finite = [v for line in grid for v in line if np.isfinite(v)]
    norm = Normalize(vmin=min(finite) - 2, vmax=100)
    cmap = charts.sequential_cmap("#B2182B", "failure").reversed()
    charts.heatmap(ax, grid, labels, col_labels, cmap, norm, text_size=style.FONT_SIZE)
    for boundary in groups[1:]:
        ax.axhline(boundary - 0.5, color=style.INK, linewidth=0.8)
    start = 0
    for testbed in TESTBEDS:
        span = len(testbed.conditions)
        if start:
            ax.axvline(start - 0.5, color=style.INK, linewidth=0.8)
        ax.text(start + span / 2 - 0.5, -0.75, testbed.short, ha="center", va="bottom",
                fontsize=style.FONT_SIZE, fontweight="bold")
        start += span
    ax.xaxis.tick_bottom()
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=ax, shrink=0.6,
                       pad=0.015, aspect=30)
    bar.set_label("Completion rate (%)")
    bar.outline.set_linewidth(0.4)
    return fig


def completion_table(workload: str) -> pd.DataFrame:
    frame = units(workload)
    table = (frame.groupby(["testbed", "condition", "protocol", "scenario"])["is_completed"]
             .agg(units="size", completion_pct=lambda s: 100 * s.mean()).reset_index())
    return ordered(table)


# Heatmap ΔM = (SSH3 − SSH)/SSH × 100 của mean, mỗi panel một cặp thiết bị.
# Panel (a) là cặp Pi → PC của các hình chính, nên đứng đầu.
DELTA_ORDER = ("pi-pi", "pi-pc-lan", "pi-aws")


def delta_table(latency: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    for workload, table in latency.items():
        mean = table[table["stat"] == "mean"]
        for (testbed, condition, scenario), group in mean.groupby(
                ["testbed", "condition", "scenario"]):
            values = dict(zip(group["protocol"], group["value"]))
            if "ssh3" in values and "ssh" in values:
                rows.append(dict(workload=workload.upper(), testbed=testbed, condition=condition,
                                 scenario=scenario, ssh3=values["ssh3"], ssh=values["ssh"],
                                 change_pct=100 * (values["ssh3"] - values["ssh"]) / values["ssh"]))
    frame = pd.DataFrame(rows)
    tb = {k: i for i, k in enumerate(DELTA_ORDER)}
    cond = {c: i for i, c in enumerate(("low", "medium", "high", "real"))}
    wl = {w.upper(): i for i, w in enumerate(data.WORKLOADS)}
    cat = {c: i for w in data.WORKLOADS.values() for i, c in enumerate(w.categories)}
    return (frame.assign(_t=frame["testbed"].map(tb), _c=frame["condition"].map(cond),
                         _w=frame["workload"].map(wl), _s=frame["scenario"].map(cat))
            .sort_values(["_t", "_w", "_s", "_c"]).drop(columns=["_t", "_c", "_w", "_s"])
            .reset_index(drop=True))


def delta_heatmap(change: pd.DataFrame):
    row_specs = []
    for key, spec in data.WORKLOADS.items():
        for category, label in zip(spec.categories, spec.category_labels):
            row_specs.append((category, category.replace("W4-MIX", "W4-Multi-Workload") if key == "w4" else f"{key.upper()} · {label}"))
    by_key = {t.key: t for t in TESTBEDS}
    testbeds = [by_key[k] for k in DELTA_ORDER]
    widths = [len(t.conditions) + (0.85 if len(t.conditions) == 1 else 0) for t in testbeds]
    fig, axes = plt.subplots(1, len(testbeds), figsize=(style.DOUBLE_COLUMN * 1.18,
                                                        0.32 * len(row_specs) + 1.25),
                             sharey=True, gridspec_kw={"width_ratios": widths})
    grids = []
    for testbed in testbeds:
        grid = []
        for scenario, _ in row_specs:
            line = []
            for condition in testbed.conditions:
                sel = change[(change["testbed"] == testbed.key) & (change["condition"] == condition)
                             & (change["scenario"] == scenario)]["change_pct"]
                line.append(float(sel.iloc[0]) if len(sel) else np.nan)
            grid.append(line)
        grids.append(grid)
    limit = 100.0
    norm = TwoSlopeNorm(vmin=-limit, vcenter=0.0, vmax=limit)
    cmap = charts.diverging_cmap()
    for ax, testbed, grid, letter in zip(axes, testbeds, grids, "abc"):
        charts.heatmap(ax, grid, [label for _, label in row_specs],
                       [CONDITION_LABELS[c] if c != "real" else "No emul." for c in testbed.conditions],
                       cmap, norm, fmt=lambda v: f"{v:+.2f}%", text_size=9)
        ax.set_title(f"({letter}) " + testbed.short.replace("\n", "\n"), pad=4, fontsize=style.FONT_SIZE)
        for boundary in [i for i in range(1, len(row_specs))
                         if row_specs[i][1][:2] != row_specs[i - 1][1][:2]]:
            ax.axhline(boundary - 0.5, color=style.INK, linewidth=0.8)
    fig.tight_layout(w_pad=0.8)
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=axes, shrink=0.82,
                       pad=0.04, aspect=30, extend="both")
    bar.set_label("ΔM (%)")
    bar.outline.set_linewidth(0.4)
    bar.ax.text(0.0, 1.06, "SSH lower", transform=bar.ax.transAxes, ha="left",
                va="bottom", fontsize=style.FONT_SIZE, color=style.INK)
    bar.ax.text(0.0, -0.06, "SSH3 lower", transform=bar.ax.transAxes, ha="left",
                va="top", fontsize=style.FONT_SIZE, color=style.INK)
    return fig


def main() -> int:
    style.apply()
    OUT.mkdir(parents=True, exist_ok=True)
    completions, latencies = {}, {}
    for number, workload in enumerate(("w1", "w2", "w3", "w4"), start=12):
        latency = ordered(data.summary_table(units(workload),
                                             keys=("testbed", "condition", "protocol",
                                                   "scenario")))
        save_csv(latency, OUT / f"{workload}_testbeds_latency_stats")
        for stat in data.STATS:
            save_fig(testbed_grid(latency, workload, stat),
                     OUT / f"{workload}_testbeds_latency_{stat}")
        stem = PAPER / f"fig{number}_{workload}_testbeds_mean"
        save_csv(latency[latency["stat"] == "mean"], stem)
        save_fig(testbed_grid(latency, workload, "mean"), stem)
        completions[workload] = completion_table(workload)
        latencies[workload] = latency
    table = pd.concat([t.assign(workload=w.upper()) for w, t in completions.items()],
                      ignore_index=True)
    save_csv(table, OUT / "testbeds_completion")
    save_fig(completion_heatmap(completions), OUT / "testbeds_completion")
    change = delta_table(latencies)
    for stem in (OUT / "testbeds_ssh3_vs_ssh_mean",
                 PAPER / "supplementary" / "fig_ssh3_vs_ssh"):
        save_csv(change, stem)
        save_fig(delta_heatmap(change), stem)
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
