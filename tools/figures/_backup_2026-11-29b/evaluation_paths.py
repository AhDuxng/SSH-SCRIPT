#!/usr/bin/env python3
# Các hình Evaluation vẽ đủ ba đường (Main emulated path, Second emulated path, Real network path) theo cùng
# bố cục 7 cột như Table 7, và hình tool-call time của Remote AI Agent (2026-11-17).
#
#   python3 tools/figures/evaluation_paths.py            # vẽ cả năm hình
#   python3 tools/figures/evaluation_paths.py w1 agent   # chỉ vẽ một số hình
#
# Kết quả nằm ở figures/evaluation/ (.pdf, .png, .csv), dùng cùng style và nguồn dữ liệu với
# tools/figures/evaluation.py:
#   eval_w1_command_tail_paths     W1: tỉ lệ lệnh chậm hơn x, 1 và 4 channel
#   eval_w2_first_byte_paths       W2: output latency tách tại byte đầu, byte trên dây / byte dữ liệu
#   eval_w3_keystroke_tail_paths   W3: tỉ lệ phím chậm hơn x, 1 và 4 editor
#   eval_w4_keystroke_cdf_paths    W4: phân bố độ trễ phím, CMD / OUTPUT / Multi-Workload
#   eval_agent_tool_call           Remote AI Agent (PC 2): mean tool-call time của W1–W4, gồm cả call lỗi
# Đặt biến môi trường AP_CACHE=<thư mục> để lưu tạm dữ liệu đã đọc giữa các lần chạy.
from __future__ import annotations
import os, sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import evaluation as E
import testbeds

P, INK, MUTED, GRID, TWO, ONE, LOSS = E.P, E.INK, E.MUTED, E.GRID, E.TWO, E.ONE, E.LOSS
OUT = REPO / "figures" / "evaluation"
CACHE = Path(os.environ["AP_CACHE"]) if os.environ.get("AP_CACHE") else None
COLS = [("pi-pi", "low"), ("pi-pi", "medium"), ("pi-pi", "high"),
        ("pi-pc-lan", "low"), ("pi-pc-lan", "medium"), ("pi-pc-lan", "high"), ("pi-aws", "real")]
COLTITLE = ["0% loss", "1.5% loss", "3% loss", "0% loss", "1.5% loss", "3% loss", "No emulation"]
GROUPS = [("Main emulated path", 0, 2), ("Second emulated path", 3, 5), ("Real network path", 6, 6)]
PATHNAME = {"pi-pi": "Main emulated path", "pi-pc-lan": "Second emulated path", "pi-aws": "Real network path"}
# Chiều cao hình (inch). Phần đầu (legend, tên đường, tên cột) và phần chân (nhãn trục x) giữ kích thước
# tuyệt đối, nên đổi chiều cao chỉ đổi chiều cao các ô. Ghi đè tạm: AP_HEIGHTS="tail=2.3,w4=2.9".
HEIGHT = dict(tail=2.15, tail3=2.85, w2=2.30, w4=2.75, agent=2.55)
for _kv in filter(None, os.environ.get("AP_HEIGHTS", "").split(",")):
    HEIGHT[_kv.split("=")[0].strip()] = float(_kv.split("=")[1])


def load(workload, name):
    if CACHE is None:
        return testbeds.read(workload, name)
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"ap_{workload}_{name}.pkl"
    if f.exists():
        return pd.read_pickle(f)
    d = testbeds.read(workload, name)
    d.to_pickle(f)
    return d


def grid(nrows, height, top, bottom, left=0.072, right=0.975, hspace=0.16, wspace=0.10, sharey="row"):
    fig = plt.figure(figsize=(TWO, height))
    gs = fig.add_gridspec(nrows, 9, width_ratios=[1, 1, 1, 0.16, 1, 1, 1, 0.16, 1], wspace=wspace, hspace=hspace,
                          left=left, right=right, top=top, bottom=bottom)
    idx = [0, 1, 2, 4, 5, 6, 8]
    axes = np.empty((nrows, 7), dtype=object)
    for r in range(nrows):
        for c, k in enumerate(idx):
            kw = {}
            if r or c:
                kw["sharex"] = axes[0, 0]
            if sharey == "row" and c:
                kw["sharey"] = axes[r, 0]
            axes[r, c] = fig.add_subplot(gs[r, k], **kw)
    return fig, axes


def headers(fig, axes, y_gap=0.055, line_gap=0.012):
    for c in range(7):
        axes[0, c].set_title(COLTITLE[c], fontsize=6.8, pad=2.5, color=INK)
    top = axes[0, 0].get_position().y1
    h = fig.get_figheight()
    for name, a, b in GROUPS:
        x0, x1 = axes[0, a].get_position().x0, axes[0, b].get_position().x1
        y = top + 0.19 / h
        fig.add_artist(Line2D([x0, x1], [y, y], color=INK, lw=0.6, transform=fig.transFigure))
        fig.text((x0 + x1) / 2, y + 0.03 / h, name, ha="center", va="bottom", fontsize=7.4, fontweight="bold",
                 color=INK)


def rowlabel(ax, text):
    ax.text(1.06, 0.5, text, transform=ax.transAxes, rotation=270, ha="left", va="center", fontsize=6.8,
            color=INK, fontweight="bold", linespacing=1.0, multialignment="center")


def save(fig, name, table):
    OUT.mkdir(parents=True, exist_ok=True)
    for ext in ("pdf", "png"):
        fig.savefig(OUT / f"{name}.{ext}", dpi=300)
    plt.close(fig)
    table.to_csv(OUT / f"{name}.csv", index=False, float_format="%.2f")
    print("wrote", name)


# ------------------------------------------------------------------ W1, W3: tỉ lệ mẫu chậm hơn x
def fig_tail(workload):
    if workload == "w1":
        f = load("w1", "samples.csv")
        rows = [("W1-S1", "1 channel", ("ssh", "ssh3", "mosh")), ("W1-S2", "2 channels", ("ssh", "ssh3")),
                ("W1-S4", "4 channels", ("ssh", "ssh3"))]
        what, name, sym = "Command", "eval_w1_command_tail_paths", r"L_{\mathrm{cmd}}"
    else:
        f = load("w3", "keystrokes.csv")
        rows = [("W3-I1", "1 editor", ("ssh", "ssh3", "mosh")), ("W3-I2", "2 editors", ("ssh", "ssh3")),
                ("W3-I4", "4 editors", ("ssh", "ssh3"))]
        what, name, sym = "Keystroke", "eval_w3_keystroke_tail_paths", r"L_{\mathrm{key}}"
    H = HEIGHT["tail3"]
    nr = len(rows)
    fig, axes = grid(nr, H, top=1 - 0.539 / H, bottom=0.355 / H)
    out = []
    for r, (sc, rlab, protos) in enumerate(rows):
        for c, (tb, cond) in enumerate(COLS):
            ax = axes[r, c]
            ax.axvline(200, color=MUTED, lw=0.6, ls=(0, (2, 2)), zorder=1)
            for p in protos:
                g = f[(f.testbed == tb) & (f.condition == cond) & (f.protocol == p) & (f.scenario == sc)]
                if g.empty:
                    continue
                n = len(g)
                v = np.sort(pd.to_numeric(g[g.status != "timeout"].latency_ms, errors="coerce").dropna().to_numpy(float))
                y = np.maximum(100.0 * (n - np.arange(1, len(v) + 1)) / n, 100.0 / n / 2)
                ax.step(v, y, where="post", color=P[p]["line"], lw=1.25, ls=P[p]["ls"] if p != "ssh3" else "-",
                        zorder=3 if p != "mosh" else 2)
                row = dict(path=PATHNAME[tb], condition=cond, protocol=p, scenario=sc, n=n, mean_ms=v.mean(),
                           median_ms=np.median(v), p99_ms=np.percentile(v, 99))
                for x in (100, 150, 200, 250, 350, 400):
                    row[f"slower_than_{x}ms_pct"] = 100.0 * (n - np.searchsorted(v, x, side="right")) / n
                out.append(row)
            ax.set_yscale("log")
            ax.set_ylim(0.08, 100)
            ax.set_yticks([0.1, 1, 10, 100], ["0.1", "1", "10", "100"])
            ax.yaxis.set_minor_formatter(mticker.NullFormatter())
            ax.set_xscale("log")
            ax.set_xlim(15, 1000)
            ax.set_xticks([20, 100, 500], ["20", "100", "500"])
            ax.xaxis.set_minor_formatter(mticker.NullFormatter())
            ax.grid(True, axis="both", color=GRID, lw=0.5)
            ax.tick_params(labelleft=(c == 0), labelbottom=(r == nr - 1), pad=1.5)
        rowlabel(axes[r, 6], rlab)
    headers(fig, axes)
    fig.text(0.012, (axes[0, 0].get_position().y1 + axes[nr - 1, 0].get_position().y0) / 2, rf"CCDF, $P[{sym} > x]$ (%)",
             rotation=90, ha="left", va="center", fontsize=7.5, color=INK)
    fig.text((axes[nr - 1, 0].get_position().x0 + axes[nr - 1, 6].get_position().x1) / 2, 0.012, rf"{what} latency $x$ (ms)",
             ha="center", va="bottom", fontsize=7.5, color=INK)
    hs = [Line2D([0], [0], color=P[p]["line"], lw=1.4, ls=P[p]["ls"] if p != "ssh3" else "-", label=P[p]["label"])
          for p in ("ssh", "ssh3", "mosh")] + \
         [Line2D([0], [0], color=MUTED, lw=0.6, ls=(0, (2, 2)), label="200 ms")]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=len(hs), handlelength=2.6,
               columnspacing=1.6, borderaxespad=0.1)
    save(fig, name, pd.DataFrame(out))


# ------------------------------------------------------------------ W4: phân bố độ trễ phím
def fig_w4():
    k = load("w4", "keystrokes.csv")
    scen = [("W4-CMD", "W4-CMD"), ("W4-OUTPUT", "W4-OUTPUT"), ("W4-MIX", "W4-Multi-\nWorkload")]
    H = HEIGHT["w4"]
    fig, axes = grid(3, H, top=1 - 0.551 / H, bottom=0.362 / H, hspace=0.22, right=0.955)
    out = []
    for r, (sc, sname) in enumerate(scen):
        for c, (tb, cond) in enumerate(COLS):
            ax = axes[r, c]
            for p in ("ssh", "ssh3"):
                z = k[(k.testbed == tb) & (k.condition == cond) & (k.scenario == sc) & (k.protocol == p)]
                n = len(z)
                v = np.sort(pd.to_numeric(z[z.status != "timeout"].latency_ms, errors="coerce").dropna().to_numpy(float))
                y = 100.0 * np.arange(1, len(v) + 1) / n
                ax.step(np.r_[v, 2000], np.r_[y, y[-1]], where="post", color=P[p]["line"], lw=1.25,
                        ls=P[p]["ls"] if p == "ssh" else "-", zorder=3)
                if y[-1] < 99.0:
                    ax.scatter([2000], [y[-1]], s=11, marker=P[p]["marker"], facecolor="white",
                               edgecolor=P[p]["line"], lw=0.9, zorder=5, clip_on=False)
                out.append(dict(path=PATHNAME[tb], condition=cond, scenario=sc, protocol=p, keystrokes=n,
                                mean_shown_ms=v.mean(), median_shown_ms=np.median(v),
                                shown_within_200ms_pct=100.0 * np.searchsorted(v, 200, side="right") / n,
                                shown_within_1000ms_pct=100.0 * np.searchsorted(v, 1000, side="right") / n,
                                stall_pct=100.0 * (z.status == "stall").mean(),
                                timeout_pct=100.0 * (z.status == "timeout").mean()))
            ax.set_xscale("log")
            ax.set_xlim(15, 2000)
            ax.set_xticks([20, 200, 2000], ["20", "200", "2000"])
            ax.xaxis.set_minor_formatter(mticker.NullFormatter())
            ax.get_xticklabels()[-1].set_ha("right")
            ax.set_ylim(0, 103)
            ax.set_yticks([0, 50, 100])
            ax.grid(True, axis="both", color=GRID, lw=0.5)
            ax.tick_params(labelleft=(c == 0), labelbottom=(r == 2), pad=1.5)
        rowlabel(axes[r, 6], sname)
    headers(fig, axes)
    fig.text(0.012, (axes[0, 0].get_position().y1 + axes[2, 0].get_position().y0) / 2, "Keystrokes shown (%)",
             rotation=90, ha="left", va="center", fontsize=7.5, color=INK)
    fig.text((axes[2, 0].get_position().x0 + axes[2, 6].get_position().x1) / 2, 0.010,
             "Time after the keystroke (ms)", ha="center", va="bottom", fontsize=7.5, color=INK)
    hs = [Line2D([0], [0], color=P["ssh"]["line"], lw=1.4, ls=P["ssh"]["ls"], label="SSH"),
          Line2D([0], [0], color=P["ssh3"]["line"], lw=1.4, label="SSH3"),
          Line2D([0], [0], marker="s", ls="", mfc="white", mec=P["ssh"]["line"], ms=3.6,
                 label="SSH share shown within 2 s (rest timed out)")]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=len(hs), handlelength=2.4,
               columnspacing=1.5, borderaxespad=0.1)
    save(fig, "eval_w4_keystroke_cdf_paths", pd.DataFrame(out))


# ------------------------------------------------------------------ W2: byte đầu + phần còn lại, byte trên dây
def fig_w2():
    KEY = ["testbed", "condition", "protocol", "scenario"]
    t = load("w2", "transfers.csv")
    t = t[t.content_complete == 1]
    ph = t.groupby(KEY).agg(first_byte_ms=("first_byte_latency_ms", "mean"),
                            output_latency_ms=("completion_latency_ms", "mean"), n=("status", "size")).reset_index()
    ph["after_first_byte_ms"] = ph.output_latency_ms - ph.first_byte_ms
    net = load("w2", "network_summary.csv")
    wire = net.groupby(KEY).wire_bytes_per_payload_byte.agg(["sum", "size"]).reset_index()
    assert (wire["size"] == 2).all()
    ph = ph.merge(wire.rename(columns={"sum": "wire_bytes_per_payload_byte"}).drop(columns="size"), on=KEY)
    scen = ["W2-S1", "W2-S2", "W2-S4"]
    H = HEIGHT["w2"]
    fig = plt.figure(figsize=(TWO, H))
    gs = fig.add_gridspec(2, 9, width_ratios=[1, 1, 1, 0.02, 1, 1, 1, 0.02, 1], height_ratios=[1.7, 1], wspace=0.52,
                          hspace=0.14, left=0.078, right=0.978, top=1 - 0.53 / H, bottom=0.358 / H)
    idx = [0, 1, 2, 4, 5, 6, 8]
    axes = np.empty((2, 7), dtype=object)
    for r in range(2):
        for c, k in enumerate(idx):
            axes[r, c] = fig.add_subplot(gs[r, k])
    for c, (tb, cond) in enumerate(COLS):
        for i, sc in enumerate(scen):
            protos = ("ssh", "ssh3", "mosh") if sc == "W2-S1" else ("ssh", "ssh3")
            for j, p in enumerate(protos):
                r = ph[(ph.testbed == tb) & (ph.condition == cond) & (ph.protocol == p) & (ph.scenario == sc)].iloc[0]
                x, s = i + (j - (len(protos) - 1) / 2) * 0.30, P[p]
                axes[0, c].bar(x, r.first_byte_ms, 0.27, color=s["line"], edgecolor=s["line"], lw=0.5, zorder=3)
                axes[0, c].bar(x, r.after_first_byte_ms, 0.27, bottom=r.first_byte_ms, color=s["fill"],
                               edgecolor=s["line"], lw=0.5, zorder=3)
                if p == "mosh":
                    # Mosh sends screen differences, far below 1 wire byte per payload byte: print the value
                    axes[1, c].scatter([x], [1.0], marker="v", s=9, color=s["line"], zorder=5, clip_on=False)
                    axes[1, c].annotate(f"{r.wire_bytes_per_payload_byte:.2f}", xy=(x, 1.0), xytext=(0, 3.5),
                                        textcoords="offset points", ha="center", va="bottom", fontsize=5.0,
                                        color=s["line"], rotation=90)
                else:
                    axes[1, c].bar(x, r.wire_bytes_per_payload_byte - 1.0, 0.27, bottom=1.0, color=s["fill"],
                                   edgecolor=s["line"], lw=0.5, hatch=s["hatch"], zorder=3)
        axes[0, c].set_ylim(0, None)
        axes[0, c].yaxis.set_major_locator(mticker.MaxNLocator(4, integer=True))
        axes[0, c].tick_params(labelbottom=False, pad=1.2, labelsize=6.3)
        axes[1, c].set_ylim(1.0, 1.3)
        axes[1, c].set_yticks([1.0, 1.1, 1.2, 1.3])
        axes[1, c].tick_params(labelleft=(c == 0), pad=1.2, labelsize=6.3)
        for r in range(2):
            axes[r, c].set_xticks(range(3), ["1", "2", "4"])
            axes[r, c].set_xlim(-0.6, 2.6)
    headers(fig, axes)
    fig.text(0.004, axes[0, 0].get_position().y0 + axes[0, 0].get_position().height / 2, "Output\nlatency (ms)",
             rotation=90, ha="left", va="center", fontsize=7.2, color=INK, multialignment="center")
    fig.text(0.004, axes[1, 0].get_position().y0 + axes[1, 0].get_position().height / 2, "Wire bytes per\npayload byte",
             rotation=90, ha="left", va="center", fontsize=7.2, color=INK, multialignment="center")
    fig.text((axes[1, 0].get_position().x0 + axes[1, 6].get_position().x1) / 2, 0.012, "Channels", ha="center",
             va="bottom", fontsize=7.5, color=INK)
    hs = [Patch(fc=P[p]["line"], ec=P[p]["line"], label=P[p]["label"]) for p in ("ssh", "ssh3", "mosh")] + \
         [Patch(fc="#6B7480", ec="#6B7480", label="Until first byte (dark)"),
          Patch(fc="#D9DDE3", ec="#6B7480", label="After first byte (light)")]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=5, handlelength=1.6, columnspacing=1.5,
               borderaxespad=0.1)
    ph["path"] = ph.testbed.map(PATHNAME)
    save(fig, "eval_w2_first_byte_paths", ph.sort_values(KEY))


# ------------------------------------------------------------------ Remote AI Agent: tool-call time theo workload
def fig_agent(one_column=False):
    t = pd.read_csv(REPO / "AI_Agent_terminal" / "results-new-pc" / "analysis" / "tables" / "tool_calls.csv")
    t["scenario"] = t["cell"].str.split("/").str[0]
    t["sum"] = t.t_tool_mean * t.t_tool_n
    g = t.groupby(["wl", "scenario", "profile", "protocol"])[["sum", "t_tool_n", "failed"]].sum().reset_index()
    g["mean_s"] = g["sum"] / g.t_tool_n / 1000.0
    panels = [("w1", "(a) W1: commands", ["W1-S1", "W1-S2", "W1-S4"], ["1 ch.", "2 ch.", "4 ch."]),
              ("w2", "(b) W2: 100 KB transfers", ["W2-S1", "W2-S2", "W2-S4"], ["1 ch.", "2 ch.", "4 ch."]),
              ("w3", "(c) W3: editing", ["W3-I1", "W3-I2", "W3-I4"], ["1 editor", "2 editors", "4 editors"]),
              ("w4", "(d) W4: editing with load", ["W4-CMD", "W4-OUTPUT", "W4-MIX"], ["CMD", "OUTPUT", "Multi-\nWorkload"])]
    if one_column:
        H = HEIGHT["agent"]
        fig, grid_axes = plt.subplots(2, 2, figsize=(ONE, H))
        axes = grid_axes.flat
    else:
        fig, grid_axes = plt.subplots(1, 4, figsize=(TWO, 2.2))
        axes = grid_axes
    axes = list(axes)
    out = []
    off = {"low": -0.27, "medium": 0.0, "high": 0.27}
    for ax, (wl, title, scen, labels) in zip(axes, panels):
        for i, sc in enumerate(scen):
            for p in ("ssh", "ssh3", "mosh"):
                z = g[(g.wl == wl) & (g.scenario == sc) & (g.protocol == p)].set_index("profile").reindex(["low", "medium", "high"])
                if z.mean_s.isna().all():
                    continue
                xs = [i + off[c] for c in ("low", "medium", "high")]
                s = P[p]
                ax.plot(xs, z.mean_s.values, color=s["line"], ls=s["ls"] if p != "ssh3" else "-", lw=1.1, zorder=3)
                ax.scatter(xs, z.mean_s.values, s=11, marker=s["marker"], facecolor=s["line"], edgecolor="white",
                           linewidth=0.5, zorder=4)
                for c in ("low", "medium", "high"):
                    out.append(dict(workload=wl, scenario=sc, loss_pct=LOSS[c], protocol=p, tool_calls=int(z.t_tool_n[c]),
                                    failed=int(z.failed[c]), mean_tool_call_s=z.mean_s[c]))
        ax.set_xlim(-0.5, 2.5)
        ax.set_ylim(0, None)
        ax.yaxis.set_major_locator(mticker.MaxNLocator(nbins=3, integer=True))
        ax.set_xticks([i + o for i in range(3) for o in off.values()], ["0", "1.5", "3"] * 3, fontsize=5.6)
        ax.tick_params(axis="x", pad=1.0, length=2)
        for i, lab in enumerate(labels):
            ax.annotate(lab, xy=(i, 0), xycoords=ax.get_xaxis_transform(), xytext=(0, -10.5), textcoords="offset points",
                        ha="center", va="top", fontsize=6.6, color=INK, linespacing=0.95)
        for xline in (0.5, 1.5):
            ax.axvline(xline, color=GRID, lw=0.6, zorder=1)
        ax.set_title(title, loc="left", fontsize=7.0, fontweight="bold", pad=3)
    hs = [E.proto_line(p) for p in ("ssh", "ssh3", "mosh")]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=3, handlelength=2.6, columnspacing=1.6,
               borderaxespad=0.1)
    if one_column:
        fig.text(0.012, 0.52, "Tool-call time (s)", rotation=90, ha="left", va="center", fontsize=7.5, color=INK)
        fig.text(0.54, 0.006, "Loss per direction (%) within each scenario", ha="center", va="bottom", fontsize=7.2,
                 color=INK)
        fig.tight_layout(rect=(0.035, 0.10 / H, 1, 1 - 0.16 / H), w_pad=0.7, h_pad=2.3)
        save(fig, "eval_agent_tool_call", pd.DataFrame(out))
    else:
        axes[0].set_ylabel("Tool-call time (s)")
        fig.text(0.5, 0.008, "Loss per direction (%) within each scenario", ha="center", va="bottom", fontsize=7.2,
                 color=INK)
        fig.tight_layout(rect=(0, 0.075, 1, 0.93), w_pad=0.9)
        save(fig, "eval_agent_tool_call_wide", pd.DataFrame(out))


FIGS = {"w1": lambda: fig_tail("w1"), "w2": fig_w2, "w3": lambda: fig_tail("w3"), "w4": fig_w4,
        "agent": lambda: fig_agent(one_column=True)}

if __name__ == "__main__":
    for key in (sys.argv[1:] or list(FIGS)):
        FIGS[key]()
