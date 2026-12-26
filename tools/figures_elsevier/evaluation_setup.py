#!/usr/bin/env python3
# Hình session setup time T_setup (2026-11-20, bản nháp chờ duyệt).
#
#   python3 tools/figures/evaluation_setup.py            # vẽ cả hai hình
#   python3 tools/figures/evaluation_setup.py paths      # chỉ hình script-driven
#   python3 tools/figures/evaluation_setup.py agent      # chỉ hình Remote AI Agent
#
# Kết quả nằm ở figures/evaluation/ (.pdf, .png, .csv):
#   eval_setup_paths   W1, W2 script-driven: T_setup theo số channel trên ba đường (khóa paths)
#   eval_setup_paths_w1_w4   như trên, thêm W3 và W4 (khóa paths4); T_setup của W3, W4 gồm cả khoảng chờ cố định
#                      (nguồn: w*-mux-tt/<testbed>/<profile>/results/trials.csv, cột setup_ms)
#   eval_setup_agent   Remote AI Agent: thời gian mở kết nối của mỗi tool call trên PC 2 và PC 1
#                      (nguồn: AI_Agent_terminal/results-{new,old}-pc/<profile>/w*/connections.csv,
#                       W1 dùng open_ms, W2–W4 dùng setup_ms; cả hai đo đúng lời gọi connection.open)
# Thanh sai số: khoảng tin cậy 95% bootstrap của mean, lấy mẫu lại theo trial (script) hoặc session (agent).
from __future__ import annotations
import sys
from pathlib import Path
import numpy as np, pandas as pd
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.lines import Line2D

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
import evaluation as E
import evaluation_paths as AP
import testbeds

P, INK, MUTED, GRID, TWO, LOSS = E.P, E.INK, E.MUTED, E.GRID, E.TWO, E.LOSS
OUT = REPO / "figures" / "evaluation"
ROUNDS, SEED = 2000, 20261120
HOSTS = {"Main path": "Pi 1 → Pi server", "Second emulated path": "Pi 2 → PC 1",
         "Real network path": "Pi 2 → cloud server"}


def boot(values, clusters):
    """mean và CI 95% bootstrap theo cụm (trial hoặc session)."""
    values = np.asarray(values, float)
    groups = [values[clusters == c] for c in pd.unique(clusters)]
    rng = np.random.default_rng(SEED)
    draws = np.empty(ROUNDS)
    for i in range(ROUNDS):
        pick = rng.integers(0, len(groups), len(groups))
        draws[i] = np.concatenate([groups[j] for j in pick]).mean()
    lo, hi = np.percentile(draws, [2.5, 97.5])
    return float(values.mean()), float(lo), float(hi)


def point(ax, x, m, lo, hi, p):
    s = P[p]
    ax.errorbar([x], [m], yerr=[[m - lo], [hi - m]], fmt="none", ecolor=s["line"], elinewidth=0.8, capsize=1.6,
                capthick=0.8, zorder=3)
    ax.scatter([x], [m], s=15, marker=s["marker"], facecolor=s["line"], edgecolor="white", linewidth=0.5, zorder=4)


# ------------------------------------------------------------------ W1–W4 script-driven, ba đường
ROWS = [("w1", "W1", ["W1-S1", "W1-S2", "W1-S4"]), ("w2", "W2", ["W2-S1", "W2-S2", "W2-S4"]),
        ("w3", "W3", ["W3-I1", "W3-I2", "W3-I4"]), ("w4", "W4", ["W4-CMD", "W4-OUTPUT", "W4-MIX"])]


def fig_paths(all_rows=False):
    """all_rows=False: chỉ W1 và W2 (T_setup không chứa khoảng chờ cố định của script).
    all_rows=True: thêm W3 và W4, hai hàng này gồm cả khoảng chờ cố định sau khi editor khởi động."""
    rows = ROWS if all_rows else ROWS[:2]
    n = len(rows)
    head, foot, gap, lab = 0.68, 0.36, 0.085, 0.33      # inch
    if all_rows:
        H = 4.42
        ph = (H - head - foot - 2 * gap - lab) / 4.0    # chiều cao một ô
    else:
        ph = 0.80
        H = head + foot + gap + 2 * ph
    ymax, yticks = (3600, [0, 1000, 2000, 3000]) if all_rows else (2500, [0, 1000, 2000])
    fig = plt.figure(figsize=(TWO, H))
    left, right = 0.072, 0.975
    wr = [1, 1, 1, 0.16, 1, 1, 1, 0.16, 1]
    unit = (right - left) / (sum(wr) + 0.10 * 8 * np.mean(wr))
    idx = [0, 1, 2, 4, 5, 6, 8]
    axes = np.empty((n, 7), dtype=object)
    y1 = 1 - head / H
    for r in range(n):
        y0 = y1 - ph / H
        gs = fig.add_gridspec(1, 9, width_ratios=wr, wspace=0.10, left=left, right=right, top=y1, bottom=y0)
        for c, k in enumerate(idx):
            axes[r, c] = fig.add_subplot(gs[0, k], sharey=axes[0, 0] if (r or c) else None)
        y1 = y0 - (gap if r < 2 else lab) / H
    out = []
    for r, (wl, rlab, scen) in enumerate(rows):
        f = testbeds.read(wl, "trials.csv")
        f["v"] = pd.to_numeric(f.setup_ms, errors="coerce")
        for c, (tb, cond) in enumerate(AP.COLS):
            ax = axes[r, c]
            for p in ("mosh", "ssh", "ssh3"):
                xs, ms = [], []
                for i, sc in enumerate(scen):
                    g = f[(f.testbed == tb) & (f.condition == cond) & (f.protocol == p) & (f.scenario == sc)].dropna(subset=["v"])
                    if g.empty:
                        continue
                    m, lo, hi = boot(g.v.to_numpy(), g.trial_id.to_numpy())
                    point(ax, i, m, lo, hi, p)
                    xs.append(i); ms.append(m)
                    out.append(dict(workload=rlab, scenario=sc, path=AP.PATHNAME[tb],
                                    loss_pct=LOSS.get(cond, "real"), protocol=p, trials=len(g),
                                    mean_ms=m, ci_low_ms=lo, ci_high_ms=hi, min_ms=g.v.min(), max_ms=g.v.max()))
                if wl != "w4" and len(xs) > 1:
                    s = P[p]
                    ax.plot(xs, ms, color=s["line"], ls=s["ls"] if p != "ssh3" else "-", lw=1.0, zorder=2)
            ax.set_xlim(-0.5, 2.5)
            ax.set_ylim(0, ymax)
            ax.set_yticks(yticks)
            ax.tick_params(axis="x", length=2, pad=1.5)
            if r < (2 if all_rows else 1):
                ax.set_xticks([0, 1, 2], [])
            elif r == (2 if all_rows else 1):
                ax.set_xticks([0, 1, 2], ["1", "2", "4"])
            else:
                ax.set_xticks([0, 1, 2], ["CMD", "OUT", "Multi"], fontsize=5.6)
            if c:
                plt.setp(ax.get_yticklabels(), visible=False)
        AP.rowlabel(axes[r, 6], rlab)
    # tiêu đề cột và tên đường + cặp host
    for c in range(7):
        axes[0, c].set_title(AP.COLTITLE[c], fontsize=6.8, pad=2.5, color=INK)
    top = axes[0, 0].get_position().y1
    for name, a, b in AP.GROUPS:
        x0, x1 = axes[0, a].get_position().x0, axes[0, b].get_position().x1
        y = top + 0.19 / H
        fig.add_artist(Line2D([x0, x1], [y, y], color=INK, lw=0.6, transform=fig.transFigure))
        fig.text((x0 + x1) / 2, y + 0.03 / H, HOSTS[name], ha="center", va="bottom", fontsize=6.8, color=INK)
        fig.text((x0 + x1) / 2, y + 0.14 / H, name, ha="center", va="bottom", fontsize=7.4, fontweight="bold", color=INK)
    xm = (axes[0, 0].get_position().x0 + axes[0, 6].get_position().x1) / 2
    if all_rows:
        fig.text(xm, axes[2, 0].get_position().y0 - 0.20 / H, "Channels (W1, W2) or editors (W3) per connection",
                 ha="center", va="top", fontsize=7.2, color=INK)
        fig.text(xm, 0.012, "W4 scenario", ha="center", va="bottom", fontsize=7.2, color=INK)
    else:
        fig.text(xm, 0.012, "Channels per connection", ha="center", va="bottom", fontsize=7.5, color=INK)
    ym = (axes[0, 0].get_position().y1 + axes[n - 1, 0].get_position().y0) / 2
    fig.text(0.006, ym, "Session setup time (ms)", rotation=90, ha="left", va="center", fontsize=7.5, color=INK)
    hs = [E.proto_line(p) for p in ("ssh", "ssh3", "mosh")]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=3, handlelength=2.6, columnspacing=1.6,
               borderaxespad=0.1)
    AP.save(fig, "eval_setup_paths_w1_w4" if all_rows else "eval_setup_paths", pd.DataFrame(out))


# ------------------------------------------------------------------ Remote AI Agent, PC 2 và PC 1
PANELS = [("w1", "W1", ["W1-S1", "W1-S2", "W1-S4"], ["1 ch.", "2 ch.", "4 ch."]),
          ("w2", "W2", ["W2-S1", "W2-S2", "W2-S4"], ["1 ch.", "2 ch.", "4 ch."]),
          ("w3", "W3", ["W3-I1", "W3-I2", "W3-I4"], ["1 editor", "2 editors", "4 editors"]),
          ("w4", "W4", ["W4-CMD", "W4-OUTPUT", "W4-MIX"], ["CMD", "OUTPUT", "Multi-\nWorkload"])]
CLIENTS = [("PC 2", "results-new-pc"), ("PC 1", "results-old-pc")]


def agent_rows():
    frames = []
    for pc, root in CLIENTS:
        for prof in ("low", "medium", "high"):
            for wl in ("w1", "w2", "w3", "w4"):
                f = pd.read_csv(REPO / "AI_Agent_terminal" / root / prof / wl / "connections.csv", low_memory=False)
                col = "open_ms" if wl == "w1" else "setup_ms"
                f["v"] = pd.to_numeric(f[col], errors="coerce")
                f["pc"], f["profile"], f["wl"] = pc, prof, wl
                frames.append(f[["pc", "profile", "wl", "scenario", "protocol", "session_tag", "rc", "connection_valid", "v"]])
    return pd.concat(frames, ignore_index=True)


def fig_agent():
    d = agent_rows()
    total = d.groupby(["pc", "profile", "wl", "scenario", "protocol"]).size()
    d = d[(d.rc == 0) & (d.connection_valid == 1)].dropna(subset=["v"])
    H = 2.70
    fig, axes = plt.subplots(2, 4, figsize=(TWO, H), sharey=True, sharex=True)
    off = {"low": -0.27, "medium": 0.0, "high": 0.27}
    out = []
    for r, (pc, _) in enumerate(CLIENTS):
        for ax, (wl, title, scen, labels) in zip(axes[r], PANELS):
            for i, sc in enumerate(scen):
                for p in ("mosh", "ssh", "ssh3"):
                    xs, ms = [], []
                    for c in ("low", "medium", "high"):
                        g = d[(d.pc == pc) & (d.wl == wl) & (d.scenario == sc) & (d.protocol == p) & (d.profile == c)]
                        if g.empty:
                            continue
                        m, lo, hi = boot(g.v.to_numpy(), g.session_tag.to_numpy())
                        point(ax, i + off[c], m, lo, hi, p)
                        xs.append(i + off[c]); ms.append(m)
                        out.append(dict(client=pc, workload=title, scenario=sc, loss_pct=LOSS[c], protocol=p,
                                        connections=int(total[(pc, c, wl, sc, p)]), valid_connections=len(g),
                                        sessions=g.session_tag.nunique(), mean_ms=m, ci_low_ms=lo, ci_high_ms=hi,
                                        median_ms=g.v.median()))
                    if len(xs) > 1:
                        s = P[p]
                        ax.plot(xs, ms, color=s["line"], ls=s["ls"] if p != "ssh3" else "-", lw=1.0, zorder=2)
            ax.set_xlim(-0.5, 2.5)
            ax.set_ylim(0, 3000)
            ax.set_yticks([0, 1000, 2000, 3000])
            if wl == "w1":
                ax.text(0, 0.5, "not run", transform=ax.get_xaxis_transform(), ha="center", va="center", fontsize=6.2,
                        color=MUTED, rotation=90)
            ax.set_xticks([i + o for i in range(3) for o in off.values()], ["0", "1.5", "3"] * 3, fontsize=5.6)
            ax.tick_params(axis="x", pad=1.0, length=2)
            for xline in (0.5, 1.5):
                ax.axvline(xline, color=GRID, lw=0.6, zorder=1)
            if r == 0:
                ax.set_title(title, fontsize=7.4, fontweight="bold", pad=3)
            else:
                for i, lab in enumerate(labels):
                    ax.annotate(lab, xy=(i, 0), xycoords=ax.get_xaxis_transform(), xytext=(0, -10.5),
                                textcoords="offset points", ha="center", va="top", fontsize=6.6, color=INK, linespacing=0.95)
        AP.rowlabel(axes[r, 3], f"Client {pc}")
    hs = [E.proto_line(p) for p in ("ssh", "ssh3", "mosh")]
    fig.legend(handles=hs, loc="upper center", bbox_to_anchor=(0.5, 1.0), ncol=3, handlelength=2.6, columnspacing=1.6,
               borderaxespad=0.1)
    fig.text(0.008, 0.52, "Session setup time (ms)", rotation=90, ha="left", va="center", fontsize=7.5, color=INK)
    fig.text(0.52, 0.008, "Loss per direction (%) within each scenario", ha="center", va="bottom", fontsize=7.2, color=INK)
    fig.tight_layout(rect=(0.022, 0.0, 0.985, 1 - 0.17 / H), w_pad=0.7, h_pad=0.9)
    fig.subplots_adjust(bottom=0.60 / H)
    AP.save(fig, "eval_setup_agent", pd.DataFrame(out))


FIGS = {"paths": fig_paths, "paths4": lambda: fig_paths(all_rows=True), "agent": fig_agent}
if __name__ == "__main__":
    for key in (sys.argv[1:] or list(FIGS)):
        FIGS[key]()
