"""Kiểu dáng chung cho mọi hình của paper.

Màu theo giao thức là cố định ở mọi hình: SSH3 vàng, SSH xanh dương, Mosh xanh
lá (đã chạy bộ kiểm palette: đạt phân biệt màu cho người mù màu; vàng thiếu
tương phản với nền nên mọi cột đều có viền đậm và nhãn số bằng mực đen). Mỗi
giao thức có thêm một kiểu gạch và một kiểu nét, để hình in đen trắng vẫn đọc
được, giống cách paper mẫu dùng gạch chéo.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import to_rgb  # noqa: E402
from matplotlib.patches import Patch  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.legend_handler import HandlerTuple  # noqa: E402

# Cỡ chữ và khoảng cách dòng theo template của bài: 9 pt, dòng 11,5 pt. Matplotlib
# tính khoảng cách dòng theo bội số cỡ chữ, nên 11,5 / 9.
FONT_SIZE = 12.0
NUMBER_SIZE = 10.0         # số: nhãn giá trị, số trên trục
TEXT_SIZE = 12.0           # chữ: tiêu đề, nhãn trục, chú giải, nhãn nhóm


def is_number(text: str) -> bool:
    """Nhãn chỉ gồm số (kể cả dấu, %, † và dấu trừ Unicode của matplotlib)."""
    import re
    return bool(re.fullmatch(r"[+\-\u2212]?\d+(\.\d+)?%?†?", text.strip()))
LINE_SPACING = 1.28         # khoảng cách dòng / cỡ chữ (11,5 pt ứng với chữ 9 pt)

INK = "#263445"
INK_MUTED = "#667486"
GRID = "#e4e9ef"

PROTOCOL_STYLE = {
    "ssh3": dict(label="SSH3", color="#C49445", edge="#805D26", hatch="//",
                 linestyle="-", marker="o"),
    "ssh": dict(label="SSH", color="#4D78A8", edge="#2E4F77", hatch="\\\\",
                linestyle="--", marker="s"),
    "mosh": dict(label="Mosh", color="#47958B", edge="#28635C", hatch="..",
                 linestyle=":", marker="^"),
}

PROFILE_LABELS = {"low": "Low", "medium": "Medium",
                  "high": "High"}
PROFILE_SHORT = {"low": "Low", "medium": "Medium", "high": "High"}
STAT_LABELS = {"mean": "Mean", "median": "Median", "p95": "P95"}

DOUBLE_COLUMN = 7.16
SINGLE_COLUMN = 3.5


def apply() -> None:
    plt.rcParams.update({
        "font.family": "sans-serif",
        "font.sans-serif": ["Arial", "Liberation Sans", "DejaVu Sans"],
        "font.size": FONT_SIZE,
        "axes.titlesize": FONT_SIZE,
        "axes.labelsize": FONT_SIZE,
        "xtick.labelsize": FONT_SIZE,
        "ytick.labelsize": FONT_SIZE,
        "legend.fontsize": FONT_SIZE,
        "axes.edgecolor": INK,
        "axes.labelcolor": INK,
        "axes.linewidth": 0.6,
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.titlepad": 8,
        "xtick.color": INK,
        "ytick.color": INK,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.major.size": 2.5,
        "ytick.major.size": 2.5,
        "axes.grid": True,
        "axes.grid.axis": "y",
        "grid.color": GRID,
        "grid.linestyle": "-",
        "grid.linewidth": 0.5,
        "axes.axisbelow": True,
        "hatch.linewidth": 0.3,
        "legend.frameon": False,
        "legend.edgecolor": "#9a9a9a",
        "legend.fancybox": False,
        "legend.framealpha": 1.0,
        "savefig.dpi": 300,
        "pdf.fonttype": 42,
        "ps.fonttype": 42,
        "figure.dpi": 150,
    })


# Cỡ chữ theo class USG hai cột: thân bài 9 pt, caption 8 pt, \footnotesize 7 pt.
# Hình rộng đúng \textwidth nên đưa vào LaTeX không bị co: tiêu đề panel 9 pt,
# trục và chú giải 8 pt, nhãn số 7 pt.


def label_color(protocol: str) -> str:
    """Màu nhãn số của một giao thức: sắc đậm của chính màu đường/cột đó.

    Màu gốc (nhất là vàng SSH3) quá nhạt để làm chữ trên nền trắng, nên dùng
    màu viền — cùng sắc độ, đủ tương phản để đọc.
    """
    return PROTOCOL_STYLE[protocol]["edge"]


def tint(color: str, amount: float = 0.72) -> tuple[float, float, float]:
    """Pha màu với trắng: nền cột nhạt để gạch chéo và viền nổi lên."""
    r, g, b = to_rgb(color)
    return (r + (1 - r) * amount, g + (1 - g) * amount, b + (1 - b) * amount)


HATCH_TINT = 0.45  # gạch nhạt hơn viền, như paper mẫu


def bar_kwargs(protocol: str) -> dict:
    """Lớp nền: màu nhạt và gạch nhạt (matplotlib lấy màu gạch từ edgecolor)."""
    style = PROTOCOL_STYLE[protocol]
    return dict(facecolor=tint(style["color"]), edgecolor=tint(style["color"], HATCH_TINT),
                hatch=style["hatch"], linewidth=0)


def outline_kwargs(protocol: str) -> dict:
    """Lớp viền: đậm, không gạch, vẽ chồng lên lớp nền."""
    return dict(facecolor="none", edgecolor=PROTOCOL_STYLE[protocol]["edge"], linewidth=0.55)


def draw_bar(ax, x, height, width, protocol, bottom=0.0, zorder=2):
    ax.bar(x, height, width, bottom=bottom, zorder=zorder, **bar_kwargs(protocol))
    ax.bar(x, height, width, bottom=bottom, zorder=zorder + 0.1, **outline_kwargs(protocol))


def bar_handle(protocol: str, label: str | None = None):
    """Ô chú giải hai lớp giống hệt cột."""
    return (Patch(**bar_kwargs(protocol)),
            Patch(label=label or PROTOCOL_STYLE[protocol]["label"], **outline_kwargs(protocol)))


def protocol_handles(protocols, kind: str = "bar"):
    handles = []
    for protocol in protocols:
        style = PROTOCOL_STYLE[protocol]
        if kind == "bar":
            handles.append(bar_handle(protocol))
        else:
            # "step" là đường CDF không có marker, nên chú giải cũng không có.
            marker = style["marker"] if kind == "line" else None
            handles.append(Line2D([0], [0], color=style["color"], lw=1.6,
                                  linestyle=style["linestyle"], marker=marker,
                                  markersize=5, markeredgecolor=style["edge"],
                                  label=style["label"]))
    return handles


def top_legend(fig, handles, ncol=None, y=1.0):
    labels = [h[-1].get_label() if isinstance(h, tuple) else h.get_label() for h in handles]
    fig.legend(handles=handles, labels=labels, loc="lower center", bbox_to_anchor=(0.5, y),
               ncol=ncol or len(handles), handlelength=2.6, handleheight=1.3,
               columnspacing=2.0, borderpad=0.5,
               handler_map={tuple: HandlerTuple(ndivide=1, pad=0)})


def fit_value_labels(fig, pad_px=4, rounds=8) -> None:
    """Nâng trục y tới khi mọi nhãn số xoay dọc nằm trọn trong khung (đo sau khi vẽ)."""
    for _ in range(rounds):
        fig.canvas.draw()
        renderer = fig.canvas.get_renderer()
        changed = False
        for ax in list(fig.axes) + [c for a in fig.axes for c in a.child_axes]:
            labels = [t for t in ax.texts if t.get_rotation() == 90 and t.get_visible()]
            if not labels or ax.get_yscale() != "linear":
                continue
            box = ax.get_window_extent(renderer)
            top_px = box.y1 - pad_px
            highest = max(t.get_window_extent(renderer).y1 for t in labels)
            if highest > top_px:
                low, high = ax.get_ylim()
                ax.set_ylim(low, high * (highest - box.y0) / (top_px - box.y0) * 1.02)
                changed = True
        if not changed:
            break


def save(fig, path_stem) -> list[str]:
    # Mọi chữ trong hình (kể cả chữ do hàm khác thêm vào) cùng một cỡ và khoảng dòng.
    from matplotlib.text import Text
    for text in fig.findobj(Text):
        if not getattr(text, "_keep_size", False):
            text.set_fontsize(NUMBER_SIZE if is_number(text.get_text()) else TEXT_SIZE)
        text.set_linespacing(LINE_SPACING)
    fit_value_labels(fig)
    written = []
    for suffix in (".pdf", ".png"):
        target = f"{path_stem}{suffix}"
        fig.savefig(target, bbox_inches="tight", pad_inches=0.02)
        written.append(target)
    plt.close(fig)
    return written


def horizontal_stem(workload: str, kind: str):
    """Workload-specific folder and descriptive filename for horizontal exports."""
    from pathlib import Path
    # Match the source names in figures/w1-fig through figures/w4-fig.
    metrics = {w: "streams_mean" for w in ("w1", "w2", "w3", "w4")}
    layouts = {"conditions": "by_network_condition", "range": "range",
               "shaded": "grouped_bars"}
    return (Path(__file__).resolve().parents[2] / "figures" / "horizontal" /
            workload.upper() / f"{workload}_{metrics[workload]}_{layouts[kind]}")
