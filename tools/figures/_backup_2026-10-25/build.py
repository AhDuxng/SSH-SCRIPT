#!/usr/bin/env python3
"""Vẽ toàn bộ hình W1–W4 từ `pi_runs_LAN` vào `figures/`.

    python3 tools/figures/build.py

Kết quả:
    figures/w1-fig … w4-fig/   mọi kiểu hình của từng workload
    figures/paper/             bộ hình chính đã chọn cho paper
Mỗi hình có bản .pdf (đưa vào LaTeX), .png (xem nhanh) và .csv chứa đúng các
số đã vẽ, làm tròn hai chữ số sau dấu phẩy.
"""

from __future__ import annotations

import sys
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
from style import PROFILE_SHORT, PROTOCOL_STYLE, STAT_LABELS  # noqa: E402

OUT = data.REPO / "figures"
PROFILES = data.PROFILES
STATS = data.STATS
YLABEL = {
    "w1": "Command latency (ms)",
    "w2": "Output latency (ms)",
    "w3": "Keystroke latency (ms)",
    "w4": "Keystroke latency (ms)",
}
STREAMS = {"W1-S1": 1, "W1-S2": 2, "W1-S4": 4, "W2-S1": 1, "W2-S2": 2, "W2-S4": 4,
           "W3-I1": 1, "W3-I2": 2, "W3-I4": 4}
MIB_S_TO_MBIT_S = 8 * 1.048576
WRITTEN: list[str] = []


def save_csv(frame: pd.DataFrame, stem: Path) -> None:
    rounded = frame.copy()
    for column in rounded.columns:
        if pd.api.types.is_float_dtype(rounded[column]):
            rounded[column] = rounded[column].round(2)
    target = f"{stem}.csv"
    rounded.to_csv(target, index=False, float_format="%.2f")
    WRITTEN.append(target)


def save_fig(fig, stem: Path) -> None:
    WRITTEN.extend(style.save(fig, stem))


def ordered(frame: pd.DataFrame) -> pd.DataFrame:
    order = {p: i for i, p in enumerate(data.PROTOCOLS)}
    prof = {p: i for i, p in enumerate(PROFILES)}
    stat = {s: i for i, s in enumerate(STATS)}
    key = frame.assign(_p=frame["profile"].map(prof), _r=frame["protocol"].map(order))
    sort = ["_p", "_r", "scenario"]
    if "stat" in frame:
        key["_s"] = frame["stat"].map(stat)
        sort.append("_s")
    return key.sort_values(sort).drop(columns=[c for c in ("_p", "_r", "_s") if c in key])


def rows_for(spec, table):
    rows = []
    for category, label in zip(spec.categories, spec.category_labels):
        for protocol in data.PROTOCOLS:
            if ((table["protocol"] == protocol) & (table["scenario"] == category)).any():
                suffix = " (local echo)" if (protocol, category) in LOCAL_ECHO else ""
                rows.append((protocol, category,
                             f"{PROTOCOL_STYLE[protocol]['label']} · {label}{suffix}"))
    return rows


def matrix(table, rows, column="value", stat=None):
    out = []
    for protocol, category, _ in rows:
        line = []
        for profile in PROFILES:
            sel = (table["protocol"] == protocol) & (table["scenario"] == category) & \
                  (table["profile"] == profile)
            if stat is not None:
                sel &= table["stat"] == stat
            values = table.loc[sel, column]
            line.append(float(values.iloc[0]) if len(values) else np.nan)
        out.append(line)
    return out


# --------------------------------------------------------------------------- #
# Hình theo từng workload


# Mosh ở W3 đo phản hồi do dự đoán cục bộ (không chờ server), nên giá trị dưới
# 1 ms của nó không cùng bản chất với các ô khác; đánh dấu ở nhãn hàng và loại
# khỏi việc chọn đáy thang màu để các ô còn lại vẫn phân biệt được.
LOCAL_ECHO = {("mosh", "W3-I1")}


def latency_heatmaps(table, rows, ylabel, title_prefix=""):
    fig, axes = plt.subplots(1, 3, figsize=(style.DOUBLE_COLUMN, 0.32 * len(rows) + 0.9),
                             sharey=True)
    all_values = [matrix(table, rows, stat=s) for s in STATS]
    remote = [matrix(table, [r for r in rows if (r[0], r[1]) not in LOCAL_ECHO], stat=s)
              for s in STATS]
    finite = [v for g in remote for line in g for v in line if np.isfinite(v)]
    norm = charts.log_norm(all_values, floor=min(finite) * 0.9)
    cmap = charts.sequential_cmap("#6A51A3", "latency")
    for ax, stat, values, letter in zip(axes, STATS, all_values, "abc"):
        charts.heatmap(ax, values, [r[2] for r in rows],
                       [PROFILE_SHORT[p] for p in PROFILES], cmap, norm)
        ax.set_title(f"({letter}) {STAT_LABELS[stat]} {title_prefix}".strip(), pad=4)
    fig.tight_layout(w_pad=0.8)
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=axes, shrink=0.9,
                       pad=0.015, aspect=30)
    ticks = [t for t in (20, 50, 100, 200, 500, 1000, 2000, 5000)
             if norm.vmin <= t <= norm.vmax]
    bar.set_ticks(ticks)
    bar.set_ticklabels([str(t) for t in ticks])
    bar.minorticks_off()
    bar.set_label(ylabel)
    bar.outline.set_linewidth(0.4)
    return fig


def cdf_grid(units_frame, spec, ylabel_unit, categories=None):
    categories = categories or list(zip(spec.categories, spec.category_labels))
    fig, axes = plt.subplots(len(categories), 3,
                             figsize=(style.DOUBLE_COLUMN, 1.55 * len(categories) + 0.5),
                             sharex=True, sharey=True, squeeze=False)
    present = []
    for r, (category, label) in enumerate(categories):
        for c, profile in enumerate(PROFILES):
            ax = axes[r][c]
            part = units_frame[(units_frame["profile"] == profile) &
                               (units_frame["scenario"] == category)]
            series = [(p, part[part["protocol"] == p]["value"].dropna().to_numpy())
                      for p in data.PROTOCOLS if (part["protocol"] == p).any()]
            present.extend(p for p, _ in series)
            charts.cdf_axes(ax, series, ylabel_unit if r == len(categories) - 1 else "")
            if r == 0:
                ax.set_title(style.PROFILE_LABELS[profile], pad=3)
            if c == 0:
                ax.set_ylabel(f"CDF\n{label}")
    protocols = [p for p in data.PROTOCOLS if p in present]
    style.top_legend(fig, style.protocol_handles(protocols, kind="step"))
    fig.tight_layout(h_pad=0.4, w_pad=0.6)
    return fig


def relative_change(table):
    """(SSH3 − SSH) / SSH × 100 cho từng profile, kịch bản và thống kê."""
    rows = []
    for (profile, scenario, stat), group in table.groupby(["profile", "scenario", "stat"]):
        values = dict(zip(group["protocol"], group["value"]))
        if "ssh3" in values and "ssh" in values and values["ssh"] > 0:
            rows.append(dict(profile=profile, scenario=scenario, stat=stat,
                             ssh3=values["ssh3"], ssh=values["ssh"],
                             change_pct=100 * (values["ssh3"] - values["ssh"]) / values["ssh"]))
    return pd.DataFrame(rows)


def relative_heatmaps(change, row_specs):
    """row_specs: list of (scenario, label)."""
    fig, axes = plt.subplots(1, 3, figsize=(style.DOUBLE_COLUMN, 0.32 * len(row_specs) + 1.0),
                             sharey=True)
    grids = []
    for stat in STATS:
        grid = []
        for scenario, _ in row_specs:
            line = []
            for profile in PROFILES:
                sel = change[(change["scenario"] == scenario) & (change["profile"] == profile) &
                             (change["stat"] == stat)]["change_pct"]
                line.append(float(sel.iloc[0]) if len(sel) else np.nan)
            grid.append(line)
        grids.append(grid)
    finite = [abs(v) for g in grids for line in g for v in line if np.isfinite(v)]
    limit = min(100.0, max(finite)) if finite else 1.0
    norm = TwoSlopeNorm(vmin=-limit, vcenter=0.0, vmax=limit)
    cmap = charts.diverging_cmap()
    for ax, stat, grid, letter in zip(axes, STATS, grids, "abc"):
        charts.heatmap(ax, grid, [label for _, label in row_specs],
                       [PROFILE_SHORT[p] for p in PROFILES], cmap, norm,
                       fmt=lambda v: f"{v:+.2f}%")
        ax.set_title(f"({letter}) {STAT_LABELS[stat]}", pad=4)
    fig.tight_layout(w_pad=0.8)
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=axes, shrink=0.82,
                       pad=0.045, aspect=30)
    bar.set_label("ΔM (%)")
    bar.outline.set_linewidth(0.4)
    bar.ax.text(0.5, 1.015, "SSH lower", transform=bar.ax.transAxes, ha="center",
                va="bottom", fontsize=7, color=style.INK)
    bar.ax.text(0.5, -0.015, "SSH3 lower", transform=bar.ax.transAxes, ha="center",
                va="top", fontsize=7, color=style.INK)
    return fig


def reliability_heatmap(rows, completion, completeness, row_groups=None):
    fig, axes = plt.subplots(1, 2, figsize=(style.DOUBLE_COLUMN * 0.82,
                                            0.28 * len(rows) + 1.0), sharey=True)
    cmap = charts.sequential_cmap("#B2182B", "failure").reversed()
    finite = [v for g in (completion, completeness) for line in g for v in line
              if np.isfinite(v)]
    norm = Normalize(vmin=min(finite) - 2 if finite else 0, vmax=100)
    for ax, grid, title in zip(axes, (completion, completeness),
                               ("(a) Completion rate (%)", "(b) Output completeness (%)")):
        charts.heatmap(ax, grid, rows, [PROFILE_SHORT[p] for p in PROFILES], cmap, norm)
        ax.set_title(title, pad=4)
        if row_groups:
            for boundary in row_groups:
                ax.axhline(boundary - 0.5, color=style.INK, linewidth=0.8)
    fig.tight_layout(w_pad=0.8)
    bar = fig.colorbar(plt.cm.ScalarMappable(norm=norm, cmap=cmap), ax=axes, shrink=0.9,
                       pad=0.02, aspect=30)
    bar.set_label("Rate (%)")
    bar.outline.set_linewidth(0.4)
    return fig


def build_workload(key):
    spec = data.WORKLOADS[key]
    out = OUT / f"{key}-fig"
    out.mkdir(parents=True, exist_ok=True)
    units = data.units(key)
    latency = ordered(data.summary_table(units))
    latency["streams"] = latency["scenario"].map(STREAMS)
    save_csv(latency, out / f"{key}_latency_stats")

    for stat in STATS:
        save_fig(charts.bars_by_profile(latency, spec, stat, YLABEL[key]),
                 out / f"{key}_latency_bars_{stat}")
        if key != "w4":
            save_fig(charts.lines_by_streams(latency, stat, YLABEL[key]),
                     out / f"{key}_latency_vs_streams_{stat}")

    rows = rows_for(spec, latency)
    save_fig(latency_heatmaps(latency, rows, YLABEL[key]), out / f"{key}_latency_heatmap")
    save_fig(cdf_grid(units, spec, YLABEL[key]), out / f"{key}_latency_cdf")
    save_fig(charts.boxes_by_profile(units, spec, YLABEL[key]), out / f"{key}_latency_box")

    setup = ordered(data.summary_table(data.setups(key)))
    save_csv(setup, out / f"{key}_setup_stats")
    for stat in STATS:
        save_fig(charts.bars_by_profile(setup, spec, stat, "Session setup time (ms)"),
                 out / f"{key}_setup_bars_{stat}")

    completion = ordered(data.completion_table(key))
    save_csv(completion, out / f"{key}_completion")
    states = {"w1": ["completed_pct", "timeout_pct", "other_pct"],
              "w2": ["completed_pct", "partial_pct", "timeout_pct", "other_pct"],
              "w3": ["completed_pct", "stalled_pct", "timeout_pct", "other_pct"],
              "w4": ["completed_pct", "stalled_pct", "timeout_pct", "other_pct"]}[key]
    states = [s for s in states if s == "completed_pct" or completion[s].abs().max() > 1e-9]
    keystrokes = key in ("w3", "w4")
    save_fig(charts.completion_stacked(
        completion, spec, states,
        state_labels=charts.KEYSTROKE_STATE_LABELS if keystrokes else None,
        ylabel="Share of keystrokes (%)" if keystrokes else "Share of units (%)"),
        out / f"{key}_completion_breakdown")
    save_fig(charts.completion_lollipop(completion, spec, "completion_pct", "Completion rate (%)"),
             out / f"{key}_completion_rate")
    if key in ("w1", "w2"):
        save_fig(charts.completion_lollipop(completion, spec, "completeness_pct",
                                            "Output completeness (%)"),
                 out / f"{key}_completeness_rate")
    if key == "w4":
        save_fig(charts.paired_completion(completion, spec), out / "w4_completion_vs_completeness")

    change = relative_change(latency)
    save_csv(change, out / f"{key}_ssh3_vs_ssh")
    save_fig(relative_heatmaps(change, list(zip(spec.categories, spec.category_labels))),
             out / f"{key}_ssh3_vs_ssh")

    if key == "w2":
        build_w2_extras(units, spec, out)
    if key == "w4":
        build_w4_background(out)
    return latency, completion, change, units


def build_w2_extras(units, spec, out):
    for column, name, label, factor in (
            ("first_byte_latency_ms", "first_byte", "Time to first byte (ms)", 1.0),
            ("throughput_mib_s", "throughput", "Per-stream throughput (Mbit/s)",
             MIB_S_TO_MBIT_S)):
        frame = units.copy()
        frame["value"] = pd.to_numeric(frame[column], errors="coerce") * factor
        table = ordered(data.summary_table(frame))
        save_csv(table, out / f"w2_{name}_stats")
        for stat in STATS:
            save_fig(charts.bars_by_profile(table, spec, stat, label),
                     out / f"w2_{name}_bars_{stat}")

    summary = data.read("w2", "network_summary.csv")
    # Mỗi dòng là một phía (client, server) của cùng một lượng payload, nên
    # tổng byte trên dây hai phía chia cho payload một lần.
    grouped = summary.groupby(["profile", "protocol", "scenario"])
    wire = (grouped["wire_bytes"].sum() / grouped["payload_bytes"].first()) \
        .rename("value").reset_index()
    wire["stat"] = "mean"
    wire["ci_low"] = np.nan
    wire["ci_high"] = np.nan
    wire = ordered(wire)
    save_csv(wire.drop(columns=["stat", "ci_low", "ci_high"])
             .rename(columns={"value": "wire_bytes_per_payload_byte"}), out / "w2_wire_overhead")
    save_fig(charts.bars_by_profile(wire, spec, "mean", "Wire bytes per payload byte"),
             out / "w2_wire_overhead")


W4_BACKGROUND_SPEC = data.Workload(
    "w4bg", "", "", ("W4-CMD/command", "W4-OUTPUT/output", "W4-MIX/command", "W4-MIX/output"),
    ("CMD\ncommand", "OUTPUT\noutput", "MIX\ncommand", "MIX\noutput"), "operation")


def build_w4_background(out):
    frame = data.read("w4", "background.csv")
    frame["value"] = pd.to_numeric(frame["completion_latency_ms"], errors="coerce")
    frame["scenario"] = frame["scenario"] + "/" + frame["stream_role"].str.replace("_0", "")
    spec = W4_BACKGROUND_SPEC
    table = ordered(data.summary_table(frame))
    save_csv(table, out / "w4_background_stats")
    for stat in STATS:
        save_fig(charts.bars_by_profile(table, spec, stat, "Background operation time (ms)"),
                 out / f"w4_background_bars_{stat}")


# --------------------------------------------------------------------------- #
# Bộ hình cho paper


PER_STREAM = {"w1": ("samples.csv", "stream_index"), "w2": ("transfers.csv", "stream_index"),
              "w3": ("keystrokes.csv", "stream_role")}


def per_stream_table(key, units):
    """Độ trễ của từng stream trong kịch bản 4 stream (W1–W3)."""
    four = units[pd.to_numeric(units["stream_count"], errors="coerce") == 4].copy()
    column = PER_STREAM[key][1]
    index = four[column].astype(str).str.extract(r"(\d+)$")[0].astype(int)
    four["scenario"] = "stream" + index.astype(str)
    return ordered(data.summary_table(four))


PER_STREAM_SPEC = data.Workload("per_stream", "", "", ("stream0", "stream1", "stream2", "stream3"),
                                ("#1", "#2", "#3", "#4"), "unit")


def build_paper(results):
    """Bộ hình chính, đánh số theo thứ tự đọc trong paper."""
    out = OUT / "paper"
    if out.exists():
        for old in out.glob("*.*"):
            old.unlink()
    out.mkdir(parents=True, exist_ok=True)

    for number, key in enumerate(("w1", "w2", "w3", "w4"), start=1):
        latency = results[key][0]
        stem = out / f"fig{number}_{key}_latency_mean"
        save_csv(latency[latency["stat"] == "mean"], stem)
        save_fig(charts.bars_by_profile(latency, data.WORKLOADS[key], "mean", YLABEL[key]), stem)

    tables = []
    for key in ("w1", "w2", "w3"):
        tables.append(per_stream_table(key, results[key][3]).assign(workload=key.upper()))
    w4_mix = data.w4_mix_streams(results["w4"][3], data.read("w4", "background.csv"))
    tables.append(ordered(data.summary_table(w4_mix)).assign(workload="W4"))
    stem = out / "fig5_per_stream_mean_4streams"
    save_csv(pd.concat(tables, ignore_index=True), stem)
    items = [(t, PER_STREAM_SPEC, f"{k.upper()} 4-stream\n" + YLABEL[k].split(" (")[0].lower() + " (ms)")
             for t, k in zip(tables[:3], ("w1", "w2", "w3"))]
    items.append((tables[3], data.W4_MIX_STREAMS, "W4-MIX per-stream\ntime (ms)"))
    save_fig(charts.bars_rows(items, "mean"), stem)

    stem = out / "fig6_p95_vs_streams"
    items = [(results[k][0], f"{k.upper()} P95\n" + YLABEL[k].split(" (")[0].lower() + " (ms)")
             for k in ("w1", "w2", "w3")]
    save_csv(pd.concat([results[k][0][results[k][0]["stat"] == "p95"].assign(workload=k.upper())
                        for k in ("w1", "w2", "w3")], ignore_index=True), stem)
    save_fig(charts.lines_rows(items, "p95"), stem)

    completion = results["w4"][1]
    stem = out / "fig7_w4_completion_breakdown"
    save_csv(completion, stem)
    save_fig(charts.completion_stacked(completion, data.WORKLOADS["w4"],
                                       ["completed_pct", "stalled_pct", "timeout_pct"],
                                       state_labels=charts.KEYSTROKE_STATE_LABELS,
                                       ylabel="Share of keystrokes (%)"), stem)

    stem = out / "fig8_w4_background_mean"
    background = pd.read_csv(OUT / "w4-fig" / "w4_background_stats.csv")
    save_csv(background[background["stat"] == "mean"], stem)
    save_fig(charts.bars_by_profile(background, W4_BACKGROUND_SPEC, "mean",
                                    "Background operation time (ms)"), stem)


def build_supplementary(results):
    out = OUT / "paper" / "supplementary"
    out.mkdir(parents=True, exist_ok=True)

    # (2b) Heatmap độ trễ W1, W3, W4.
    rows, frames = [], []
    for key, tag in (("w1", "W1"), ("w3", "W3"), ("w4", "W4")):
        latency = results[key][0].assign(workload=tag)
        frames.append(latency)
        for protocol, category, label in rows_for(data.WORKLOADS[key], latency):
            name = f"{category} · {label.split(' · ')[0]}" if key == "w4" else f"{tag} · {label}"
            rows.append((protocol, category, name))
    combined = pd.concat(frames, ignore_index=True)
    save_csv(combined[["workload", "profile", "protocol", "scenario", "stat", "value",
                       "ci_low", "ci_high", "n"]], out / "fig_latency_heatmap")
    fig = latency_heatmaps(combined, rows, "Latency (ms)")
    for ax in fig.axes[:3]:
        for boundary in _group_boundaries([r[2][:2] for r in rows]):
            ax.axhline(boundary - 0.5, color=style.INK, linewidth=0.8)
    save_fig(fig, out / "fig_latency_heatmap")

    # (3a) CDF độ trễ phím: W3 một stream và W4 MIX.
    w3_units, w4_units = results["w3"][3], results["w4"][3]
    both = pd.concat([w3_units[w3_units["scenario"] == "W3-I1"],
                      w4_units[w4_units["scenario"] == "W4-MIX"]], ignore_index=True)
    spec = data.Workload("cdf", "", "", ("W3-I1", "W4-MIX"),
                         ("W3, 1 stream", "W4-MIX"), "keystroke")
    save_fig(cdf_grid(both, spec, "Keystroke latency (ms)"), out / "fig_keystroke_cdf")
    cdf_table = ordered(data.summary_table(both))
    save_csv(cdf_table, out / "fig_keystroke_cdf")

    # (4a) W2: thời gian hoàn tất, ba thống kê.
    w2 = results["w2"][0]
    save_csv(w2, out / "fig_w2_completion")
    for stat in STATS:
        save_fig(charts.bars_by_profile(w2, data.WORKLOADS["w2"], stat, YLABEL["w2"]),
                 out / f"fig_w2_completion_{stat}")

    # (5a + 6a) Heatmap hoàn thành và đầy đủ, mọi workload.
    labels, completion_grid, completeness_grid, groups, tags = [], [], [], [], []
    rel_rows = []
    for key, tag in (("w1", "W1"), ("w2", "W2"), ("w3", "W3"), ("w4", "W4")):
        table = results[key][1]
        spec = data.WORKLOADS[key]
        groups.append(len(labels))
        for protocol, category, label in rows_for(spec, table):
            labels.append(f"{category} · {label.split(' · ')[0]}" if key == "w4"
                          else f"{tag} · {label}")
            tags.append(tag)
            completion_grid.append(matrix(table, [(protocol, category, "")],
                                          "completion_pct")[0])
            completeness_grid.append(matrix(table, [(protocol, category, "")],
                                            "completeness_pct")[0])
        rel_rows.append(table.assign(workload=tag))
    save_csv(pd.concat(rel_rows, ignore_index=True), out / "fig_reliability_heatmap")
    save_fig(reliability_heatmap(labels, completion_grid, completeness_grid, groups[1:]),
             out / "fig_reliability_heatmap")

    # (7a) SSH3 so với SSH.
    changes, row_specs = [], []
    for key, tag in (("w1", "W1"), ("w2", "W2"), ("w3", "W3"), ("w4", "W4")):
        spec = data.WORKLOADS[key]
        changes.append(results[key][2].assign(workload=tag))
        row_specs.extend((c, c if key == "w4" else f"{tag} · {l}")
                         for c, l in zip(spec.categories, spec.category_labels))
    change = pd.concat(changes, ignore_index=True)
    save_csv(change, out / "fig_ssh3_vs_ssh_stats")
    fig = relative_heatmaps(change, row_specs)
    for ax in fig.axes[:3]:
        for boundary in _group_boundaries([label[:2] for _, label in row_specs]):
            ax.axhline(boundary - 0.5, color=style.INK, linewidth=0.8)
    save_fig(fig, out / "fig_ssh3_vs_ssh_stats")


def _group_boundaries(tags):
    return [i for i in range(1, len(tags)) if tags[i] != tags[i - 1]]


def main() -> int:
    style.apply()
    results = {key: build_workload(key) for key in data.WORKLOADS}
    build_paper(results)
    build_supplementary(results)
    import burst  # hình burst W2 ghi thêm fig9–fig11 vào paper/, nên chạy sau build_paper
    burst.main()
    import testbeds  # fig12–fig15: W1–W4 trên ba cặp thiết bị
    testbeds.main()
    import agent  # fig16–fig22: kịch bản AI_Agent_terminal
    agent.main()
    import matrix  # fig25: ma trận độ trễ mọi stream × kịch bản × thiết bị
    matrix.main()
    import fairness  # fig23–fig24: stream nhanh nhất / chậm nhất trong cùng vòng
    fairness.main()
    print(f"đã ghi {len(WRITTEN)} tệp vào {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
