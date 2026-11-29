#!/usr/bin/env python3
# Tám hình của phần Evaluation trong manuscript (E1–E8).
#
#   python3 tools/figures/evaluation.py            # vẽ cả tám hình
#   python3 tools/figures/evaluation.py e2 e7      # chỉ vẽ một số hình
#
# Kết quả nằm ở figures/evaluation/: mỗi hình có .pdf (đúng khổ in, font nhúng), .png và
# .csv chứa các số đã vẽ. Hình rộng 7,16 in dùng với \textwidth, hình 3,5 in dùng với
# \columnwidth, nên LaTeX không co giãn hình.
#
#   E1 eval_delta_overview      ΔM của SSH3 so với SSH, mọi kịch bản × đường × loss, và Remote AI Agent
#   E2 eval_w1_command_tail     W1: tỉ lệ lệnh chậm hơn x (đường thứ hai)
#   E3 eval_w2_first_byte       W2: thời gian đến byte đầu + phần còn lại, byte trên dây / byte dữ liệu
#   E4 eval_w2_reordering       W2: mất gói giả của SSH3, đảo thứ tự và RTO của SSH, đối chứng jitter
#   E5 eval_w2_burst            W2: burst của tbf 4 / 8 / 16 KB (main path, 3% loss)
#   E6 eval_w3_keystroke_tail   W3: tỉ lệ phím chậm hơn x (đường thứ hai)
#   E7 eval_w4_keystroke_cdf    W4: phân bố độ trễ phím, giữ phím timeout trong mẫu số
#   E8 eval_agent_w1_session    Remote AI Agent: thời gian phiên W1 = model + tool call, hai PC
#
# Nguồn dữ liệu:
#   E2, E3, E6, E7  wN-mux-tt/pi_runs*/…/results (đọc qua testbeds.read, cùng nguồn với các hình cũ)
#   E1              figures/heatmap/ssh3_vs_ssh_mean_testbeds_delta_ci.csv (delta_ci.py) và
#                   AI_Agent_terminal/results-new-pc/analysis/tables/tool_calls.csv
#   E4              supplementary_runs_2026-10_v2/analysis/tables/V2_*.csv (summarize_v2.py)
#   E5              w2-mux-tt/pi_runs_reno/{4kb,8kb,16kb}/high/results/transfers.csv
#   E8              AI_Agent_terminal/results-new-pc/analysis/tables/baseline_agent.csv
#
# Quy ước: SSH xanh dương + vuông + nét gạch, SSH3 đỏ nhạt + tròn + nét liền, Mosh xanh ngọc +
# tam giác + nét chấm. Trục x dùng loss mỗi chiều 0 / 1.5 / 3 % (low / medium / high trong
# set_network.sh; jitter tương ứng 0 / 4 / 16 ms).

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.lines import Line2D
from matplotlib.patches import Patch, Rectangle

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import data
import testbeds

REPO = data.REPO
OUT = REPO / "figures" / "evaluation"
SUPP = REPO / "supplementary_runs_2026-10_v2" / "analysis" / "tables"
BURST = REPO / "w2-mux-tt" / "pi_runs_reno"
AGENT = REPO / "AI_Agent_terminal" / "results-new-pc" / "analysis" / "tables"

ONE, TWO = 3.5, 7.16
INK, MUTED, GRID = "#2B3440", "#6B7480", "#E6E9EE"
P = {
    "ssh": dict(label="SSH", fill="#BCD0EA", line="#3C6FB0", marker="s", ms=4.4, ls=(0, (4.5, 1.8)),
                hatch="\\\\"),
    "ssh3": dict(label="SSH3", fill="#F5C2BC", line="#E0675C", marker="o", ms=4.8, ls="-", hatch="////"),
    "mosh": dict(label="Mosh", fill="#BFE0DA", line="#3E9B8C", marker="^", ms=5.2, ls=(0, (1, 1.5)),
                 hatch="...."),
}
WIN = {"ssh3": "#FBE0DC", "ssh": "#DDE7F4"}      # nền: giao thức nào nhanh hơn
ORDER = ("ssh", "ssh3", "mosh")
PROFILES = ("low", "medium", "high")
LOSS = {"low": "0", "medium": "1.5", "high": "3"}
LOSS_LABEL = "Loss per direction (%)"
SECOND, MAIN, INTERNET = "pi-pc-lan", "pi-pi", "pi-aws"
KEY = ["testbed", "condition", "protocol", "scenario"]
PLAIN = mticker.FuncFormatter(lambda v, _: f"{v:g}")

plt.rcParams.update({
    "font.family": "sans-serif",
    "font.sans-serif": ["Liberation Sans", "Arial", "DejaVu Sans"],
    "font.size": 7.5, "axes.titlesize": 7.5, "axes.labelsize": 7.5,
    "xtick.labelsize": 7, "ytick.labelsize": 7, "legend.fontsize": 7,
    "axes.edgecolor": INK, "axes.labelcolor": INK, "xtick.color": INK, "ytick.color": INK,
    "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "xtick.major.size": 2.5, "ytick.major.size": 2.5,
    "axes.spines.top": False, "axes.spines.right": False,
    "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.5,
    "axes.axisbelow": True, "legend.frameon": False, "hatch.linewidth": 0.45,
    "pdf.fonttype": 42, "ps.fonttype": 42, "savefig.dpi": 300,
})


# ------------------------------------------------------------------ tiện ích
def save(fig, name: str, table: pd.DataFrame) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{name}.{ext}", bbox_inches="tight", pad_inches=0.02)
    plt.close(fig)
    table.to_csv(OUT / f"{name}.csv", index=False, float_format="%.2f")
    print("wrote", OUT / name)


def legend(fig, handles, y=0.985, ncol=None, **kw):
    fig.legend(handles=handles, labels=[h.get_label() for h in handles], loc="lower center",
               bbox_to_anchor=(0.55, y), ncol=ncol or len(handles), handlelength=2.6, columnspacing=1.4,
               numpoints=1, **kw)


def tag(ax, text, pad=4):
    ax.set_title(text, loc="left", fontsize=7.5, fontweight="bold", pad=pad)


def proto_line(p, marker=True):
    s = P[p]
    return Line2D([0], [0], color=s["line"], ls=s["ls"], lw=1.5, marker=s["marker"] if marker else "",
                  ms=s["ms"], mfc=s["line"], mec="white", mew=0.6, label=s["label"])


def dot(ax, x, y, p, filled=True, size=4.0):
    s = P[p]
    ax.scatter([x], [y], s=size ** 2 * 1.15, marker=s["marker"], facecolor=s["line"] if filled else "white",
               edgecolor="white" if filled else s["line"], linewidth=0.6 if filled else 1.0, zorder=5)


def log_x(ax, lo, hi, ticks):
    ax.set_xscale("log")
    ax.set_xlim(lo, hi)
    ax.set_xticks(ticks, [f"{t:g}" for t in ticks])
    ax.xaxis.set_minor_formatter(mticker.NullFormatter())


def shade_gap(ax, x, y_ssh, y_ssh3):
    xx = np.linspace(x[0], x[-1], 200)
    a, b = np.interp(xx, x, y_ssh), np.interp(xx, x, y_ssh3)
    ax.fill_between(xx, a, b, where=b <= a, color=WIN["ssh3"], lw=0, zorder=1, interpolate=True)
    ax.fill_between(xx, a, b, where=b > a, color=WIN["ssh"], lw=0, zorder=1, interpolate=True)


# ------------------------------------------------------------------ E1
def fig_delta_overview():
    d = pd.read_csv(REPO / "figures" / "heatmap" / "ssh3_vs_ssh_mean_testbeds_delta_ci.csv")
    calls = pd.read_csv(AGENT / "tool_calls.csv")
    calls["scenario"] = calls["cell"].str.split("/").str[0]
    calls["sum"] = calls["t_tool_mean"] * calls["t_tool_n"]        # gộp Vim và Nano theo số tool call
    pooled = calls.groupby(["profile", "scenario", "protocol"])[["sum", "t_tool_n"]].sum()
    pooled = (pooled["sum"] / pooled["t_tool_n"]).unstack("protocol")
    agent = (100 * (pooled["ssh3"] - pooled["ssh"]) / pooled["ssh"]).rename("change_pct").reset_index()

    rows = ["W1-S1", "W1-S2", "W1-S4", "W2-S1", "W2-S2", "W2-S4",
            "W3-I1", "W3-I2", "W3-I4", "W4-CMD", "W4-OUTPUT", "W4-MIX"]
    cols = [(MAIN, c) for c in PROFILES] + [(SECOND, c) for c in PROFILES] + [(INTERNET, "real")] + \
           [("agent", c) for c in PROFILES]
    val = np.full((len(rows), len(cols)), np.nan)
    sig = np.ones_like(val, dtype=bool)
    out = []
    for i, r in enumerate(rows):
        for j, (tb, c) in enumerate(cols):
            if tb == "agent":
                src = agent[(agent.scenario == r) & (agent.profile == c)]
                lo = hi = np.nan
            else:
                src = d[(d.scenario == r) & (d.testbed == tb) & (d.condition == c)]
                lo, hi = (src.ci_low.iloc[0], src.ci_high.iloc[0]) if len(src) else (np.nan, np.nan)
                if len(src):
                    sig[i, j] = bool(src.excludes_zero.iloc[0])
            if len(src):
                val[i, j] = src.change_pct.iloc[0]
            out.append(dict(scenario=r, testbed=tb, condition=c, change_pct=val[i, j], ci_low=lo, ci_high=hi,
                            excludes_zero="" if tb == "agent" else int(sig[i, j])))

    fig = plt.figure(figsize=(TWO, 2.7))
    gs = fig.add_gridspec(1, 2, width_ratios=[1, 0.022], wspace=0.03)
    ax, cax = fig.add_subplot(gs[0]), fig.add_subplot(gs[1])
    cmap = LinearSegmentedColormap.from_list("div", ["#E07A6F", "#F6CFC9", "#F6F6F4", "#CCDAEE", "#7FA2D0"])
    ax.grid(False)
    im = ax.imshow(np.clip(val, -100, 100), cmap=cmap, vmin=-100, vmax=100, aspect="auto")
    for i in range(len(rows)):
        for j in range(len(cols)):
            v = val[i, j]
            if np.isnan(v):
                continue
            if not sig[i, j]:
                ax.add_patch(Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor="none", edgecolor="#9AA3AE",
                                       hatch="////", lw=0, zorder=2))
            ax.text(j, i, f"{v:+.2f}".replace("-", "−"), ha="center", va="center", fontsize=6.4, color=INK,
                    zorder=3, bbox=None if sig[i, j] else dict(boxstyle="round,pad=0.12", fc="white", ec="none"))
    ax.set_yticks(range(len(rows)), ["W4-Multi-Workload" if r == "W4-MIX" else r for r in rows])
    ax.set_xticks(range(len(cols)), [LOSS[c] for c in PROFILES] * 2 + ["–"] + [LOSS[c] for c in PROFILES])
    ax.set_xlabel(LOSS_LABEL)
    ax.tick_params(length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    for x in (2.5, 5.5, 6.5):
        ax.axvline(x, color="white", lw=3.5)
    for y in (2.5, 5.5, 8.5):
        ax.axhline(y, color="white", lw=3.5)
    # Dời nhãn (b) sang trái và (d) sang phải một chút để "(c) Real network" đủ chỗ trên cột đơn
    for x, t in ((1, "(a) Main path"), (3.85, "(b) Second emulated path"), (6, "(c) Real network"),
                 (8.15, "(d) Remote AI Agent")):
        ax.text(x, 1.015, t, transform=ax.get_xaxis_transform(), ha="center", va="bottom", fontsize=7.2,
                fontweight="bold")
    cb = fig.colorbar(im, cax=cax, ticks=[-100, -50, 0, 50, 100])
    cb.ax.set_yticklabels(["≤−100", "−50", "0", "+50", "≥+100"], fontsize=6.3)
    cb.set_label("ΔM (%)", fontsize=6.8)
    cb.outline.set_visible(False)
    save(fig, "eval_delta_overview", pd.DataFrame(out))


# ------------------------------------------------------------------ E2, E6
TAIL_AT = (100, 150, 200, 250, 300, 400, 500, 1000)


def fig_tail(workload: str):
    """Tỉ lệ mẫu chậm hơn x, hai trục log. Mẫu timeout vẫn nằm trong mẫu số."""
    if workload == "w1":
        f = testbeds.read("w1", "samples.csv")
        scen, unit, what, name = {"W1-S1": "1", "W1-S4": "4"}, "channel", "Command", "eval_w1_command_tail"
        protos = ORDER
    else:
        f = testbeds.read("w3", "keystrokes.csv")
        scen, unit, what, name = {"W3-I1": "1", "W3-I4": "4"}, "editor", "Keystroke", "eval_w3_keystroke_tail"
        protos = ("ssh", "ssh3")       # Mosh ở W3 đo dự đoán cục bộ, không so trực tiếp
    f = f[f.testbed == SECOND]
    fig, axes = plt.subplots(1, 3, figsize=(TWO, 1.8), sharex=True, sharey=True)
    out = []
    for c, cond in enumerate(PROFILES):
        ax = axes[c]
        ax.axvline(200, color=MUTED, lw=0.6, ls=(0, (2, 2)), zorder=1)
        for p in protos:
            for sc, k in scen.items():
                g = f[(f.condition == cond) & (f.protocol == p) & (f.scenario == sc)]
                if g.empty:
                    continue
                n = len(g)
                v = np.sort(g[g.status != "timeout"].latency_ms.dropna().to_numpy(float))
                y = np.maximum(100.0 * (n - np.arange(1, len(v) + 1)) / n, 100.0 / n / 2)
                ax.step(v, y, where="post", color=P[p]["line"], lw=1.5 if k == "1" else 0.8,
                        alpha=1.0 if k == "1" else 0.8, ls="-" if k == "1" else (0, (3, 1.5)), zorder=3)
                row = dict(condition=cond, loss_pct=LOSS[cond], protocol=p, scenario=sc, n=n,
                           median_ms=np.median(v), p95_ms=np.percentile(v, 95), p99_ms=np.percentile(v, 99))
                for x in TAIL_AT:
                    row[f"slower_than_{x}ms_pct"] = 100.0 * (n - np.searchsorted(v, x, side="right")) / n
                out.append(row)
        ax.set_yscale("log")
        ax.set_ylim(0.08, 100)
        ax.set_yticks([0.1, 1, 10, 100], ["0.1", "1", "10", "100"])
        ax.yaxis.set_minor_formatter(mticker.NullFormatter())
        log_x(ax, 15, 1000, [20, 50, 100, 200, 500, 1000])
        ax.grid(True, axis="both", color=GRID, lw=0.5)
        ax.set_xlabel(f"{what} latency x (ms)")
        tag(ax, f"({'abc'[c]}) {LOSS[cond]}% loss")
    axes[0].set_ylabel(f"{what}s slower than x (%)")
    hs = [Line2D([0], [0], color=P[p]["line"], lw=1.6, label=P[p]["label"]) for p in protos] + \
         [Line2D([0], [0], color=INK, lw=1.5, label=f"1 {unit}"),
          Line2D([0], [0], color=INK, lw=0.8, ls=(0, (3, 1.5)), label=f"4 {unit}s"),
          Line2D([0], [0], color=MUTED, lw=0.6, ls=(0, (2, 2)), label="200 ms")]
    legend(fig, hs, y=0.975)
    fig.tight_layout(w_pad=0.8)
    save(fig, name, pd.DataFrame(out))


# ------------------------------------------------------------------ E3
def fig_w2_first_byte():
    """Output latency của bài (byte payload cuối, chỉ lượt truyền đủ nội dung) tách tại byte đầu."""
    t = testbeds.read("w2", "transfers.csv")
    t = t[t.content_complete == 1]
    ph = t.groupby(KEY).agg(first_byte_ms=("first_byte_latency_ms", "mean"),
                            output_latency_ms=("completion_latency_ms", "mean"), n=("status", "size")).reset_index()
    ph["after_first_byte_ms"] = ph.output_latency_ms - ph.first_byte_ms
    net = testbeds.read("w2", "network_summary.csv")
    wire = net.groupby(KEY).wire_bytes_per_payload_byte.agg(["sum", "size"]).reset_index()
    assert (wire["size"] == 2).all()                     # client + server, như bảng W2 của bài
    ph = ph.merge(wire.rename(columns={"sum": "wire_bytes_per_payload_byte"}).drop(columns="size"), on=KEY)
    cols = [(SECOND, "low", "0% loss"), (SECOND, "medium", "1.5% loss"), (SECOND, "high", "3% loss"),
            (INTERNET, "real", "Real network path")]
    scen = ["W2-S1", "W2-S2", "W2-S4"]
    fig, axes = plt.subplots(2, 4, figsize=(TWO, 2.55), gridspec_kw=dict(height_ratios=[1.7, 1]), sharex=True)
    for c, (tb, cond, title) in enumerate(cols):
        for i, sc in enumerate(scen):
            for j, p in enumerate(("ssh", "ssh3")):
                r = ph[(ph.testbed == tb) & (ph.condition == cond) & (ph.protocol == p) & (ph.scenario == sc)].iloc[0]
                x, s = i + (j - 0.5) * 0.38, P[p]
                axes[0, c].bar(x, r.first_byte_ms, 0.34, color=s["line"], edgecolor=s["line"], lw=0.6, zorder=3)
                axes[0, c].bar(x, r.after_first_byte_ms, 0.34, bottom=r.first_byte_ms, color=s["fill"],
                               edgecolor=s["line"], lw=0.6, zorder=3)
                axes[1, c].bar(x, r.wire_bytes_per_payload_byte - 1.0, 0.34, bottom=1.0, color=s["fill"],
                               edgecolor=s["line"], lw=0.6, hatch=s["hatch"], zorder=3)
        tag(axes[0, c], f"({'abcd'[c]}) {title}")
        axes[0, c].set_ylim(0, None)
        axes[1, c].set_ylim(1.0, 1.3)
        axes[1, c].set_yticks([1.0, 1.1, 1.2])
        axes[1, c].set_xticks(range(3), ["1", "2", "4"])
        axes[1, c].set_xlabel("Channels")
        if c:
            axes[1, c].tick_params(labelleft=False)
    axes[0, 0].set_ylabel("Output latency (ms)")
    axes[1, 0].set_ylabel("Wire bytes per\npayload byte")
    hs = [Patch(fc=P[p]["line"], ec=P[p]["line"], label=f"{P[p]['label']} until first byte") for p in ("ssh", "ssh3")] + \
         [Patch(fc=P[p]["fill"], ec=P[p]["line"], label=f"{P[p]['label']} after first byte") for p in ("ssh", "ssh3")]
    legend(fig, hs)
    fig.tight_layout(h_pad=0.6, w_pad=0.9)
    keep = ph[ph.testbed.isin([SECOND, INTERNET, MAIN])].sort_values(KEY)
    save(fig, "eval_w2_first_byte", keep)


# ------------------------------------------------------------------ E4
def fig_w2_reordering():
    q = pd.read_csv(SUPP / "V2_qlog_loss_recovery.csv")
    t = pd.read_csv(SUPP / "V2_ssh_tcp_info.csv")
    s = pd.read_csv(SUPP / "V2_ssh3_vs_ssh.csv")
    # Khoảng tin cậy của panel (d): bootstrap theo block, SSH và SSH3 của một block đi cùng nhau
    # (cùng phương pháp với delta_ci.py), từ analysis/delta_block_ci_v2.py
    blk = pd.read_csv(SUPP / "V2_delta_block_ci.csv")
    paths = ("path1_main", "path2_second")               # điểm đặc = main path, điểm rỗng = đường thứ hai
    scen = ["W2-S1", "W2-S2", "W2-S4"]
    out = []
    fig, axes = plt.subplots(1, 4, figsize=(TWO, 1.8), gridspec_kw=dict(width_ratios=[1.25, 1, 1, 1.25]))

    ax = axes[0]                                         # (a) tỉ lệ mất gói giả của SSH3
    conds = [("lossonly", "1.5\nno jitter"), ("medium", "1.5"), ("high", "3")]
    for ci, (c, _) in enumerate(conds):
        for pi, pth in enumerate(paths):
            rows = q[(q.path == pth) & (q.workload == "W2") & (q.profile == c) & q.cell.str.startswith(("Q_qlog", "E1_"))]
            for k, sc in enumerate(scen):
                r = rows[rows.scenarios == sc]
                if r.empty or not r.packets_lost_server.iloc[0]:
                    continue
                dot(ax, ci + (pi - 0.5) * 0.34 + (k - 1) * 0.09, r.spurious_pct.iloc[0], "ssh3", filled=(pi == 0))
                out.append(dict(panel="a", path=pth, condition=c, scenario=sc, value=r.spurious_pct.iloc[0],
                                packets_lost=r.packets_lost_server.iloc[0], spurious=r.spurious.iloc[0]))
    ax.set_xticks(range(3), [l for _, l in conds])
    ax.set_xlim(-0.55, 2.55)
    ax.set_ylim(-5, 100)
    ax.set_ylabel("Spurious losses (%)")
    ax.set_xlabel(LOSS_LABEL)
    tag(ax, "(a) SSH3")

    for ax, col, lab, title, log, panel in (
            (axes[1], "reord_seen_sum", "Reordering events per conn.", "(b) SSH", True, "b"),
            (axes[2], "rto_events_per_conn", "Timeouts per connection", "(c) SSH", False, "c")):
        for ci, c in enumerate(PROFILES):
            for pi, pth in enumerate(paths):
                rows = t[(t.path == pth) & (t.workload == "W2") & (t.profile == c) & t.cell.str.startswith("E2_")]
                for k, sc in enumerate(scen):
                    r = rows[rows.scenarios == sc]
                    if r.empty:
                        continue
                    v = r[col].iloc[0] / (r.connections.iloc[0] if col == "reord_seen_sum" else 1)
                    dot(ax, ci + (pi - 0.5) * 0.34 + (k - 1) * 0.09, max(v, 0.5) if log else v, "ssh", filled=(pi == 0))
                    out.append(dict(panel=panel, path=pth, condition=c, scenario=sc, value=v))
        if log:
            ax.set_yscale("log")
            ax.set_ylim(0.35, 3000)
            ax.set_yticks([0.5, 10, 100, 1000], ["0", "10", "100", "1000"])
            ax.yaxis.set_minor_formatter(mticker.NullFormatter())
        ax.set_xticks(range(3), [LOSS[c] for c in PROFILES])
        ax.set_xlim(-0.55, 2.45)
        ax.set_ylabel(lab)
        ax.set_xlabel(LOSS_LABEL)
        tag(ax, title)

    ax = axes[3]                                         # (d) đối chứng: 1.5% loss, có và không jitter
    ax.axhline(0, color=INK, lw=0.6, zorder=1)
    ax.axhspan(0, 200, color=WIN["ssh"], lw=0, zorder=0)
    ax.axhspan(-100, 0, color=WIN["ssh3"], lw=0, zorder=0)
    e1 = s[s.experiment.str.startswith("E1_")]
    for ci, c in enumerate(("lossonly", "medium")):
        for pi, pth in enumerate(paths):
            for k, sc in enumerate(scen):
                r = e1[(e1.path == pth) & (e1.profile == c) & (e1.scenario == sc)]
                if r.empty:
                    continue
                x = ci + (pi - 0.5) * 0.36 + (k - 1) * 0.1
                b = blk[(blk.path == pth) & (blk.profile == c) & (blk.scenario == sc) & (blk.workload == "W2")]
                assert len(b) == 1 and abs(b.change_pct.iloc[0] - r.ssh3_vs_ssh_pct.iloc[0]) < 0.01
                y, lo, hi = r.ssh3_vs_ssh_pct.iloc[0], b.ci_low.iloc[0], b.ci_high.iloc[0]
                ax.errorbar([x], [y], yerr=[[y - lo], [hi - y]], fmt="none", ecolor=P["ssh3"]["line"],
                            elinewidth=0.7, capsize=1.4, zorder=3)
                dot(ax, x, y, "ssh3", filled=(pi == 0))
                out.append(dict(panel="d", path=pth, condition=c, scenario=sc, value=y, ci_low=lo, ci_high=hi))
    ax.set_ylim(-70, 200)
    ax.set_xticks([0, 1], ["No jitter", "4 ms jitter"])
    ax.set_xlim(-0.55, 1.55)
    ax.set_xlabel("1.5% loss per direction")
    ax.set_ylabel("SSH3 vs. SSH latency (%)")
    tag(ax, "(d) W2 control")

    hs = [Line2D([0], [0], ls="none", marker="o", ms=4.4, mfc=INK, mec="white", label="Main path"),
          Line2D([0], [0], ls="none", marker="o", ms=4.4, mfc="white", mec=INK, mew=1.0, label="Second emulated path"),
          Line2D([0], [0], ls="none", marker="s", ms=4.4, mfc=P["ssh"]["line"], mec="white", label="SSH"),
          Line2D([0], [0], ls="none", marker="o", ms=4.8, mfc=P["ssh3"]["line"], mec="white", label="SSH3")]
    legend(fig, hs)
    fig.tight_layout(w_pad=1.2)
    save(fig, "eval_w2_reordering", pd.DataFrame(out))


# ------------------------------------------------------------------ E5
def fig_w2_burst():
    """Burst sweep trên main path, 3% loss. Gộp mọi channel, chỉ lượt truyền đủ nội dung như E3."""
    frames = []
    for burst in ("4kb", "8kb", "16kb"):
        t = pd.read_csv(BURST / burst / "high" / "results" / "transfers.csv", low_memory=False)
        t = t[t.content_complete == 1]
        frames.append(t.groupby(["protocol", "scenario"]).completion_latency_ms.agg(mean_ms="mean", n="size")
                      .reset_index().assign(condition=burst))
    g = pd.concat(frames, ignore_index=True)
    x = np.array([0, 1, 2])
    fig, axes = plt.subplots(1, 3, figsize=(ONE, 1.8), sharey=True)
    for k, sc in enumerate(("W2-S1", "W2-S2", "W2-S4")):
        ax = axes[k]
        cells = {p: g[(g.scenario == sc) & (g.protocol == p)].set_index("condition").reindex(["4kb", "8kb", "16kb"])
                 for p in ORDER}
        shade_gap(ax, x, cells["ssh"].mean_ms.values, cells["ssh3"].mean_ms.values)
        for p, c in cells.items():
            if c.mean_ms.isna().all():
                continue
            ax.plot(x, c.mean_ms.values, color=P[p]["line"], ls=P[p]["ls"], lw=1.4, zorder=3)
            for xx, yy in zip(x, c.mean_ms.values):
                dot(ax, xx, yy, p, size=P[p]["ms"])
        ax.set_xticks(x, ["4", "8", "16"])
        ax.set_xlim(-0.35, 2.35)
        tag(ax, f"({'abc'[k]}) {sc[-1]} channel" + ("s" if sc[-1] != "1" else ""))
    axes[0].set_ylabel("Output latency (ms)")
    axes[0].set_ylim(0, None)
    axes[1].set_xlabel("Token-bucket burst (KB)")
    legend(fig, [proto_line(p) for p in ORDER], y=0.97)
    fig.tight_layout(w_pad=0.5)
    save(fig, "eval_w2_burst", g[["scenario", "protocol", "condition", "mean_ms", "n"]]
         .sort_values(["scenario", "protocol", "condition"]))


# ------------------------------------------------------------------ E7
SHOWN_AT = (100, 200, 500, 1000, 2000)


def fig_w4_keystroke_cdf():
    k = testbeds.read("w4", "keystrokes.csv")
    k = k[k.testbed == SECOND]
    scen = [("W4-CMD", "W4-CMD"), ("W4-OUTPUT", "W4-OUTPUT"), ("W4-MIX", "W4-Multi-Workload")]
    out = []
    fig, axes = plt.subplots(2, 3, figsize=(TWO, 2.55), sharex=True, sharey=True)
    for r, cond in enumerate(("medium", "high")):
        for c, (sc, sname) in enumerate(scen):
            ax = axes[r, c]
            ax.axvspan(1000, 2000, color="#F1F3F6", lw=0, zorder=0)
            for p in ("ssh", "ssh3"):
                z = k[(k.condition == cond) & (k.scenario == sc) & (k.protocol == p)]
                n = len(z)
                v = np.sort(z[z.status != "timeout"].latency_ms.dropna().to_numpy(float))
                y = 100.0 * np.arange(1, len(v) + 1) / n
                ax.step(np.r_[v, 2000], np.r_[y, y[-1]], where="post", color=P[p]["line"], lw=1.4, ls=P[p]["ls"],
                        zorder=3)
                ax.scatter([2000], [y[-1]], s=16, marker=P[p]["marker"], facecolor="white", edgecolor=P[p]["line"],
                           lw=1.0, zorder=5, clip_on=False)
                row = dict(condition=cond, loss_pct=LOSS[cond], scenario=sc, protocol=p, keystrokes=n,
                           on_time_pct=100.0 * (z.status == "completed").mean(),
                           stall_pct=100.0 * (z.status == "stall").mean(),
                           timeout_pct=100.0 * (z.status == "timeout").mean(), median_shown_ms=np.median(v))
                for x in SHOWN_AT:
                    row[f"shown_within_{x}ms_pct"] = 100.0 * np.searchsorted(v, x, side="right") / n
                out.append(row)
            log_x(ax, 15, 2000, [20, 50, 100, 200, 500, 2000])
            ax.set_ylim(0, 102)
            ax.set_yticks([0, 25, 50, 75, 100])
            ax.grid(True, axis="both", color=GRID, lw=0.5)
            tag(ax, f"({'abcdef'[r * 3 + c]}) {sname}, {LOSS[cond]}% loss")
        axes[r, 0].set_ylabel("Keystrokes shown (%)")
    for ax in axes[1]:
        ax.set_xlabel("Time after the keystroke (ms)")
    legend(fig, [proto_line("ssh", marker=False), proto_line("ssh3", marker=False),
                 Patch(fc="#F1F3F6", ec="#C9CFD8", lw=0.5, label="Stall range")])
    fig.tight_layout(h_pad=0.9, w_pad=0.8)
    save(fig, "eval_w4_keystroke_cdf", pd.DataFrame(out))


# ------------------------------------------------------------------ E8
def fig_agent_w1_session():
    """Mean thời gian phiên W1 = model request + tool call, đủ 1, 2, 4 channel (1 channel có Mosh).
    new = PC 2 (model trên GPU), old = PC 1 (không GPU, model trên CPU)."""
    a = pd.read_csv(AGENT / "baseline_agent.csv")
    a = a[(a.wl == "w1") & a.cell.isin(["W1-S1", "W1-S2", "W1-S4"])]
    cols = [("W1-S1", "1 channel", ("ssh", "ssh3", "mosh")), ("W1-S2", "2 channels", ("ssh", "ssh3")),
            ("W1-S4", "4 channels", ("ssh", "ssh3"))]
    rows = [("new", "PC 2 (GPU)"), ("old", "PC 1 (no GPU)")]
    out = []
    fig, axes = plt.subplots(2, 3, figsize=(ONE, 2.75), sharex="col", gridspec_kw=dict(width_ratios=[1.35, 1, 1]))
    for r, (pc, rlab) in enumerate(rows):
        for c, (sc, clab, protos) in enumerate(cols):
            ax = axes[r, c]
            k = len(protos)
            step = k + 0.7
            for gi, cond in enumerate(PROFILES):
                total = {}
                for j, p in enumerate(protos):
                    z = a[(a.cell == sc) & (a.profile == cond) & (a.protocol == p)].iloc[0]
                    model, tool = z[f"api_ms_mean_{pc}"] / 1000, z[f"tool_ms_mean_{pc}"] / 1000
                    s, x = P[p], gi * step + j
                    ax.bar(x, model, 0.88, facecolor="white", edgecolor=s["line"], hatch="xxxx", lw=0.6, zorder=3)
                    ax.bar(x, tool, 0.88, bottom=model, facecolor=s["fill"], edgecolor=s["line"], lw=0.6, zorder=3)
                    total[p] = model + tool
                    out.append(dict(client=rlab.split(" (")[0], scenario=sc, loss_pct=LOSS[cond], protocol=p,
                                    model_s=model, tool_s=tool, session_s=model + tool))
                out[-k + 1]["ssh3_vs_ssh_pct"] = 100 * (total["ssh3"] - total["ssh"]) / total["ssh"]
            ax.set_xticks([gi * step + (k - 1) / 2 for gi in range(3)], [LOSS[cc] for cc in PROFILES])
            ax.set_xlim(-0.8, 2 * step + k - 0.2)
            ax.set_ylim(0, None)
            ax.yaxis.set_major_locator(mticker.MaxNLocator(3, integer=True))
            ax.tick_params(axis="both", labelsize=6.3, pad=1.5)
            if r == 0:
                ax.set_title(clab, fontsize=6.9, fontweight="bold", pad=3)
        axes[r, 2].text(1.07, 0.5, rlab, transform=axes[r, 2].transAxes, rotation=270, ha="left", va="center",
                        fontsize=6.6, fontweight="bold", color=INK)
    fig.supylabel("Session time (s)", fontsize=plt.rcParams["axes.labelsize"], color=plt.rcParams["axes.labelcolor"])
    axes[1, 1].set_xlabel(LOSS_LABEL)
    hs = [Patch(fc=P[p]["fill"], ec=P[p]["line"], lw=0.6, label=f"{P[p]['label']} tool calls") for p in ("ssh", "ssh3", "mosh")] + \
         [Patch(fc="white", ec=INK, hatch="xxxx", lw=0.6, label="Model requests")]
    fig.legend(handles=hs, labels=[h.get_label() for h in hs], loc="lower center", bbox_to_anchor=(0.5, 0.985),
               ncol=2, handlelength=2.6, columnspacing=1.4)
    fig.tight_layout(h_pad=0.8, w_pad=0.5, rect=(0.02, 0, 0.96, 1))
    save(fig, "eval_agent_w1_session", pd.DataFrame(out))


FIGURES = {
    "e1": fig_delta_overview,
    "e2": lambda: fig_tail("w1"),
    "e3": fig_w2_first_byte,
    "e4": fig_w2_reordering,
    "e5": fig_w2_burst,
    "e6": lambda: fig_tail("w3"),
    "e7": fig_w4_keystroke_cdf,
    "e8": fig_agent_w1_session,
}


def main(argv: list[str]) -> int:
    for key in (argv or list(FIGURES)):
        FIGURES[key.lower()]()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
