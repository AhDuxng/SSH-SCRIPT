#!/usr/bin/env python3
"""Hình đường theo mức suy hao (Low / Medium / High) cho kết quả agent_self, W1–W4.

    python3 agent_self/plot_loss_lines.py results-new-pc

Mỗi workload: MỘT hình tổng + BA hình theo stream, cùng kiểu (trục x = loss mỗi chiều,
mỗi giao thức một đường, điểm = mean, râu = KTC 95 % bootstrap theo PHIÊN agent — các mẫu
trong cùng một phiên không độc lập nên lấy mẫu lại cả phiên).

  Tổng      mean thời gian một tool call (nối → làm → ngắt), gộp ba kịch bản; chỉ SSH/SSH3
            vì Mosh chỉ có kịch bản một stream.
  W1        S1 / S2 / S4: độ trễ lệnh đo trong connection (`w1_streams.latency_ms`).
            S1 do agent chạy client gốc nên không có số trong connection → dùng t_tool.
  W2        S1 / S2 / S4: thời điểm quan sát đủ 100 KiB (`content_complete_latency_ms`).
  W3        I1 / I2 / I4: echo từng phím (gộp vim + nano).
  W4        ba stream chạy ĐỒNG THỜI của W4-MIX: phím editor, lệnh nền ngắn, cat 1 MiB nền.

Mean chỉ tính trên mẫu hoàn tất; điểm nào hoàn tất < 95 % được ghi tỷ lệ cạnh điểm, vì
khi đó mean lạc quan (chỉ còn mẫu may mắn). Mỗi điểm vẽ kèm đường mảnh cho từng stream
(stream_index) để thấy các stream trong cùng connection có lệch nhau không.

Ra `<results>/analysis/loss_lines/`: `wN_<panel>.png|pdf`, `wN_all.png|pdf` (4 panel một hàng)
và `loss_lines.csv`, `loss_lines_per_stream.csv` (đúng số đã vẽ).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))

from harness.plotting import PROTOCOL_STYLE, save_figure, use_paper_style  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

PROFILES = ("low", "medium", "high")
X_LABELS = ("Low\n0 %", "Medium\n1.5 %", "High\n3 %")
PROTOCOLS = ("ssh", "ssh3", "mosh")
LABEL = {"ssh": "SSH", "ssh3": "SSH3", "mosh": "Mosh"}
MARKER = {"ssh": "s", "ssh3": "o", "mosh": "^"}
RNG = np.random.default_rng(20261023)
REPS = 2000


def read(base: Path, workload: str, name: str) -> pd.DataFrame:
    frames = []
    for profile in PROFILES:
        path = base / profile / workload / name
        if path.exists():
            frame = pd.read_csv(path, low_memory=False)
            frame.insert(0, "profile", profile)
            frames.append(frame)
    return pd.concat(frames, ignore_index=True)


# Mean + KTC 95 % bootstrap theo phiên: lấy mẫu lại session_tag, gộp mọi mẫu của phiên.
def session_ci(values: pd.Series, sessions: pd.Series):
    groups = [g.to_numpy(dtype=float) for _, g in values.groupby(sessions.values)]
    sums = np.array([g.sum() for g in groups])
    counts = np.array([len(g) for g in groups])
    if counts.sum() == 0:
        return np.nan, np.nan, np.nan
    pick = RNG.integers(0, len(groups), (REPS, len(groups)))
    means = sums[pick].sum(axis=1) / counts[pick].sum(axis=1)
    return float(sums.sum() / counts.sum()), float(np.percentile(means, 2.5)), \
        float(np.percentile(means, 97.5))


# Bảng một panel: mỗi (profile, protocol) một điểm; `ok` = mẫu hoàn tất.
def summarize(frame: pd.DataFrame, value: str, panel: str, workload: str, metric: str):
    rows, streams = [], []
    for (profile, protocol), group in frame.groupby(["profile", "protocol"]):
        done = group[group["ok"]]
        mean, low, high = session_ci(done[value], done["session_tag"])
        rows.append({"workload": workload, "panel": panel, "metric": metric, "profile": profile,
                     "protocol": protocol, "mean_ms": mean, "ci_low_ms": low, "ci_high_ms": high,
                     "median_ms": done[value].median(), "p95_ms": done[value].quantile(.95),
                     "samples": len(group), "completed": len(done),
                     "completion_pct": 100 * len(done) / len(group) if len(group) else np.nan,
                     "sessions": group["session_tag"].nunique()})
        if "stream_index" in group:
            for index, sub in done.groupby("stream_index"):
                streams.append({"workload": workload, "panel": panel, "profile": profile,
                                "protocol": protocol, "stream_index": int(index),
                                "stream_role": sub["stream_role"].iloc[0] if "stream_role" in sub else "",
                                "mean_ms": sub[value].mean(), "median_ms": sub[value].median(),
                                "n": len(sub)})
    return rows, streams


def panels_for(base: Path, workload: str):
    """[(panel_key, title, metric, frame có cột value/ok/protocol/profile/session_tag)]"""
    calls = read(base, workload, "calls.csv")
    calls = calls[calls["rejected"] == 0].copy()
    calls["ok"] = calls["status"] == "completed"
    calls["value"] = calls["t_tool_ms"]
    out = [("total", "All scenarios\nagent tool call", "t_tool_ms",
            calls[calls["protocol"].isin(["ssh", "ssh3"])])]

    if workload == "w1":
        rows = read(base, "w1", "w1_streams.csv")
        rows["ok"], rows["value"] = rows["status"] == "completed", rows["latency_ms"]
        s1 = calls[calls["scenario"] == "W1-S1"]
        out.append(("S1", "1 stream (S1)\ntool call (native client)", "t_tool_ms", s1))
        for scenario, n in (("W1-S2", 2), ("W1-S4", 4)):
            out.append((scenario[-2:], f"{n} streams ({scenario[-2:]})\ncommand latency",
                        "latency_ms", rows[rows["scenario"] == scenario]))
    elif workload == "w2":
        rows = read(base, "w2", "w2_transfers.csv")
        rows["ok"] = rows["content_complete"] == 1
        rows["value"] = rows["content_complete_latency_ms"]
        for scenario, n in (("W2-S1", 1), ("W2-S2", 2), ("W2-S4", 4)):
            out.append((scenario[-2:], f"{n} stream{'s' * (n > 1)} ({scenario[-2:]})\n100 KiB output",
                        "content_complete_latency_ms", rows[rows["scenario"] == scenario]))
    elif workload == "w3":
        rows = read(base, "w3", "w3_keystrokes.csv")
        rows["ok"], rows["value"] = rows["completed"] == 1, rows["latency_ms"]
        rows["stream_index"] = rows["stream_role"].str.rsplit("_", n=1).str[-1].astype(int)
        for scenario, n in (("W3-I1", 1), ("W3-I2", 2), ("W3-I4", 4)):
            out.append((scenario[-2:], f"{n} stream{'s' * (n > 1)} ({scenario[-2:]})\nkeystroke echo",
                        "latency_ms", rows[rows["scenario"] == scenario]))
    elif workload == "w4":
        keys = read(base, "w4", "w4_keystrokes.csv")
        keys["ok"], keys["value"] = keys["completed"] == 1, keys["latency_ms"]
        background = read(base, "w4", "w4_background.csv")
        background["ok"] = background["status"] == "completed"
        background["value"] = background["completion_latency_ms"]
        mix_keys = keys[keys["scenario"] == "W4-MIX"]
        mix_bg = background[background["scenario"] == "W4-MIX"]
        out += [("key", "W4-MIX stream 1\neditor keystroke", "latency_ms", mix_keys),
                ("cmd", "W4-MIX stream 2\nbackground command", "completion_latency_ms",
                 mix_bg[mix_bg["stream_role"] == "command_0"]),
                ("out", "W4-MIX stream 3\nbackground cat 1 MiB", "completion_latency_ms",
                 mix_bg[mix_bg["stream_role"] == "output_0"])]
    return out


def draw(ax, table: pd.DataFrame, per_stream: pd.DataFrame, title: str, ylabel: str):
    x = np.arange(len(PROFILES))
    for protocol in PROTOCOLS:
        d = table[table["protocol"] == protocol].set_index("profile").reindex(PROFILES)
        if d["mean_ms"].isna().all():
            continue
        color = PROTOCOL_STYLE[protocol]["color"]
        # Từng stream: đường mảnh, cùng màu, phía sau.
        s = per_stream[per_stream["protocol"] == protocol]
        if s["stream_index"].nunique() > 1:
            for _, one in s.groupby("stream_index"):
                one = one.set_index("profile").reindex(PROFILES)
                ax.plot(x, one["mean_ms"], color=color, linewidth=0.6, alpha=0.45, zorder=1)
        ax.errorbar(x, d["mean_ms"], yerr=[d["mean_ms"] - d["ci_low_ms"], d["ci_high_ms"] - d["mean_ms"]],
                    color=color, marker=MARKER[protocol], markersize=4.5, linewidth=1.4,
                    capsize=2.5, elinewidth=0.9, label=LABEL[protocol], zorder=3)
        for xi, (_, row) in zip(x, d.iterrows()):
            if row["completion_pct"] < 95:
                ax.annotate(f"{row['completion_pct']:.0f}%", (xi, row["mean_ms"]),
                            textcoords="offset points", xytext=(5, 4), fontsize=6, color=color)
    ax.set_xticks(x, X_LABELS)
    ax.set_xlim(-0.25, len(PROFILES) - 0.75)
    ax.set_ylim(bottom=0)
    ax.set_xlabel("Loss per direction")
    ax.set_ylabel(ylabel)
    ax.set_title(title, fontsize=8)


def main(argv) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results")
    args = parser.parse_args(argv[1:])
    base = Path(args.results)
    out = base / "analysis" / "loss_lines"
    use_paper_style()
    all_rows, all_streams = [], []
    for workload in ("w1", "w2", "w3", "w4"):
        panels = panels_for(base, workload)
        fig_all, axes = plt.subplots(1, len(panels), figsize=(2.1 * len(panels), 2.6))
        for ax_all, (key, title, metric, frame) in zip(axes, panels):
            rows, streams = summarize(frame, "value", key, workload, metric)
            all_rows += rows
            all_streams += streams
            table, per_stream = pd.DataFrame(rows), pd.DataFrame(streams or None,
                                                                 columns=["protocol", "stream_index",
                                                                          "profile", "mean_ms"])
            ylabel = "Tool-call time (ms)" if metric == "t_tool_ms" else "Latency (ms)"
            heading = f"{workload.upper()} · {title}"
            heading = heading.replace("\n", " · ", 1) if len(heading) < 40 else heading
            fig, ax = plt.subplots(figsize=(2.4, 2.6))
            draw(ax, table, per_stream, heading, ylabel)
            ax.legend(fontsize=6.5, loc="upper left")
            save_figure(fig, out, f"{workload}_{key}")
            draw(ax_all, table, per_stream, title, ylabel)
        # Chú giải chung: gom mọi giao thức có mặt (Mosh chỉ ở panel một stream).
        handles = {}
        for ax_all in axes:
            for handle, label in zip(*ax_all.get_legend_handles_labels()):
                handles.setdefault(label, handle)
        fig_all.legend(handles.values(), handles.keys(), loc="upper center", ncol=len(handles),
                       bbox_to_anchor=(0.5, 0.93), fontsize=7)
        fig_all.suptitle(f"{workload.upper()} — AI agent, PC → Raspberry Pi (mean, 95 % CI by session; "
                         "% = completed samples where < 95 %)", fontsize=9)
        fig_all.tight_layout(rect=(0, 0, 1, 0.88))
        save_figure(fig_all, out, f"{workload}_all")
    pd.DataFrame(all_rows).to_csv(out / "loss_lines.csv", index=False, float_format="%.3f")
    pd.DataFrame(all_streams).to_csv(out / "loss_lines_per_stream.csv", index=False,
                                     float_format="%.3f")
    print(f"đã ghi hình và CSV vào {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
