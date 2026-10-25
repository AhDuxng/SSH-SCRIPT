"""Các loại hình dùng chung. Mỗi hàm nhận bảng số đã tính sẵn và trả về Figure.

Không hàm nào tự tính thống kê: số trên hình và số trong CSV đi kèm luôn là
cùng một bảng, nên kiểm CSV là kiểm hình.
"""

from __future__ import annotations

import math

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, LogNorm, to_rgb
from matplotlib.patches import Patch, PathPatch

import style
from style import INK, INK_MUTED, PROTOCOL_STYLE, PROFILE_LABELS

BAR_SLOT = 0.26
LABEL_SIZE = style.FONT_SIZE


def _fmt(value: float) -> str:
    return f"{value:.2f}"


def _present(protocols, category, lookup):
    return [p for p in protocols if (p, category) in lookup]


def slot_width(categories, protocols, lookup, group_width=0.94, max_slot=0.44):
    """Mọi cột trong một hình rộng bằng nhau; nhóm đông cột nhất lấp ~90 % khoảng."""
    most = max((len(_present(protocols, c, lookup)) for c in categories), default=1)
    return min(max_slot, group_width / max(most, 1))


def grouped_bars(ax, categories, category_labels, protocols, lookup, ylabel,
                 show_ci=True, slot=None, labels=True):
    """lookup[(protocol, category)] = (value, ci_low, ci_high)."""
    slot = slot or slot_width(categories, protocols, lookup)
    tops = []
    for index, category in enumerate(categories):
        present = _present(protocols, category, lookup)
        offset0 = -(len(present) - 1) / 2 * slot
        for position, protocol in enumerate(present):
            value, low, high = lookup[(protocol, category)]
            x = index + offset0 + position * slot
            style.draw_bar(ax, x, value, slot * 0.94, protocol)
            top = value
            if show_ci and np.isfinite(low) and np.isfinite(high):
                ax.errorbar(x, value, yerr=[[value - low], [high - value]], fmt="none",
                            ecolor=INK, elinewidth=0.6, capsize=1.8, capthick=0.6,
                            zorder=3)
                top = max(top, high)
            if labels:
                ax.annotate(_fmt(value), (x, top), xytext=(0, 1.5), textcoords="offset points",
                            ha="center", va="bottom", rotation=90, fontsize=LABEL_SIZE,
                            color=style.label_color(protocol))
            tops.append(top)
    ax.set_xticks(range(len(categories)))
    ax.set_xticklabels(category_labels)
    ax.set_xlim(-0.5, len(categories) - 0.5)
    ax.set_ylabel(ylabel)
    return max(tops) if tops else 0.0


ZOOM_RATIO = 0.25  # panel có cột cao nhất dưới 25 % trục chung thì phóng to


def _panel_top(lookup) -> float:
    tops = [max(v, h) if np.isfinite(h) else v for v, _, h in lookup.values()]
    return max(tops) if tops else 0.0


def add_zoom(ax, categories, category_labels, protocols, lookup, slot, panel_top):
    """Khung phóng to ở phần trống phía trên, nối với vùng tô xám ở đáy panel."""
    inset = ax.inset_axes([0.2, 0.4, 0.76, 0.48])
    grouped_bars(inset, categories, category_labels, protocols, lookup, "", slot=slot)
    inset.set_ylim(0, panel_top * 1.75)
    # Ít nhất ba vạch chia trên trục y của khung phóng to (0, 200, 400 ...), để
    # đọc được chiều cao cột so với trục, không chỉ nhìn nhãn số.
    from matplotlib.ticker import MaxNLocator
    inset.yaxis.set_major_locator(MaxNLocator(nbins=4, steps=[1, 2, 2.5, 5, 10]))
    # Nhãn trục x của khung phóng to trùng nhãn trục chính ngay bên dưới; ẩn đi để
    # chữ 9 pt không chạm nhau.
    inset.tick_params(labelsize=style.FONT_SIZE, length=2, pad=1.5)
    inset.tick_params(axis="x", length=0, labelbottom=False)
    for text in inset.texts:
        text.set_fontsize(7)
    inset.grid(True, axis="y")
    for spine in inset.spines.values():
        spine.set_linewidth(0.6)
    rect, connectors = ax.indicate_inset_zoom(inset, edgecolor="#6f6f6f", alpha=1.0)
    # Vùng chỉ báo nằm SAU cột (zorder thấp) để cột và nhãn gốc vẫn hiện đủ.
    rect.set_facecolor("none")
    rect.set_edgecolor("none")
    rect.set_linewidth(0)
    rect.set_zorder(0.5)
    for line in connectors:
        line.set_linestyle((0, (3, 2)))
        line.set_linewidth(0.6)
    return inset


SHARED_Y = True  # False: mỗi panel một trục y riêng (dùng cho hình ghép khổ nhỏ)


def draw_bar_panels(axes, lookups, categories, category_labels, protocols, slot, headroom,
                    ylabel):
    """Vẽ một hàng panel chung trục y; panel quá thấp được phóng to bằng khung con."""
    tops = [_panel_top(lookup) for lookup in lookups]
    peak = max(tops) if tops else 0.0
    top = peak * headroom if peak > 0 else 1.0
    small = [0 < t < ZOOM_RATIO * peak for t in tops]
    for index, (ax, lookup) in enumerate(zip(axes, lookups)):
        grouped_bars(ax, categories, category_labels, protocols, lookup,
                     ylabel if index == 0 else "", slot=slot)
        own = tops[index] * headroom if tops[index] > 0 else 1.0
        ax.set_ylim(0, top if SHARED_Y else own)
    for ax, lookup, t, is_small in zip(axes, lookups, tops, small):
        if is_small:
            add_zoom(ax, categories, category_labels, protocols, lookup, slot, t)


def bars_by_profile(table, spec, stat, ylabel, protocols=style.PROTOCOL_STYLE,
                    width=style.DOUBLE_COLUMN, height=2.75, headroom=1.5):
    protocols = [p for p in protocols if p in set(table["protocol"])]
    fig, axes = plt.subplots(1, 3, figsize=(width, height), sharey=True)
    peak = 0.0
    every = {(r.protocol, r.scenario): None for r in table[table["stat"] == stat].itertuples()}
    slot = slot_width(spec.categories, protocols, every)
    lookups = []
    for ax, profile in zip(axes, ("low", "medium", "high")):
        part = table[(table["profile"] == profile) & (table["stat"] == stat)]
        lookups.append({(r.protocol, r.scenario): (r.value, r.ci_low, r.ci_high)
                        for r in part.itertuples()})
        ax.set_title(PROFILE_LABELS[profile], pad=3)
    draw_bar_panels(axes, lookups, spec.categories, spec.category_labels, protocols, slot,
                    headroom, ylabel)
    style.top_legend(fig, style.protocol_handles(protocols))
    fig.tight_layout(w_pad=0.6)
    return fig


def bars_rows(items, stat, protocols=style.PROTOCOL_STYLE, width=style.DOUBLE_COLUMN,
              row_height=2.3, headroom=1.5, xlabel=""):
    """Nhiều hàng hình cột, mỗi hàng một workload: items = [(table, spec, ylabel)]."""
    present = set().union(*(set(t["protocol"]) for t, _, _ in items))
    protocols = [p for p in protocols if p in present]
    fig, grid = plt.subplots(len(items), 3, figsize=(width, row_height * len(items) + 0.35),
                             squeeze=False)
    for r, (table, spec, ylabel) in enumerate(items):
        every = {(x.protocol, x.scenario): None for x in table.itertuples()}
        slot = slot_width(spec.categories, protocols, every)
        lookups = []
        for c, profile in enumerate(("low", "medium", "high")):
            ax = grid[r][c]
            part = table[(table["profile"] == profile) & (table["stat"] == stat)]
            lookups.append({(row.protocol, row.scenario): (row.value, row.ci_low, row.ci_high)
                            for row in part.itertuples()})
            if r == 0:
                ax.set_title(PROFILE_LABELS[profile], pad=3)
            if r == len(items) - 1 and xlabel:
                ax.set_xlabel(xlabel)
        draw_bar_panels(grid[r], lookups, spec.categories, spec.category_labels, protocols,
                        slot, headroom, ylabel)
        for c in range(1, 3):
            grid[r][c].tick_params(labelleft=False)
    style.top_legend(fig, style.protocol_handles(protocols))
    fig.tight_layout(h_pad=0.5, w_pad=0.6)
    return fig


def lines_rows(items, stat, protocols=style.PROTOCOL_STYLE, width=style.DOUBLE_COLUMN,
               row_height=2.3):
    """Nhiều hàng hình đường theo số stream: items = [(table, ylabel)]."""
    present = set().union(*(set(t["protocol"]) for t, _ in items))
    protocols = [p for p in protocols if p in present]
    fig, grid = plt.subplots(len(items), 3, figsize=(width, row_height * len(items) + 0.35),
                             squeeze=False)
    points = {}
    for r, (table, ylabel) in enumerate(items):
        peak = 0.0
        for c, profile in enumerate(("low", "medium", "high")):
            ax = grid[r][c]
            part = table[(table["profile"] == profile) & (table["stat"] == stat)]
            for protocol in protocols:
                rows = part[part["protocol"] == protocol].sort_values("streams")
                if rows.empty:
                    continue
                s = PROTOCOL_STYLE[protocol]
                x, y = rows["streams"].to_numpy(), rows["value"].to_numpy()
                err = [y - rows["ci_low"].to_numpy(), rows["ci_high"].to_numpy() - y]
                ax.errorbar(x, y, yerr=err, color=s["color"], linestyle=s["linestyle"],
                            marker=s["marker"], markersize=4.2, linewidth=1.4,
                            markeredgecolor=s["edge"], markeredgewidth=0.6,
                            elinewidth=0.6, capsize=1.8, zorder=3)
                points.setdefault(ax, []).extend((xi, yi, style.label_color(protocol)) for xi, yi in zip(x, y))
                peak = max(peak, float(rows["ci_high"].max()))
            ax.set_xscale("log", base=2)
            ax.set_xticks([1, 2, 4])
            ax.set_xticklabels(["1", "2", "4"])
            ax.set_xlim(0.8, 6.8)
            ax.grid(True, axis="both")
            if r == 0:
                ax.set_title(PROFILE_LABELS[profile], pad=3)
            if r == len(items) - 1:
                ax.set_xlabel("Streams per connection")
            if c == 0:
                ax.set_ylabel(ylabel)
        for c in range(3):
            grid[r][c].set_ylim(0, peak * 1.25)
            if c:
                grid[r][c].tick_params(labelleft=False)
    fig.tight_layout(h_pad=0.5, w_pad=0.6)
    for ax, pts in points.items():
        _spread_labels(ax, pts)
    style.top_legend(fig, style.protocol_handles(protocols, kind="line"))
    return fig


def lines_by_streams(table, stat, ylabel, protocols=style.PROTOCOL_STYLE,
                     width=style.DOUBLE_COLUMN, height=2.75):
    """Trục x là số stream 1, 2, 4; dùng cho W1–W3."""
    protocols = [p for p in protocols if p in set(table["protocol"])]
    fig, axes = plt.subplots(1, 3, figsize=(width, height), sharey=True)
    peak = 0.0
    points = {}
    for ax, profile in zip(axes, ("low", "medium", "high")):
        part = table[(table["profile"] == profile) & (table["stat"] == stat)]
        for protocol in protocols:
            rows = part[part["protocol"] == protocol].sort_values("streams")
            if rows.empty:
                continue
            s = PROTOCOL_STYLE[protocol]
            x = rows["streams"].to_numpy()
            y = rows["value"].to_numpy()
            err = [y - rows["ci_low"].to_numpy(), rows["ci_high"].to_numpy() - y]
            ax.errorbar(x, y, yerr=err, color=s["color"], linestyle=s["linestyle"],
                        marker=s["marker"], markersize=4.2, linewidth=1.4,
                        markeredgecolor=s["edge"], markeredgewidth=0.6,
                        elinewidth=0.6, capsize=1.8, zorder=3)
            points.setdefault(ax, []).extend((xi, yi, style.label_color(protocol)) for xi, yi in zip(x, y))
            peak = max(peak, float(rows["ci_high"].max()))
        ax.set_xscale("log", base=2)
        ax.set_xticks([1, 2, 4])
        ax.set_xticklabels(["1", "2", "4"])
        ax.set_xlim(0.8, 6.8)
        ax.set_xlabel("Streams per connection")
        ax.set_title(PROFILE_LABELS[profile], pad=3)
        ax.grid(True, axis="both")
    axes[0].set_ylabel(ylabel)
    axes[0].set_ylim(0, peak * 1.25)
    fig.tight_layout(w_pad=0.6)
    for ax, pts in points.items():
        _spread_labels(ax, pts)
    style.top_legend(fig, style.protocol_handles(protocols, kind="line"))
    fig.tight_layout(w_pad=0.6)
    return fig


def _spread_labels(ax, pts, gap_points=7.5):
    """Nhãn số cạnh điểm; các nhãn cùng mốc x được đẩy xa nhau tối thiểu `gap_points`."""
    to_points = 72.0 / ax.figure.dpi
    by_x = {}
    for point in pts:
        x, y = point[0], point[1]
        color = point[2] if len(point) > 2 else INK
        by_x.setdefault(x, []).append((y, color))
    for x, items in by_x.items():
        items = sorted(items, key=lambda item: item[0])
        ys = [y for y, _ in items]
        colors = [color for _, color in items]
        pos = [ax.transData.transform((x, y))[1] * to_points for y in ys]
        placed = []
        for p in pos:
            placed.append(max(p, placed[-1] + gap_points) if placed else p)
        shift = (sum(pos) - sum(placed)) / len(placed)
        placed = [p + shift for p in placed]
        # Giữ nhãn trong khung: không thấp hơn đáy trục, không cao hơn đỉnh.
        bottom = ax.transAxes.transform((0, 0))[1] * to_points + 4
        top = ax.transAxes.transform((0, 1))[1] * to_points - 4
        if placed[0] < bottom:
            placed = [p + bottom - placed[0] for p in placed]
        if placed[-1] > top:
            placed = [p - (placed[-1] - top) for p in placed]
        for y, color, p, q in zip(ys, colors, pos, placed):
            ax.annotate(_fmt(y), (x, y), xytext=(5, q - p), textcoords="offset points",
                        fontsize=LABEL_SIZE, color=color, ha="left", va="center", zorder=5,
                        bbox=dict(boxstyle="square,pad=0.12", facecolor="white",
                                  edgecolor="none", alpha=0.85))


def _text_color(rgba) -> str:
    r, g, b = rgba[:3]
    return "white" if 0.299 * r + 0.587 * g + 0.114 * b < 0.5 else INK


def heatmap(ax, matrix, row_labels, col_labels, cmap, norm, fmt=_fmt,
            na_text="N/A", text_size=style.FONT_SIZE):
    """matrix có NaN ở ô không áp dụng; ô đó tô xám nhạt có gạch và ghi N/A."""
    data = np.ma.masked_invalid(np.asarray(matrix, float))
    ax.imshow(data, cmap=cmap, norm=norm, aspect="auto", interpolation="nearest")
    rows, cols = data.shape
    for i in range(rows):
        for j in range(cols):
            value = matrix[i][j]
            if value is None or not np.isfinite(value):
                ax.add_patch(plt.Rectangle((j - 0.5, i - 0.5), 1, 1, facecolor="#f2f2f2",
                                           edgecolor="#bdbdbd", hatch="////",
                                           linewidth=0, zorder=2))
                ax.text(j, i, na_text, ha="center", va="center", fontsize=text_size,
                        color=INK_MUTED, zorder=3)
                continue
            cell = ax.text(j, i, fmt(value), ha="center", va="center", fontsize=text_size,
                           color=_text_color(cmap(norm(value))), zorder=3)
            cell._keep_size = text_size != style.FONT_SIZE
    ax.set_xticks(range(cols))
    ax.set_xticklabels(col_labels)
    ax.set_yticks(range(rows))
    ax.set_yticklabels(row_labels)
    ax.tick_params(length=0)
    ax.set_xticks(np.arange(-0.5, cols, 1), minor=True)
    ax.set_yticks(np.arange(-0.5, rows, 1), minor=True)
    ax.grid(False)
    ax.grid(which="minor", color="white", linewidth=1.2, linestyle="-")
    ax.tick_params(which="minor", length=0)
    for spine in ax.spines.values():
        spine.set_visible(False)


def sequential_cmap(hex_color: str, name: str):
    """Một sắc độ, nhạt tới đậm (không cầu vồng)."""
    return LinearSegmentedColormap.from_list(name, [style.tint(hex_color, 0.94),
                                                    hex_color, _darken(hex_color, 0.45)])


def diverging_cmap():
    """Âm (SSH3 tốt hơn) về vàng SSH3, dương (SSH tốt hơn) về xanh SSH, giữa xám."""
    return LinearSegmentedColormap.from_list(
        "ssh3_vs_ssh", [_darken("#C49445", 0.25), "#C49445", "#F3F5F7",
                        "#4D78A8", _darken("#4D78A8", 0.35)])


def _darken(hex_color: str, amount: float):
    r, g, b = to_rgb(hex_color)
    return (r * (1 - amount), g * (1 - amount), b * (1 - amount))


def log_norm(values, floor=None):
    """`floor` cắt đáy thang màu: ô nhỏ hơn được tô màu nhạt nhất nhưng vẫn ghi số."""
    finite = [v for v in np.ravel(values) if v is not None and np.isfinite(v) and v > 0]
    low = min(finite) * 0.9 if floor is None else floor
    return LogNorm(vmin=low, vmax=max(finite) * 1.05, clip=True)


def cdf_axes(ax, series, xlabel, log=True):
    """series: list of (protocol, values)."""
    for protocol, values in series:
        values = np.sort(np.asarray(values, float))
        values = values[np.isfinite(values)]
        if values.size == 0:
            continue
        s = PROTOCOL_STYLE[protocol]
        y = np.arange(1, values.size + 1) / values.size
        ax.step(values, y, where="post", color=s["color"], linestyle=s["linestyle"],
                linewidth=1.4)
    if log:
        ax.set_xscale("log")
    ax.set_ylim(0, 1.0)
    ax.set_xlabel(xlabel)
    ax.grid(True, axis="both")


def boxes_by_profile(frame, spec, ylabel, protocols=style.PROTOCOL_STYLE, log=True,
                     width=style.DOUBLE_COLUMN, height=2.75):
    """Hộp là p25–p75, vạch giữa là median, râu là p5–p95, chấm trắng là mean."""
    protocols = [p for p in protocols if p in set(frame["protocol"])]
    fig, axes = plt.subplots(1, 3, figsize=(width, height), sharey=True)
    for ax, profile in zip(axes, ("low", "medium", "high")):
        part = frame[frame["profile"] == profile]
        for index, category in enumerate(spec.categories):
            present = [p for p in protocols if not part[(part["protocol"] == p) &
                                                       (part["scenario"] == category)].empty]
            offset0 = -(len(present) - 1) / 2 * BAR_SLOT
            for slot, protocol in enumerate(present):
                values = part[(part["protocol"] == protocol) &
                              (part["scenario"] == category)]["value"].dropna().to_numpy()
                s = PROTOCOL_STYLE[protocol]
                box = ax.boxplot(values, positions=[index + offset0 + slot * BAR_SLOT],
                                 widths=BAR_SLOT * 0.8, whis=(5, 95), showfliers=False,
                                 showmeans=True, patch_artist=True,
                                 meanprops=dict(marker="o", markersize=2.6,
                                                markerfacecolor="white",
                                                markeredgecolor=INK, markeredgewidth=0.5),
                                 medianprops=dict(color=INK, linewidth=0.9),
                                 whiskerprops=dict(color=s["edge"], linewidth=0.7),
                                 capprops=dict(color=s["edge"], linewidth=0.7))
                for patch in box["boxes"]:
                    patch.set(**style.bar_kwargs(protocol))
                    ax.add_patch(PathPatch(patch.get_path(), zorder=patch.get_zorder() + 0.1,
                                           **style.outline_kwargs(protocol)))
        ax.set_xticks(range(len(spec.categories)))
        ax.set_xticklabels(spec.category_labels)
        ax.set_xlim(-0.55, len(spec.categories) - 0.45)
        ax.set_title(PROFILE_LABELS[profile], pad=3)
        if log:
            ax.set_yscale("log")
            ax.grid(True, axis="y", which="major")
    axes[0].set_ylabel(ylabel)
    style.top_legend(fig, style.protocol_handles(protocols))
    fig.tight_layout(w_pad=0.6)
    return fig


STATE_STYLE = {
    "completed_pct": dict(label="Completed", facecolor="#d9d9d9", hatch=""),
    "stalled_pct": dict(label="Stalled", facecolor="#8c8c8c", hatch="...."),
    "partial_pct": dict(label="Partial output", facecolor="#8c8c8c", hatch="...."),
    "timeout_pct": dict(label="Timed out", facecolor="#B2182B", hatch=""),
    "other_pct": dict(label="Other", facecolor="#4d4d4d", hatch=""),
}


# Nhãn cho đơn vị là phím (W3/W4): ngưỡng kẹt 1 s và timeout 2 s đọc từ
# metadata.json của mọi lần chạy (stall_threshold_seconds, key_timeout_seconds).
KEYSTROKE_STATE_LABELS = {"completed_pct": "On time (≤ 1 s)",
                          "stalled_pct": "Stalled (1–2 s)",
                          "timeout_pct": "Timed out (> 2 s)"}


def completion_stacked(table, spec, states, protocols=style.PROTOCOL_STYLE,
                       width=style.DOUBLE_COLUMN, height=2.85, state_labels=None,
                       ylabel="Share of units (%)"):
    protocols = [p for p in protocols if p in set(table["protocol"])]
    fig, axes = plt.subplots(1, 3, figsize=(width, height), sharey=True)
    for ax, profile in zip(axes, ("low", "medium", "high")):
        part = table[table["profile"] == profile]
        ticks, labels = [], []
        for index, category in enumerate(spec.categories):
            present = [p for p in protocols if not part[(part["protocol"] == p) &
                                                       (part["scenario"] == category)].empty]
            offset0 = -(len(present) - 1) / 2 * 0.4
            for slot, protocol in enumerate(present):
                row = part[(part["protocol"] == protocol) &
                           (part["scenario"] == category)].iloc[0]
                x = index + offset0 + slot * 0.4
                bottom = 0.0
                for state in states:
                    height_pct = float(row[state])
                    if height_pct <= 0:
                        continue
                    st = STATE_STYLE[state]
                    ax.bar(x, height_pct, 0.37, bottom=bottom, facecolor=st["facecolor"],
                           hatch=st["hatch"], edgecolor="white", linewidth=0.8, zorder=2)
                    bottom += height_pct
                ax.bar(x, 100, 0.37, facecolor="none", edgecolor=PROTOCOL_STYLE[protocol]["edge"],
                       linewidth=0.9, zorder=3)
                ax.annotate(_fmt(float(row["completion_pct"])), (x, 100), xytext=(0, 1.5),
                            textcoords="offset points", ha="center", va="bottom",
                            rotation=90, fontsize=LABEL_SIZE, color=style.label_color(protocol))
                ticks.append(x)
                labels.append(PROTOCOL_STYLE[protocol]["label"])
            ax.text(index, -0.27, spec.category_labels[index], transform=ax.get_xaxis_transform(),
                    ha="center", va="top", fontsize=style.FONT_SIZE)
        ax.set_xticks(ticks)
        ax.set_xticklabels(labels, rotation=90, fontsize=style.FONT_SIZE)
        ax.set_xlim(-0.55, len(spec.categories) - 0.45)
        ax.set_ylim(0, 128)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_title(PROFILE_LABELS[profile], pad=3)
    axes[0].set_ylabel(ylabel)
    names = {**{s: STATE_STYLE[s]["label"] for s in states}, **(state_labels or {})}
    handles = [Patch(facecolor=STATE_STYLE[s]["facecolor"], hatch=STATE_STYLE[s]["hatch"],
                     edgecolor="white", label=names[s]) for s in states]
    style.top_legend(fig, handles)
    fig.tight_layout(w_pad=0.6)
    return fig


def completion_lollipop(table, spec, column, ylabel, protocols=style.PROTOCOL_STYLE,
                        width=style.DOUBLE_COLUMN, height=2.75):
    protocols = [p for p in protocols if p in set(table["protocol"])]
    values = table[column].dropna()
    floor = math.floor(max(0.0, values.min() - 5) / 5) * 5 if not values.empty else 0
    fig, axes = plt.subplots(1, 3, figsize=(width, height), sharey=True)
    for ax, profile in zip(axes, ("low", "medium", "high")):
        part = table[table["profile"] == profile]
        for index, category in enumerate(spec.categories):
            present = [p for p in protocols if not part[(part["protocol"] == p) &
                                                       (part["scenario"] == category)].empty]
            offset0 = -(len(present) - 1) / 2 * BAR_SLOT
            for slot, protocol in enumerate(present):
                value = float(part[(part["protocol"] == protocol) &
                                   (part["scenario"] == category)][column].iloc[0])
                x = index + offset0 + slot * BAR_SLOT
                s = PROTOCOL_STYLE[protocol]
                if not np.isfinite(value):
                    ax.text(x, floor + 1, "N/A", rotation=90, ha="center", va="bottom",
                            fontsize=LABEL_SIZE, color=INK_MUTED)
                    continue
                ax.vlines(x, floor, value, color=s["edge"], linewidth=1.0, zorder=2)
                ax.plot(x, value, marker=s["marker"], markersize=5, color=s["color"],
                        markeredgecolor=s["edge"], markeredgewidth=0.6, zorder=3)
                ax.annotate(_fmt(value), (x, value), xytext=(0, 4), textcoords="offset points",
                            ha="center", va="bottom", rotation=90, fontsize=LABEL_SIZE,
                            color=style.label_color(protocol))
        ax.set_xticks(range(len(spec.categories)))
        ax.set_xticklabels(spec.category_labels)
        ax.set_xlim(-0.55, len(spec.categories) - 0.45)
        ax.set_title(PROFILE_LABELS[profile], pad=3)
    axes[0].set_ylim(floor, 100 + (100 - floor) * 0.32)
    ticks = [t for t in axes[0].get_yticks() if floor <= t <= 100]
    axes[0].set_yticks(ticks)
    axes[0].set_yticklabels([f"{t:g}" for t in ticks])
    axes[0].set_ylabel(ylabel)
    style.top_legend(fig, style.protocol_handles(protocols, kind="line"))
    fig.tight_layout(w_pad=0.6)
    return fig


def paired_completion(table, spec, protocols=("ssh3", "ssh"), width=style.DOUBLE_COLUMN,
                      height=2.85):
    """Hai cột cho mỗi giao thức: hoàn thành (đặc) và đầy đủ (gạch)."""
    fig, axes = plt.subplots(1, 3, figsize=(width, height), sharey=True)
    slot = 0.225
    for ax, profile in zip(axes, ("low", "medium", "high")):
        part = table[table["profile"] == profile]
        for index, category in enumerate(spec.categories):
            bars = []
            for protocol in protocols:
                row = part[(part["protocol"] == protocol) & (part["scenario"] == category)]
                if row.empty:
                    continue
                bars.append((protocol, "completion_pct", float(row["completion_pct"].iloc[0])))
                bars.append((protocol, "completeness_pct", float(row["completeness_pct"].iloc[0])))
            offset0 = -(len(bars) - 1) / 2 * slot
            for k, (protocol, column, value) in enumerate(bars):
                s = PROTOCOL_STYLE[protocol]
                x = index + offset0 + k * slot
                solid = column == "completion_pct"
                if solid:
                    ax.bar(x, value, slot * 0.86, facecolor=s["color"], edgecolor=s["edge"],
                           linewidth=0.8, zorder=2)
                else:
                    style.draw_bar(ax, x, value, slot * 0.86, protocol)
                ax.annotate(_fmt(value), (x, value), xytext=(0, 1.5), textcoords="offset points",
                            ha="center", va="bottom", rotation=90, fontsize=LABEL_SIZE,
                            color=style.label_color(protocol))
        ax.set_xticks(range(len(spec.categories)))
        ax.set_xticklabels(spec.category_labels)
        ax.set_xlim(-0.55, len(spec.categories) - 0.45)
        ax.set_ylim(0, 132)
        ax.set_yticks([0, 25, 50, 75, 100])
        ax.set_title(PROFILE_LABELS[profile], pad=3)
    axes[0].set_ylabel("Rate (%)")
    handles = []
    for protocol in protocols:
        s = PROTOCOL_STYLE[protocol]
        handles.append(Patch(facecolor=s["color"], edgecolor=s["edge"],
                             label=f"{s['label']} keystroke completion"))
        handles.append(style.bar_handle(protocol, f"{s['label']} saved-file completeness"))
    style.top_legend(fig, handles, ncol=2)
    fig.tight_layout(w_pad=0.6)
    return fig

