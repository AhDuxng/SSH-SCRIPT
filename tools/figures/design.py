#!/usr/bin/env python3
"""Thiết kế hình mới, gom Low / Medium / High vào CHUNG một panel.

    python3 tools/figures/design.py

Tham khảo cách trình bày nhiều nền tảng của Wang et al., IMC'24: các khối (a)–(d)
dùng chung một chú giải (Fig. 8), một panel gánh hai chiều thông tin bằng hai kênh
mã hoá khác nhau (Fig. 14: màu + gạch), và dải giá trị theo nhóm (Fig. 9–10).

Ở đây: MÀU = giao thức (SSH3 vàng, SSH xanh dương, Mosh xanh lá, như mọi hình
khác); HÌNH DẠNG hoặc ĐỘ ĐẬM = điều kiện mạng. Ba kiểu:

  A  wN_range       mỗi giao thức một đoạn thẳng nối Low ○ → Medium □ → High △
                    (cloud server: ◇ không giả lập); trục y log. Đọc được cả mức và độ dốc
                    theo suy hao trong một cái nhìn.
  B  wN_shaded      cột nhóm; cùng màu giao thức, nhạt → đậm = Low → High.
  C  overview_range tổng quan mọi workload: hàng = workload · kịch bản (mean gộp
                    mọi stream), cột = cặp thiết bị, cùng mã hoá như A.

Mean lấy từ chính các hàm của `workloads.py` (đã kiểm với dữ liệu thô bởi
`verify_workloads.py`). Ghi `figures/design/`, kèm CSV các số đã vẽ.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
from matplotlib.ticker import FixedLocator, NullLocator

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import data  # noqa: E402
import style  # noqa: E402
import workloads  # noqa: E402
from style import INK, PROTOCOL_STYLE  # noqa: E402

OUT = data.REPO / "figures" / "design"
TEXT = 11.0                 # chữ in ra (hình rộng đúng \textwidth, không bị co)
NUMBER = 10.0                # số trên trục
LEGEND = 11.5
CONDITIONS = ("low", "medium", "high", "real")
COND_LABEL = {"low": "Low", "medium": "Medium",
              "high": "High", "real": "No emulation (cloud server)"}
COND_MARKER = {"low": "o", "medium": "s", "high": "^", "real": "D"}
COND_FILL = {"low": "white", "medium": "half", "high": "full", "real": "white"}
COND_TINT = {"low": 0.78, "medium": 0.45, "high": 0.0, "real": 0.45}
PANELS = (("pi-pi", "(a) Pi → Pi\nEmulated path"),
          ("pi-pc-lan", "(b) Pi → PC\nEmulated path"),
          ("pi-aws", "(c) Pi → cloud server\nReal-world Internet · no emulation"),
          ("agent", "(d) AI agent, PC → Pi\nEmulated path"))
YLABEL = {"w1": "Command latency (ms)", "w2": "Output latency (ms)",
          "w3": "Keystroke latency (ms)", "w4": "Latency (ms)"}
WRITTEN: list[str] = []


# --------------------------------------------------------------------------- số liệu
def stream_table(workload: str) -> tuple[pd.DataFrame, workloads.Axis]:
    """Mean theo từng stream; W1/W2 của agent dùng thời gian tool call."""
    if workload == "w4":
        return workloads.mean_table(workloads.w4_frames()), workloads.W4_STREAMS
    units = workloads.plot_frames(workload)
    table = workloads.mean_table(units)
    if workload in ("w1", "w2"):
        table["metric"] = np.where(table["testbed"] == "agent",
                                   "tool_call_per_stream_ms", "native_latency_ms")
    return table, workloads.multi_stream_axis(workload)


def scenario_table() -> pd.DataFrame:
    """Mean gộp mọi stream của từng kịch bản (như harness), cho hình tổng quan."""
    parts = []
    for workload in ("w1", "w2", "w3", "w4"):
        units = workloads.plot_frames(workload)
        units = units.assign(category=units["category"].str.split("#").str[0])
        parts.append(workloads.mean_table(units).assign(workload=workload.upper()))
    return pd.concat(parts, ignore_index=True)


# --------------------------------------------------------------------------- mã hoá
def marker_kwargs(protocol: str, condition: str, size=6.0) -> dict:
    s = PROTOCOL_STYLE[protocol]
    face = {"white": "white", "half": style.tint(s["color"], 0.35),
            "full": s["color"]}[COND_FILL[condition]]
    return dict(marker=COND_MARKER[condition], markersize=size, markerfacecolor=face,
                markeredgecolor=s["edge"], markeredgewidth=1.0, linestyle="none")


def legend_handles(protocols, conditions, kind="range"):
    proto = []
    for p in protocols:
        s = PROTOCOL_STYLE[p]
        if kind == "range":
            proto.append(Line2D([0], [0], color=s["color"], linewidth=2.2, label=s["label"]))
        else:
            proto.append(Patch(facecolor=s["color"], edgecolor=s["edge"], hatch=s["hatch"],
                               label=s["label"]))
    cond = []
    for c in conditions:
        if kind == "range":
            cond.append(Line2D([0], [0], color=INK, label=COND_LABEL[c],
                               **{**marker_kwargs("ssh", c, 7), "markeredgecolor": INK,
                                  "markerfacecolor": {"white": "white", "half": "#9a9a9a",
                                                      "full": INK}[COND_FILL[c]]}))
        else:
            cond.append(Patch(facecolor=style.tint("#4d4d4d", COND_TINT[c]), edgecolor=INK,
                              label=COND_LABEL[c]))
    return proto, cond


def two_row_legend(fig, protocols, conditions, kind="range"):
    """Một hộp chú giải: hàng trên là giao thức (màu), hàng dưới là điều kiện mạng."""
    proto, cond = legend_handles(protocols, conditions, kind)
    blank = Line2D([], [], linestyle="none", label=" ")
    n = max(len(proto), len(cond))
    proto += [blank] * (n - len(proto))
    cond += [blank] * (n - len(cond))
    handles = [h for pair in zip(proto, cond) for h in pair]   # cột-trước: trên/dưới
    fig.legend(handles=handles, labels=[h.get_label() for h in handles],
               loc="outside upper center", ncol=n, frameon=False, fancybox=False,
               edgecolor="#9a9a9a", fontsize=LEGEND, handlelength=2.2, columnspacing=1.4,
               borderpad=0.45, labelspacing=0.45)


def log_axis(ax, values):
    finite = [v for v in values if np.isfinite(v) and v > 0]
    low, high = min(finite), max(finite)
    ax.set_yscale("log")
    ax.set_ylim(low / 1.5, high * 1.6)
    steps = (1, 2, 5) if high / low > 8 else (1, 1.5, 2, 3, 5, 7)
    ticks = [round(t, 6) for base in (1, 10, 100, 1000, 10000) for t in
             (base * k for k in steps) if low / 1.5 <= t <= high * 1.6]
    ax.yaxis.set_major_locator(FixedLocator(ticks))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.set_yticklabels([f"{t:g}" for t in ticks])
    ax.grid(True, axis="y", which="major")


def group_axis(ax, axis: workloads.Axis, labels):
    """Tên nhóm (kịch bản) dưới trục, vạch xám giữa nhóm."""
    for _, first, _ in axis.groups[1:]:
        ax.axvline(first - 0.5, color="#b0b0b0", linewidth=0.6, zorder=0)
    ax.set_xlim(-0.5, len(axis.spec.categories) - 0.5)
    if axis.show_ticks:
        ax.set_xticks(range(len(axis.spec.categories)))
        ax.set_xticklabels(labels, fontsize=NUMBER)
        offset = -16
    else:
        # Trong nhóm, cột xếp theo thứ tự stream từ trái sang phải.
        ax.set_xticks([])
        offset = -3
    for name, first, last in axis.groups:
        ax.annotate(name.replace(" ", "\n", 1) if not axis.show_ticks else name,
                    xy=((first + last) / 2, 0), xycoords=("data", "axes fraction"),
                    xytext=(0, offset), textcoords="offset points", ha="center", va="top",
                    fontsize=TEXT, linespacing=1.1)


SHORT = {"Keystroke": "Key", "Command": "Cmd", "Output": "Out"}


def tick_labels(axis: workloads.Axis):
    return [SHORT.get(t, t) for t in axis.spec.category_labels]


# --------------------------------------------------------------------------- kiểu A
def draw_range(ax, table, axis, testbed):
    part = table[table["testbed"] == testbed]
    protocols = [p for p in data.PROTOCOLS if p in set(part["protocol"])]
    conditions = [c for c in CONDITIONS if c in set(part["condition"])]
    slot = 0.8 / max(len(protocols), 1)
    values = []
    for i, category in enumerate(axis.spec.categories):
        present = [p for p in protocols
                   if ((part["protocol"] == p) & (part["category"] == category)).any()]
        for k, protocol in enumerate(present):
            x = i + (k - (len(present) - 1) / 2) * slot
            rows = part[(part["protocol"] == protocol) & (part["category"] == category)]
            pts = [(c, float(rows[rows["condition"] == c]["mean_ms"].iloc[0]))
                   for c in conditions if (rows["condition"] == c).any()]
            ys = [y for _, y in pts]
            values.extend(ys)
            if len(ys) > 1:
                ax.plot([x, x], [min(ys), max(ys)], color=PROTOCOL_STYLE[protocol]["color"],
                        linewidth=2.0, solid_capstyle="butt", zorder=2)
            for condition, y in pts:
                ax.plot(x, y, zorder=3, **marker_kwargs(protocol, condition))
    log_axis(ax, values)
    return protocols, conditions


# --------------------------------------------------------------------------- kiểu B
def draw_shaded(ax, table, axis, testbed):
    part = table[table["testbed"] == testbed]
    protocols = [p for p in data.PROTOCOLS if p in set(part["protocol"])]
    conditions = [c for c in CONDITIONS if c in set(part["condition"])]
    values = []
    for i, category in enumerate(axis.spec.categories):
        present = [p for p in protocols
                   if ((part["protocol"] == p) & (part["category"] == category)).any()]
        bars = [(p, c) for p in present for c in conditions]
        width = 0.86 / max(len(bars), 1)
        for k, (protocol, condition) in enumerate(bars):
            rows = part[(part["protocol"] == protocol) & (part["category"] == category) &
                        (part["condition"] == condition)]
            if rows.empty:
                continue
            y = float(rows["mean_ms"].iloc[0])
            values.append(y)
            s = PROTOCOL_STYLE[protocol]
            x = i + (k - (len(bars) - 1) / 2) * width
            ax.bar(x, y, width * 0.92, facecolor=style.tint(s["color"], COND_TINT[condition]),
                   edgecolor=s["edge"], hatch=s["hatch"], linewidth=0.4, zorder=2)
    log_axis(ax, values)
    ax.set_ylim(bottom=ax.get_ylim()[0])
    return protocols, conditions


def workload_figure(workload: str, kind: str, horizontal: bool = False):
    if horizontal:
        table = pd.read_csv(OUT / f"{workload}_{kind}.csv")
        axis = workloads.W4_STREAMS if workload == "w4" else workloads.multi_stream_axis(workload)
    else:
        table, axis = stream_table(workload)
    labels = tick_labels(axis)
    fig = plt.figure(figsize=(style.DOUBLE_COLUMN * (2 if horizontal else 1), 6.8 if horizontal else 7.4), layout="constrained")
    fig.get_layout_engine().set(w_pad=0.03, h_pad=0.05, hspace=0.12, wspace=0.10)
    panels = PANELS
    if horizontal:
        emulated, cloud = fig.subfigures(1, 2, width_ratios=[3, 1], wspace=0.035)
        emulated.suptitle("Emulated path", fontsize=LEGEND, fontweight="bold")
        cloud.suptitle("Real-world Internet", fontsize=LEGEND, fontweight="bold")
        axes = list(emulated.subplots(1, 3)) + [cloud.subplots()]
        panels = (("pi-pi", "(a) Pi → Pi"),
                  ("pi-pc-lan", "(b) Pi → PC"),
                  ("agent", "(c) AI agent PC → Pi"),
                  ("pi-aws", "(d) Pi → cloud server"))
    else:
        axes = fig.subplots(2, 2).ravel()
    draw = draw_range if kind == "range" else draw_shaded
    protocols, conditions = set(), set()
    for ax, (testbed, title) in zip(axes, panels):
        p, c = draw(ax, table, axis, testbed)
        protocols.update(p)
        conditions.update(c)
        group_axis(ax, axis, labels)
        if horizontal and workload != "w4":
            for text in ax.texts:
                if text.get_text() in ("1\nstream", "2\nstreams", "4\nstreams"):
                    text.set_text(text.get_text().split("\n")[0])
            ax.set_xlabel("Streams", fontsize=TEXT, labelpad=26)
        if horizontal and workload == "w4":
            ax.tick_params(axis="x", labelrotation=90)
            for text in ax.texts:
                if text.get_text().startswith("W4-"):
                    text.set_text({"W4-CMD": "CMD", "W4-OUTPUT": "OUT", "W4-Multi-Workload": "MIX", "W4-MIX": "MIX"}.get(text.get_text(), text.get_text()))
                    text.set_position((0, -65))
        ax.set_title(title, fontsize=TEXT, loc="left", pad=4)
        ax.tick_params(axis="y", labelsize=NUMBER)
        label = YLABEL[workload]
        if workload in ("w1", "w2") and testbed == "agent":
            label = "Tool-call time (ms)"
        ax.set_ylabel(label, fontsize=TEXT)
    if horizontal:
        log_axis(axes[0], table["mean_ms"].to_numpy())
        for ax in axes[1:]:
            ax.sharex(axes[0])
            ax.sharey(axes[0])
            ax.tick_params(axis="y", labelleft=False, left=False)
        for ax in axes:
            ax.set_ylabel("")
            ax.set_xlabel("")
        fig.supylabel({"w1": "Command latency & tool-call time (ms)",
                       "w2": "Output latency & tool-call time (ms)"}.get(workload, YLABEL[workload]), fontsize=TEXT)
        fig.supxlabel("Streams" if workload != "w4" else "Scenario / stream", fontsize=TEXT)
    shown = [c for c in CONDITIONS if c in conditions and (kind == "range" or c != "real")]
    two_row_legend(fig, [p for p in data.PROTOCOLS if p in protocols], shown, kind)
    stem = style.horizontal_stem(workload, kind) if horizontal else OUT / f"{workload}_{kind}"
    save_csv(table, stem)
    save(fig, stem)


# --------------------------------------------------------------------------- kiểu C
OVERVIEW_ROWS = [("W1", s, n) for s, n in zip(data.WORKLOADS["w1"].categories,
                                              ("1 stream", "2 streams", "4 streams"))] + \
    [("W2", s, n) for s, n in zip(data.WORKLOADS["w2"].categories,
                                  ("1 stream", "2 streams", "4 streams"))] + \
    [("W3", s, n) for s, n in zip(data.WORKLOADS["w3"].categories,
                                  ("1 stream", "2 streams", "4 streams"))] + \
    [("W4", "W4-CMD#interactive", "W4-CMD"), ("W4", "W4-OUTPUT#interactive", "W4-OUTPUT"),
     ("W4", "W4-MIX#interactive", "W4-MIX")]


def overview(table: pd.DataFrame | None = None):
    if table is None:
        table = scenario_table()
        w4 = workloads.mean_table(workloads.w4_frames()).assign(workload="W4")
        table = pd.concat([table[table["workload"] != "W4"],
                           w4[w4["category"].str.endswith("#interactive")]], ignore_index=True)
    fig = plt.figure(figsize=(style.DOUBLE_COLUMN, 5.6), layout="constrained")
    fig.get_layout_engine().set(w_pad=0.03, h_pad=0.04, wspace=0.03)
    axes = fig.subplots(1, 4, sharey=True)
    y_of = {i: i for i in range(len(OVERVIEW_ROWS))}
    present_p, present_c = set(), set()
    for ax, (testbed, title) in zip(axes, PANELS):
        part = table[table["testbed"] == testbed]
        values = []
        for i, (workload, category, _) in enumerate(OVERVIEW_ROWS):
            rows = part[(part["workload"] == workload) & (part["category"] == category)]
            protocols = [p for p in data.PROTOCOLS if (rows["protocol"] == p).any()]
            for k, protocol in enumerate(protocols):
                y = y_of[i] + (k - (len(protocols) - 1) / 2) * 0.26
                sub = rows[rows["protocol"] == protocol]
                pts = [(c, float(sub[sub["condition"] == c]["mean_ms"].iloc[0]))
                       for c in CONDITIONS if (sub["condition"] == c).any()]
                xs = [x for _, x in pts]
                values.extend(xs)
                if len(xs) > 1:
                    ax.plot([min(xs), max(xs)], [y, y], color=PROTOCOL_STYLE[protocol]["color"],
                            linewidth=2.0, zorder=2)
                for condition, x in pts:
                    ax.plot(x, y, zorder=3, **marker_kwargs(protocol, condition, 5.5))
                present_p.add(protocol)
                present_c.update(c for c, _ in pts)
        ax.set_xscale("log")
        finite = [v for v in values if v > 0]
        ax.set_xlim(min(finite) / 1.5, max(finite) * 1.5)
        ticks = [t for t in (10, 100, 1000, 10000) if ax.get_xlim()[0] <= t <= ax.get_xlim()[1]]
        ax.xaxis.set_major_locator(FixedLocator(ticks))
        ax.xaxis.set_minor_locator(NullLocator())
        ax.set_xticklabels([f"{t:g}" for t in ticks], fontsize=NUMBER)
        ax.grid(True, axis="x")
        ax.grid(False, axis="y")
        short = title.split(") ")[1].replace(" (no emulation)", "").replace(", ", "\n")
        ax.set_title(f"{title.split(')')[0]})  {short}", fontsize=TEXT, pad=4)
        ax.set_xlabel("Mean latency &\ntool-call time (ms)" if testbed == "agent"
                      else "Mean latency (ms)", fontsize=TEXT)
        for b in (2.5, 5.5, 8.5):
            ax.axhline(b, color=INK, linewidth=0.6)
    axes[0].set_yticks(range(len(OVERVIEW_ROWS)))
    axes[0].set_yticklabels([f"{w} · {n}" if w != "W4" else n for w, _, n in OVERVIEW_ROWS],
                            fontsize=TEXT)
    axes[0].set_ylim(len(OVERVIEW_ROWS) - 0.5, -0.5)
    two_row_legend(fig, [p for p in data.PROTOCOLS if p in present_p],
                   [c for c in CONDITIONS if c in present_c])
    stem = OUT / "overview_range"
    save_csv(table, stem)
    save(fig, stem)


# --------------------------------------------------------------------------- lưu
def save_csv(table: pd.DataFrame, stem: Path) -> None:
    stem.parent.mkdir(parents=True, exist_ok=True)
    out = table.copy()
    for column in ("mean_ms", "ci_low", "ci_high"):
        if column in out:
            out[column] = out[column].round(2)
    out.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")


def save(fig, stem: Path) -> None:
    from matplotlib.text import Text
    for text in fig.findobj(Text):
        text.set_linespacing(style.LINE_SPACING)
    for suffix in (".pdf", ".png"):
        fig.savefig(f"{stem}{suffix}", pad_inches=0.03)
        WRITTEN.append(f"{stem}{suffix}")
    plt.close(fig)


def main() -> int:
    style.apply()
    OUT.mkdir(parents=True, exist_ok=True)
    for workload in ("w1", "w2", "w3", "w4"):
        workload_figure(workload, "range")
        workload_figure(workload, "shaded")
    overview()
    print(f"đã ghi {len(WRITTEN)} tệp vào {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
