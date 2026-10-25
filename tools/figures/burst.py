#!/usr/bin/env python3
"""Hình W2 theo kích thước burst của tbf (4, 8, 16 KB), profile high.

    python3 tools/figures/burst.py

Dữ liệu: `w2-mux-tt/pi_runs_reno/{4kb,8kb,16kb}/high`. Các lần chạy này dùng
cặp Pi ↔ Pi (192.168.1.201 → 192.168.1.202), SSH3 Reno, cùng binary SSH3 với
dữ liệu chính; biến duy nhất đổi giữa các thư mục là BURST trong
`set_network.sh`. metadata.json không ghi burst, nên nhãn burst lấy theo tên
thư mục (xem `w2-mux-tt/BURST_ANALYSIS.md`).

Kết quả ghi vào `figures/w2-fig/burst/`, ba hình chính chép sang `figures/paper/`.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
from style import INK, PROTOCOL_STYLE, STAT_LABELS  # noqa: E402

BURSTS = ("4kb", "8kb", "16kb")
BURST_LABELS = ("4 KB", "8 KB", "16 KB")
SCENARIOS = (("W2-S1", "1 stream"), ("W2-S2", "2 streams"), ("W2-S4", "4 streams"))
ROOT = data.REPO / "w2-mux-tt" / "pi_runs_reno"
OUT = data.REPO / "figures" / "w2-fig" / "burst"
PAPER = data.REPO / "figures" / "paper"
YLABEL = "Output latency (ms)"
STREAM_SHADES = {"W2-S1": "#9a9a9a", "W2-S2": "#5c5c5c", "W2-S4": "#1f1f1f"}
STREAM_MARKERS = {"W2-S1": "o", "W2-S2": "s", "W2-S4": "D"}
WRITTEN: list[str] = []


def results(burst: str) -> Path:
    return ROOT / burst / "high" / "results"


def read(name: str) -> pd.DataFrame:
    frames = []
    for burst in BURSTS:
        frame = pd.read_csv(results(burst) / name, low_memory=False)
        frame.insert(0, "burst", burst)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def save_csv(frame: pd.DataFrame, stem: Path) -> None:
    rounded = frame.copy()
    for column in rounded.columns:
        if pd.api.types.is_float_dtype(rounded[column]):
            rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")


def save_fig(fig, stem: Path) -> None:
    WRITTEN.extend(style.save(fig, stem))


def completion_stats() -> pd.DataFrame:
    frame = read("transfers.csv")
    frame["value"] = pd.to_numeric(frame["completion_latency_ms"], errors="coerce")
    # Như harness: lượt truyền thiếu nội dung (Mosh, 6–8 %) không có thời gian hoàn tất.
    frame.loc[frame["status"] != "completed", "value"] = np.nan
    table = data.summary_table(frame, keys=("burst", "protocol", "scenario"))
    return _order(table)


def loss_events() -> pd.DataFrame:
    """Gói netem loại ở phía server (bên gửi payload) trên mỗi lượt truyền, theo trial.

    netem rút thăm loss một lần cho mỗi skb, nên số gói bị loại chính là số sự
    kiện mất gói mà bên gửi phải khôi phục.
    """
    counters = read("network_counters.csv")
    dropped = counters[(counters["side"] == "server") &
                       (counters["counter"] == "tc.netem.dropped")]
    trials = read("trials.csv")[["burst", "trial_id", "expected_transfers"]]
    merged = dropped.merge(trials, on=["burst", "trial_id"], how="left")
    merged["value"] = merged["delta"] / merged["expected_transfers"]
    table = data.summary_table(merged, keys=("burst", "protocol", "scenario"))
    table = table[table["stat"] == "mean"]
    return _order(table)


def _order(table: pd.DataFrame) -> pd.DataFrame:
    order = {b: i for i, b in enumerate(BURSTS)}
    proto = {p: i for i, p in enumerate(data.PROTOCOLS)}
    stat = {s: i for i, s in enumerate(data.STATS)}
    return (table.assign(_b=table["burst"].map(order), _p=table["protocol"].map(proto),
                         _s=table["stat"].map(stat))
            .sort_values(["_b", "_p", "scenario", "_s"]).drop(columns=["_b", "_p", "_s"])
            .reset_index(drop=True))


def bars_by_scenario(table: pd.DataFrame, stat: str, ylabel: str, headroom=1.5):
    """Ba panel 1/2/4 stream; trục x là burst; mỗi nhóm là các giao thức."""
    protocols = [p for p in data.PROTOCOLS if p in set(table["protocol"])]
    fig, axes = plt.subplots(1, 3, figsize=(style.DOUBLE_COLUMN, 2.75), sharey=True)
    every = {(r.protocol, r.burst): None for r in table.itertuples()}
    slot = charts.slot_width(BURSTS, protocols, every)
    lookups = []
    for ax, (scenario, label) in zip(axes, SCENARIOS):
        part = table[(table["scenario"] == scenario) & (table["stat"] == stat)]
        lookups.append({(r.protocol, r.burst): (r.value, r.ci_low, r.ci_high)
                        for r in part.itertuples()})
        ax.set_title(label, pad=3)
        ax.set_xlabel("Token-bucket burst")
    charts.draw_bar_panels(axes, lookups, BURSTS, BURST_LABELS, protocols, slot, headroom,
                           ylabel)
    style.top_legend(fig, style.protocol_handles(protocols))
    fig.tight_layout(w_pad=0.6)
    return fig


def relative_change(table: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (burst, scenario, stat), group in table.groupby(["burst", "scenario", "stat"]):
        values = dict(zip(group["protocol"], group["value"]))
        if "ssh3" in values and "ssh" in values:
            rows.append(dict(burst=burst, scenario=scenario, stat=stat, ssh3=values["ssh3"],
                             ssh=values["ssh"],
                             change_pct=100 * (values["ssh3"] - values["ssh"]) / values["ssh"]))
    return _order(pd.DataFrame(rows).assign(protocol="ssh3"))


def relative_lines(change: pd.DataFrame):
    """(SSH3 − SSH)/SSH theo burst; dưới 0 là SSH3 nhanh hơn."""
    fig, axes = plt.subplots(1, 3, figsize=(style.DOUBLE_COLUMN, 2.75), sharey=True)
    x = np.arange(len(BURSTS))
    finite = change["change_pct"].abs().max()
    limit = float(np.ceil((finite * 1.25) / 10) * 10)
    points = {}
    for ax, stat, letter in zip(axes, data.STATS, "abc"):
        part = change[change["stat"] == stat]
        ax.axhspan(-limit, 0, color=style.tint(PROTOCOL_STYLE["ssh3"]["color"], 0.88), zorder=0)
        ax.axhspan(0, limit, color=style.tint(PROTOCOL_STYLE["ssh"]["color"], 0.9), zorder=0)
        ax.axhline(0, color=INK, linewidth=0.8, zorder=1)
        for scenario, label in SCENARIOS:
            rows = part[part["scenario"] == scenario].set_index("burst").reindex(list(BURSTS))
            y = rows["change_pct"].to_numpy(float)
            ax.plot(x, y, color=STREAM_SHADES[scenario], marker=STREAM_MARKERS[scenario],
                    markersize=4.5, linewidth=1.4, zorder=3, label=label)
            points.setdefault(ax, []).extend((xi, yi, STREAM_SHADES[scenario]) for xi, yi in zip(x, y))
        ax.set_xticks(x)
        ax.set_xticklabels(BURST_LABELS)
        ax.set_xlim(-0.35, len(BURSTS) - 0.35)
        ax.set_xlabel("Token-bucket burst")
        ax.set_title(f"({letter}) {STAT_LABELS[stat]}", pad=3)
        ax.grid(True, axis="both")
        ax.text(0.03, 0.97, "SSH3 slower", transform=ax.transAxes, ha="left", va="top",
                fontsize=7, color=INK)
        ax.text(0.03, 0.03, "SSH3 faster", transform=ax.transAxes, ha="left", va="bottom",
                fontsize=7, color=INK)
    axes[0].set_ylim(-limit, limit)
    axes[0].set_ylabel("ΔM (%)")
    fig.tight_layout(w_pad=0.6)
    for ax, pts in points.items():
        charts._spread_labels(ax, pts)
    handles = [plt.Line2D([0], [0], color=STREAM_SHADES[s], marker=STREAM_MARKERS[s],
                          markersize=5, linewidth=1.6, label=l) for s, l in SCENARIOS]
    style.top_legend(fig, handles)
    return fig


def main() -> int:
    style.apply()
    OUT.mkdir(parents=True, exist_ok=True)
    completion = completion_stats()
    save_csv(completion, OUT / "w2_burst_completion_stats")
    for stat in data.STATS:
        save_fig(bars_by_scenario(completion, stat, YLABEL), OUT / f"w2_burst_completion_{stat}")

    events = loss_events()
    save_csv(events, OUT / "w2_burst_loss_events")
    save_fig(bars_by_scenario(events, "mean", "Server-side netem drops\nper transfer"),
             OUT / "w2_burst_loss_events")

    change = relative_change(completion)
    save_csv(change.drop(columns="protocol"), OUT / "w2_burst_ssh3_vs_ssh")
    save_fig(relative_lines(change), OUT / "w2_burst_ssh3_vs_ssh")

    PAPER.mkdir(parents=True, exist_ok=True)
    save_csv(completion[completion["stat"] == "mean"], PAPER / "fig9_w2_burst_completion_mean")
    save_fig(bars_by_scenario(completion, "mean", YLABEL), PAPER / "fig9_w2_burst_completion_mean")
    save_csv(events, PAPER / "fig10_w2_burst_loss_events")
    save_fig(bars_by_scenario(events, "mean", "Server-side netem drops\nper transfer"),
             PAPER / "fig10_w2_burst_loss_events")
    save_csv(change.drop(columns="protocol"), PAPER / "fig11_w2_burst_ssh3_vs_ssh")
    save_fig(relative_lines(change), PAPER / "fig11_w2_burst_ssh3_vs_ssh")
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
