#!/usr/bin/env python3
"""Độ đều giữa các stream trong CÙNG một vòng đo — bổ sung cho fig5 và fig21.

    python3 tools/figures/fairness.py

fig5/fig21 vẽ mean của từng stream: mỗi cột là trung bình qua cả trăm vòng, nên
chênh lệch giữa các stream trong một vòng bị trung bình hoá mất. Ở đây mỗi
"vòng" là một lần mọi stream của kết nối cùng làm một đơn vị đo (một lệnh W1,
một lần truyền W2, một phím W3, sau barrier của harness). Với vòng có đủ n stream:

    spread_pct = (max − min) / mean × 100      stream chậm nhất lệch stream nhanh nhất bao nhiêu
    jain       = (Σx)² / (n · Σx²)              chỉ số công bằng Jain (1 = đều tuyệt đối)

Hình vẽ spread (dễ đọc hơn Jain, vốn dồn sát 1); CSV ghi cả hai. Điểm là mean
của spread qua mọi vòng, thanh sai số là bootstrap theo trial (script) hoặc
phiên (agent), đúng như các hình khác.

Nguồn: script = `wN-mux-tt/pi_runs_LAN/{low,medium,high}`, agent =
`AI_Agent_terminal/results/{low,medium,high}`. Mosh không có vì chỉ đo 1 stream.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import data  # noqa: E402
import style  # noqa: E402
from style import PROFILE_SHORT, PROTOCOL_STYLE  # noqa: E402

AGENT_ROOT = data.REPO / "AI_Agent_terminal" / "results-new-pc"
OUT = data.REPO / "figures" / "fairness"
PAPER = data.REPO / "figures" / "paper"
WRITTEN: list[str] = []

# nguồn → workload → (tệp, cột độ trễ, cột stream, khoá vòng, cụm bootstrap, kịch bản 2/4 stream)
SOURCES = {
    "script": {
        "w1": ("samples.csv", "latency_ms", "stream_index", ("trial_id", "sample_index"),
               "trial_id", ("W1-S2", "W1-S4")),
        "w2": ("transfers.csv", "completion_latency_ms", "stream_index",
               ("trial_id", "sample_index"), "trial_id", ("W2-S2", "W2-S4")),
        "w3": ("keystrokes.csv", "latency_ms", "stream_role", ("trial_id", "char_index"),
               "trial_id", ("W3-I2", "W3-I4")),
    },
    "agent": {
        "w1": ("w1_streams.csv", "latency_ms", "stream_index", ("session_tag", "call_no"),
               "session_tag", ("W1-S2", "W1-S4")),
        "w2": ("w2_transfers.csv", "completion_latency_ms", "stream_index",
               ("session_tag", "call_no", "sample_index"), "session_tag", ("W2-S2", "W2-S4")),
        "w3": ("w3_keystrokes.csv", "latency_ms", "stream_role",
               ("session_tag", "call_no", "char_index"), "session_tag", ("W3-I2", "W3-I4")),
    },
}
SOURCE_TITLE = {"script": "Scripted client", "agent": "AI agent"}
YLABEL = {"w1": "W1 command\nspread (%)", "w2": "W2 output\nspread (%)",
          "w3": "W3 keystroke\nspread (%)"}
STREAMS = {"W1-S2": 2, "W1-S4": 4, "W2-S2": 2, "W2-S4": 4, "W3-I2": 2, "W3-I4": 4}


def load(source: str, workload: str) -> pd.DataFrame:
    name, value, stream, _, _, scenarios = SOURCES[source][workload]
    frames = []
    for profile in data.PROFILES:
        folder = (data.results_dir(workload, profile) if source == "script"
                  else AGENT_ROOT / profile / workload)
        frame = pd.read_csv(folder / name, low_memory=False)
        frame.insert(0, "profile", profile)
        frames.append(frame)
    frame = pd.concat(frames, ignore_index=True)
    frame = frame[frame["scenario"].isin(scenarios) & frame["protocol"].isin(("ssh", "ssh3"))].copy()
    frame["value"] = pd.to_numeric(frame[value], errors="coerce")
    # Cùng quy tắc chọn mẫu với data.units: W2 chỉ lượt đủ nội dung, W3 phím đã hiện.
    if workload == "w2":
        frame.loc[frame["status"] != "completed", "value"] = np.nan
    elif workload == "w3":
        frame.loc[pd.to_numeric(frame["completed"], errors="coerce") != 1, "value"] = np.nan
    else:
        frame.loc[frame["status"] != "completed", "value"] = np.nan
    frame["stream"] = frame[stream].astype(str).str.extract(r"(\d+)$")[0].astype(int)
    return frame


def rounds(source: str, workload: str) -> pd.DataFrame:
    """Một dòng cho mỗi vòng có đủ mọi stream của kết nối."""
    frame = load(source, workload)
    keys = list(SOURCES[source][workload][3])
    cluster = SOURCES[source][workload][4]
    group_keys = ["profile", "protocol", "scenario"] + [k for k in keys if k != cluster] + [cluster]
    group_keys = list(dict.fromkeys(group_keys))
    out = []
    for key, group in frame.groupby(group_keys):
        values = group["value"].to_numpy(float)
        expected = STREAMS[key[2]]
        if len(values) != expected or not np.all(np.isfinite(values)):
            continue
        mean = values.mean()
        row = dict(zip(group_keys, key))
        row.update(streams=expected, min_ms=values.min(), max_ms=values.max(), mean_ms=mean,
                   spread_pct=100 * (values.max() - values.min()) / mean,
                   jain=values.sum() ** 2 / (expected * (values ** 2).sum()),
                   cluster=row[cluster])
        out.append(row)
    return pd.DataFrame(out)


def summarize(table: pd.DataFrame) -> pd.DataFrame:
    rng = np.random.default_rng(data.SEED)
    rows = []
    for (profile, protocol, scenario), group in table.groupby(["profile", "protocol", "scenario"]):
        clusters = [g["spread_pct"].to_numpy(float) for _, g in group.groupby("cluster")]
        draws = np.empty(data.BOOTSTRAP_ROUNDS)
        for index in range(data.BOOTSTRAP_ROUNDS):
            pick = rng.integers(0, len(clusters), len(clusters))
            draws[index] = np.concatenate([clusters[i] for i in pick]).mean()
        low, high = np.percentile(draws, [2.5, 97.5])
        rows.append(dict(profile=profile, protocol=protocol, scenario=scenario,
                         streams=int(group["streams"].iloc[0]), rounds=len(group),
                         spread_mean_pct=group["spread_pct"].mean(), ci_low=low, ci_high=high,
                         spread_median_pct=group["spread_pct"].median(),
                         spread_p95_pct=data.percentile95(group["spread_pct"].to_numpy(float)),
                         jain_mean=group["jain"].mean(),
                         fastest_median_ms=group["min_ms"].median(),
                         round_mean_median_ms=group["mean_ms"].median(),
                         slowest_median_ms=group["max_ms"].median()))
    return pd.DataFrame(rows)


def figure(tables: dict, streams: int):
    """Hàng = workload, cột = nguồn (script | agent); trục x = profile."""
    workloads = list(SOURCES["script"])
    fig, grid = plt.subplots(len(workloads), 2, figsize=(style.DOUBLE_COLUMN, 2.0 * len(workloads) + 0.4),
                             squeeze=False)
    x = np.arange(len(data.PROFILES))
    for r, workload in enumerate(workloads):
        peak = 0.0
        for c, source in enumerate(("script", "agent")):
            ax = grid[r][c]
            part = tables[(source, workload)]
            part = part[part["streams"] == streams]
            for i, protocol in enumerate(("ssh3", "ssh")):
                rows = part[part["protocol"] == protocol].set_index("profile").reindex(data.PROFILES)
                if rows["spread_mean_pct"].isna().all():
                    continue
                s = PROTOCOL_STYLE[protocol]
                y = rows["spread_mean_pct"].to_numpy(float)
                err = [y - rows["ci_low"].to_numpy(float), rows["ci_high"].to_numpy(float) - y]
                shift = (i - 0.5) * 0.08
                ax.errorbar(x + shift, y, yerr=err, color=s["color"], linestyle=s["linestyle"],
                            marker=s["marker"], markersize=4.2, linewidth=1.4,
                            markeredgecolor=s["edge"], markeredgewidth=0.6, elinewidth=0.6,
                            capsize=1.8, zorder=3)
                for xi, yi in zip(x + shift, y):
                    if np.isfinite(yi):
                        ax.annotate(f"{yi:.1f}", (xi, yi), xytext=(5 if i else -5, 0),
                                    textcoords="offset points", ha="left" if i else "right",
                                    va="center", fontsize=6, color=style.label_color(protocol))
                peak = max(peak, float(np.nanmax(rows["ci_high"].to_numpy(float))))
            ax.set_xticks(x)
            ax.set_xticklabels([PROFILE_SHORT[p] for p in data.PROFILES])
            ax.set_xlim(-0.45, len(x) - 0.55)
            ax.grid(True, axis="y")
            if r == 0:
                ax.set_title(SOURCE_TITLE[source], pad=3)
            if r == len(workloads) - 1:
                ax.set_xlabel("Network profile")
            if c == 0:
                ax.set_ylabel(YLABEL[workload])
        for c in range(2):
            grid[r][c].set_ylim(0, peak * 1.2 if peak else 1)
            if c:
                grid[r][c].tick_params(labelleft=False)
    fig.tight_layout(h_pad=0.5, w_pad=0.6)
    style.top_legend(fig, style.protocol_handles(["ssh3", "ssh"], kind="line"))
    return fig


DUMBBELL_YLABEL = {"w1": "W1 command\nlatency (ms)", "w2": "W2 output\nlatency (ms)",
                   "w3": "W3 keystroke\nlatency (ms)"}


def dumbbell(tables: dict, streams: int):
    """Mỗi vòng: stream nhanh nhất và chậm nhất. Vạch dưới = trung vị stream nhanh
    nhất, vạch trên = trung vị stream chậm nhất, chấm = trung vị trung bình vòng.

    Đọc: thanh NGẮN và CAO = mọi stream cùng chậm (một mất gói chặn cả kết nối,
    head-of-line blocking); thanh DÀI với đáy THẤP = chỉ stream gặp sự cố chậm,
    các stream khác không bị kéo theo.
    """
    workloads = list(SOURCES["script"])
    fig, grid = plt.subplots(len(workloads), 2, figsize=(style.DOUBLE_COLUMN, 2.15 * len(workloads) + 0.4),
                             squeeze=False)
    x = np.arange(len(data.PROFILES))
    for r, workload in enumerate(workloads):
        peak = 0.0
        for c, source in enumerate(("script", "agent")):
            ax = grid[r][c]
            part = tables[(source, workload)]
            part = part[part["streams"] == streams]
            for i, protocol in enumerate(("ssh3", "ssh")):
                rows = part[part["protocol"] == protocol].set_index("profile").reindex(data.PROFILES)
                s = PROTOCOL_STYLE[protocol]
                shift = (i - 0.5) * 0.30
                for xi, (_, row) in zip(x + shift, rows.iterrows()):
                    if not np.isfinite(row["slowest_median_ms"]):
                        continue
                    lo, mid, hi = (row["fastest_median_ms"], row["round_mean_median_ms"],
                                   row["slowest_median_ms"])
                    ax.vlines(xi, lo, hi, color=s["edge"], linewidth=3.2, alpha=0.85, zorder=2)
                    for value in (lo, hi):
                        ax.hlines(value, xi - 0.09, xi + 0.09, color=s["edge"], linewidth=1.4, zorder=3)
                    ax.plot(xi, mid, marker=s["marker"], markersize=4.5, color=s["color"],
                            markeredgecolor=s["edge"], markeredgewidth=0.7, zorder=4)
                    side, align = (-0.13, "right") if i == 0 else (0.13, "left")
                    for value, va in ((lo, "top"), (hi, "bottom")):
                        ax.text(xi + side, value, f"{value:.0f}", ha=align, va=va, fontsize=5.5,
                                color=style.label_color(protocol))
                    peak = max(peak, hi)
            ax.set_xticks(x)
            ax.set_xticklabels([PROFILE_SHORT[p] for p in data.PROFILES])
            ax.set_xlim(-0.6, len(x) - 0.4)
            ax.grid(True, axis="y")
            if r == 0:
                ax.set_title(SOURCE_TITLE[source], pad=3)
            if r == len(workloads) - 1:
                ax.set_xlabel("Network profile")
            if c == 0:
                ax.set_ylabel(DUMBBELL_YLABEL[workload])
        for c in range(2):
            grid[r][c].set_ylim(0, peak * 1.18 if peak else 1)
            if c:
                grid[r][c].tick_params(labelleft=False)
    fig.tight_layout(h_pad=0.5, w_pad=0.6)
    style.top_legend(fig, style.protocol_handles(["ssh3", "ssh"], kind="line"))
    return fig


def save_csv(frame: pd.DataFrame, stem: Path) -> None:
    rounded = frame.copy()
    for column in rounded.columns:
        if pd.api.types.is_float_dtype(rounded[column]):
            rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")


def main() -> int:
    style.apply()
    OUT.mkdir(parents=True, exist_ok=True)
    tables = {}
    for source in SOURCES:
        for workload in SOURCES[source]:
            table = summarize(rounds(source, workload))
            tables[(source, workload)] = table
            save_csv(table, OUT / f"{workload}_{source}_stream_spread")
    combined = pd.concat([t.assign(source=s, workload=w.upper()) for (s, w), t in tables.items()],
                         ignore_index=True)
    for streams in (2, 4):
        stem = OUT / f"stream_spread_{streams}streams"
        save_csv(combined[combined["streams"] == streams], stem)
        WRITTEN.extend(style.save(figure(tables, streams), stem))
        stem = OUT / f"fastest_slowest_{streams}streams"
        save_csv(combined[combined["streams"] == streams], stem)
        WRITTEN.extend(style.save(dumbbell(tables, streams), stem))
    stem = PAPER / "fig23_fastest_slowest_stream_4streams"
    save_csv(combined[combined["streams"] == 4], stem)
    WRITTEN.extend(style.save(dumbbell(tables, 4), stem))
    stem = PAPER / "fig24_stream_spread_4streams"
    save_csv(combined[combined["streams"] == 4], stem)
    WRITTEN.extend(style.save(figure(tables, 4), stem))
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
