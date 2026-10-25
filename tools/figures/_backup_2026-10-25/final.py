#!/usr/bin/env python3
"""Hình ghép cuối cho paper: mỗi workload một hình, bốn khối xếp hai cột.

    python3 tools/figures/final.py

    (a) Raspberry Pi → Raspberry Pi, emulated path   (b) Raspberry Pi → PC, emulated path
    (c) Raspberry Pi → cloud server, real-world Internet       (d) AI agent, PC → Raspberry Pi

Một chú giải lớn ở trên cùng. Hình vẽ đúng bề rộng \\textwidth (7,16 in) nên đưa vào
LaTeX với width=\\textwidth thì chữ ra đúng cỡ đã đặt, không bị co như khi ghép bốn
hình con. Số lấy từ CSV của `workloads.py` (đã kiểm với dữ liệu thô).

Ghi figures/final/{w1,w2,w3,w4}_final.{pdf,png}.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import data  # noqa: E402
import style  # noqa: E402
import workloads  # noqa: E402

FIG = data.REPO / "figures"
OUT = FIG / "final"
FONT = 11.0                 # cỡ chữ in ra (hình không bị co khi đưa vào LaTeX)
LEGEND_FONT = 12.5
ROW_HEIGHT = 1.60          # inch cho một hàng; cả hình ≈ 9,3 in, còn chỗ cho caption
SPECS = {
    "w1": ("w1-fig/w1_streams_mean.csv", workloads.multi_stream_axis("w1"),
           "Command latency (ms)"),
    "w2": ("w2-fig/w2_streams_mean.csv", workloads.multi_stream_axis("w2"),
           "Output latency (ms)"),
    "w3": ("w3-fig/w3_streams_mean.csv", workloads.multi_stream_axis("w3"),
           "Keystroke latency (ms)"),
    "w4": ("w4-fig/w4_streams_mean.csv", workloads.Axis(
        workloads.data.Workload("w4_final", "", "", workloads.W4_STREAMS.spec.categories,
                                ("Key", "Cmd", "Key", "Out", "Key", "Cmd", "Out"), "unit"),
        workloads.W4_STREAMS.groups), "Latency (ms)"),
}
LETTERS = {"pi-pi": "(a)", "pi-pc-lan": "(b)", "pi-aws": "(c)", "agent": "(d)"}


def block(subfig, table, axis, ylabel, row, marked=(), title=None, pad_rows=False):
    rows = len(row.conditions)
    axes = subfig.subplots(3 if pad_rows else rows, 1, squeeze=False)
    axes = [a[0] for a in axes]
    if pad_rows:
        for unused in axes[rows:]:
            unused.set_visible(False)
        axes = axes[:rows]
    middle = {rows // 2}
    # Nhãn số xoay dọc cỡ 9,5 pt cần chừng 40 % chiều cao panel phía trên cột cao nhất.
    protocols = workloads.draw_rows(axes, table, axis, ylabel, row, marked,
                                    ylabel_rows=middle, headroom=1.15)
    subfig.suptitle(title or LETTERS[row.key], x=0.0, ha="left", fontweight="bold", fontsize=FONT + 1)
    return protocols


def build(workload: str, horizontal: bool = False) -> list[str]:
    csv, axis, ylabel = SPECS[workload]
    table = pd.read_csv(FIG / csv)
    agent_table, agent_axis, agent_ylabel, marked = table, axis, ylabel, ()
    if workload in ("w1", "w2"):
        agent_table = pd.read_csv(FIG / f"{workload}-fig" / f"{workload}_tool_call_mean_agent_pc_to_pi_lan.csv")
        agent_ylabel = "Tool-call time (ms)"
    rows = {r.key: r for r in workloads.ROWS}

    height = (1 if horizontal else 2) * 3 * ROW_HEIGHT + 0.75
    fig = plt.figure(figsize=(style.DOUBLE_COLUMN * (2 if horizontal else 1), height), layout="constrained")
    fig.get_layout_engine().set(w_pad=0.04, h_pad=0.04, wspace=0.05, hspace=0.06)
    if horizontal:
        emulated, cloud = fig.subfigures(1, 2, width_ratios=[3, 1], wspace=0.035)
        emulated.suptitle("Emulated path", fontsize=LEGEND_FONT, fontweight="bold")
        cloud.suptitle("Real-world Internet", fontsize=LEGEND_FONT, fontweight="bold")
        a, b, d = emulated.subfigures(1, 3, wspace=0.04)
        c = cloud.subfigures(1, 1)
    else:
        top, bottom = fig.subfigures(2, 1, height_ratios=[1, 1])
        (a, b), (c, d) = top.subfigures(1, 2, wspace=0.03), bottom.subfigures(1, 2, wspace=0.03)
    present = set()
    present.update(block(a, table, axis, ylabel, rows["pi-pi"], title="(a) Pi → Pi" if horizontal else None))
    present.update(block(b, table, axis, ylabel, rows["pi-pc-lan"], title="(b) Pi → PC" if horizontal else None))
    present.update(block(c, table, axis, ylabel, rows["pi-aws"], title="(d) Pi → cloud server" if horizontal else None, pad_rows=horizontal))
    present.update(block(d, agent_table, agent_axis, agent_ylabel, rows["agent"], marked, title="(c) AI agent PC → Pi" if horizontal else None))
    protocols = [p for p in data.PROTOCOLS if p in present]
    fig.legend(handles=style.protocol_handles(protocols),
               labels=[style.PROTOCOL_STYLE[p]["label"] for p in protocols],
               loc="outside upper center", ncol=len(protocols), fontsize=LEGEND_FONT,
               handlelength=3.0, handleheight=1.5, columnspacing=3.0, borderpad=0.6,
               handler_map={tuple: style.HandlerTuple(ndivide=1, pad=0)})
    if horizontal:
        for sub in (a, b, c, d):
            for ax in sub.axes:
                for text in list(ax.texts):
                    if text.get_rotation() == 90 and style.is_number(text.get_text()):
                        text.remove()
                        continue
                    if text.get_text() in ("1 stream", "2 streams", "4 streams"):
                        text.set_text(text.get_text().split(" ")[0])
                if workload != "w4":
                    ax.set_xlabel("Streams", fontsize=FONT, labelpad=26)
                else:
                    from matplotlib.transforms import blended_transform_factory, offset_copy
                    ax.tick_params(axis="x", labelrotation=90)
                    for line in list(ax.lines):
                        if not line.get_clip_on():
                            line.remove()
                    for text in ax.texts:
                        if text.get_text().startswith("W4-"):
                            text.set_text({"W4-CMD": "CMD", "W4-OUTPUT": "OUT", "W4-Multi-Workload": "MIX", "W4-MIX": "MIX"}.get(text.get_text(), text.get_text()))
                            text.set_transform(offset_copy(blended_transform_factory(ax.transData, ax.transAxes), fig=fig, y=-65, units="points"))
    if horizontal:
        all_axes = [ax for sub in (a, b, d, c) for ax in sub.axes if ax.get_visible()]
        base = all_axes[0]
        base.set_ylim(0, max(ax.get_ylim()[1] for ax in all_axes))
        from matplotlib.ticker import MaxNLocator
        base.yaxis.set_major_locator(MaxNLocator(nbins=4))
        for ax in all_axes[1:]:
            ax.sharex(base)
            ax.sharey(base)
        for sub in (b, d, c):
            for ax in sub.axes:
                ax.tick_params(axis="y", labelleft=False, left=False)
        for ax in all_axes:
            ax.set_ylabel("")
            ax.set_xlabel("")
        fig.supylabel({"w1": "Command latency & tool-call time (ms)",
                       "w2": "Output latency & tool-call time (ms)"}.get(workload, ylabel), fontsize=FONT)
        fig.supxlabel("Streams" if workload != "w4" else "Scenario / stream", fontsize=FONT)
    fit_labels(fig)
    fig.align_ylabels([ax for sub in (a, c) for ax in sub.axes])
    fig.align_ylabels([ax for sub in (b, d) for ax in sub.axes])
    if horizontal:
        fig.canvas.draw()
        target = a.axes[0].get_window_extent()
        corners = c.transSubfigure.inverted().transform([[target.x0, target.y0], [target.x1, target.y1]])
        position = c.axes[0].get_position()
        fig.set_layout_engine("none")
        c.axes[0].set_position([position.x0, corners[0, 1], position.width, corners[1, 1] - corners[0, 1]])
    stem = style.horizontal_stem(workload, "conditions") if horizontal else OUT / f"{workload}_final"
    return save(fig, stem)


def fit_labels(fig, pad_px=4, rounds=8):
    """Nâng trục y của từng panel tới khi mọi nhãn số nằm trọn trong khung.

    Đo nhãn sau khi vẽ (đúng cỡ chữ in ra) thay vì đoán một tỉ lệ khoảng trống:
    panel có nhãn dài thì được nâng nhiều, panel nhãn ngắn giữ cột cao.
    """
    for text in fig.findobj(lambda o: hasattr(o, "set_fontsize") and hasattr(o, "get_text")):
        if text.get_text() not in LETTERS.values() and \
                text not in {t for leg in fig.legends for t in leg.get_texts()}:
            text.set_fontsize(FONT)
    for _ in range(rounds):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        changed = False
        for ax in fig.axes:
            labels = [t for t in ax.texts if t.get_rotation() == 90]
            if not labels:
                continue
            top_px = ax.get_window_extent(renderer).y1 - pad_px
            bottom_px = ax.get_window_extent(renderer).y0
            highest = max(t.get_window_extent(renderer).y1 for t in labels)
            if highest > top_px:
                low, high = ax.get_ylim()
                scale = (highest - bottom_px) / (top_px - bottom_px)
                ax.set_ylim(low, high * scale * 1.02)
                changed = True
        if not changed:
            break


def save(fig, stem: Path) -> list[str]:
    """Như style.save nhưng giữ cỡ chữ riêng của chú giải và nhãn khối."""
    from matplotlib.text import Text
    legend_texts = {t for leg in fig.legends for t in leg.get_texts()}
    for text in fig.findobj(Text):
        text.set_linespacing(style.LINE_SPACING)
        if text in legend_texts or text.get_text() in LETTERS.values():
            continue
        text.set_fontsize(FONT)
    stem.parent.mkdir(parents=True, exist_ok=True)
    written = []
    for suffix in (".pdf", ".png"):
        fig.savefig(f"{stem}{suffix}", pad_inches=0.03)
        written.append(f"{stem}{suffix}")
    plt.close(fig)
    return written


def main() -> int:
    style.apply()
    # Ở khổ một nửa trang, khung phóng to quá chật; nhãn số trên từng cột đã cho
    # đủ giá trị nên hình ghép không dùng khung phóng to.
    import charts
    charts.ZOOM_RATIO = 0.0
    # Mỗi hàng điều kiện mạng một trục y riêng: không có khung phóng to thì hàng Low
    # dùng chung trục với High sẽ chỉ còn cột sát đáy.
    charts.SHARED_Y = False
    written = []
    for workload in SPECS:
        written.extend(build(workload))
    print(f"đã ghi {len(written)} tệp vào {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
