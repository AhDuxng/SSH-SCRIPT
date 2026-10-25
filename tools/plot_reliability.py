#!/usr/bin/env python3
"""Hình độ đầy đủ và tỷ lệ hoàn thành cho W1–W5, dạng MA TRẬN NHIỆT.

Vì sao không dùng cột như các bộ vẽ cũ: dữ liệu độ tin cậy là loại "gần như
hoàn hảo, thỉnh thoảng hỏng". Khảo sát toàn bộ repo cho thấy **trung vị là
100,00 % ở gần như mọi chỉ số**, còn thông tin nằm ở đuôi — W4 keystroke tụt
tới 27 %, W2 stream tới 0 %, W5 completion 81,7 %. Vẽ cột từ 0 đến 100 thì
chín cột 100 % trông y hệt nhau và một cột 98 % gần như không phân biệt được;
đó chính là hình mà người đọc phàn nàn là không dùng được cho paper.

Ma trận nhiệt hợp với dữ liệu này vì ba lẽ:

  1. In SỐ trong từng ô, nên giữ được độ chính xác của một bảng.
  2. Tô màu theo **mức thiếu hụt so với 100 %**, nên mắt chỉ bị kéo về đúng
     chỗ lệch; ô hoàn hảo gần như trắng và không gây nhiễu.
  3. Gộp được cả ba mức mạng vào một hình, thay vì ba hình rời mỗi hình là một
     bức tường 100 %.

Thang màu dùng PowerNorm gamma=0.35 chứ không tuyến tính: thiếu hụt 0,5 % đã
phải thấy được, trong khi vẫn còn dư địa để 73 % không bị bão hoà mất.

Dùng:
    python3 tools/plot_reliability.py <workload> <runset-root> [--out DIR]
        workload   : w1 | w2 | w3 | w4 | w5
        runset-root: thư mục chứa low/medium/high, hoặc chứa thẳng results/
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap, PowerNorm

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

PROTOCOL_ORDER = ("ssh", "ssh3", "mosh")
PROTOCOL_LABEL = {"ssh": "SSH", "ssh3": "SSH3", "mosh": "Mosh"}
PROFILE_ORDER = ("low", "medium", "high")

# Mỗi mục: (cột trong csv, tiêu đề hình, mã tệp, cao-là-tốt)
METRICS = {
    "w1": [
        ("command_completion_rate_pct", "tỷ lệ hoàn thành lệnh", "completion_command", True),
        ("stream_completion_rate_pct", "tỷ lệ hoàn thành stream", "completion_stream", True),
        ("output_completeness_pct", "tỷ lệ đầy đủ output", "completeness_output", True),
    ],
    "w2": [
        ("transfer_completion_rate_pct", "tỷ lệ hoàn thành phép truyền", "completion_transfer", True),
        ("stream_completion_rate_pct", "tỷ lệ hoàn thành stream", "completion_stream", True),
        ("output_completeness_pct", "tỷ lệ đầy đủ output", "completeness_output", True),
        ("mean_content_coverage_pct", "bao phủ nội dung trung bình", "completeness_coverage", True),
    ],
    "w3": [
        ("keystroke_completion_rate_pct", "tỷ lệ hoàn thành keystroke", "completion_keystroke", True),
        ("stream_completion_rate_pct", "tỷ lệ hoàn thành stream", "completion_stream", True),
    ],
    "w4": [
        ("keystroke_completion_rate_pct", "tỷ lệ hoàn thành keystroke", "completion_keystroke", True),
        ("stream_completion_rate_pct", "tỷ lệ hoàn thành stream", "completion_stream", True),
    ],
}

# Chỉ số PER-STREAM. Tồn tại vì trung bình của một kịch bản che mất một stream
# hỏng lẻ, mà đó đúng là thứ cần thấy khi so multiplexing: bốn stream trên cùng
# connection có thể hỏng rất lệch nhau. Cột là (kịch bản × vai trò).
STREAM_METRICS = {
    "w1": [
        ("command_completion_rate_pct", "tỷ lệ hoàn thành lệnh theo stream",
         "stream_completion_command", True),
        ("output_completeness_pct", "tỷ lệ đầy đủ output theo stream",
         "stream_completeness_output", True),
    ],
    "w2": [
        ("transfer_completion_rate_pct", "tỷ lệ hoàn thành phép truyền theo stream",
         "stream_completion_transfer", True),
        ("output_completeness_pct", "tỷ lệ đầy đủ output theo stream",
         "stream_completeness_output", True),
    ],
    "w3": [
        ("keystroke_completion_rate_pct", "tỷ lệ hoàn thành keystroke theo stream",
         "stream_completion_keystroke", True),
    ],
}


# Workload nào có thêm chiều `editor` thì cột là editor × kịch bản.
EXTRA_DIM = {"w3": "editor", "w4": "editor", "w5": "role"}

# W5 không có `scenario_summary.csv`; nó dùng tên tệp và tên cột riêng, và chỉ
# có MỘT cấu hình mạng (mạng thật) nên không chia panel theo profile.
W5_METRICS = [
    ("turn_summary.csv", "completion_rate_pct", "tỷ lệ hoàn thành lượt",
     "completion_turn", True),
    ("delivery_by_class.csv", "delivery_median_pct",
     "độ đầy đủ output (trung vị)", "completeness_delivery", True),
]


def load(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def number(raw):
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def find_runs(root: Path) -> list[tuple[str, Path]]:
    """Trả về [(nhãn, thư-mục-results)]. Ưu tiên low/medium/high nếu có."""
    runs = []
    for name in PROFILE_ORDER:
        results = root / name / "results"
        if results.is_dir():
            runs.append((name, results))
    if runs:
        return runs
    if (root / "results").is_dir():
        return [(root.name, root / "results")]
    if (root / "artifacts" / "results").is_dir():
        return [(root.name, root / "artifacts" / "results")]
    return []


def build_matrix(rows, column, extra):
    """-> (nhãn cột, {giao thức: {cột: giá trị}})"""
    cells, columns = {}, []
    for row in rows:
        protocol = row.get("protocol", "")
        if protocol not in PROTOCOL_ORDER:
            continue
        scenario = row.get("scenario", "").split("-")[-1]
        key = f"{row[extra]}\n{scenario}" if extra and row.get(extra) else scenario
        if key not in columns:
            columns.append(key)
        value = number(row.get(column))
        if value is not None:
            cells.setdefault(protocol, {})[key] = value
    return columns, cells


def build_stream_matrix(rows, column, extra):
    cells, columns = {}, []
    for row in rows:
        protocol = row.get("protocol", "")
        if protocol not in PROTOCOL_ORDER:
            continue
        scenario = row.get("scenario", "").split("-")[-1]
        role = row.get("stream_role", "")
        head = f"{row[extra]} " if extra and row.get(extra) else ""
        key = f"{head}{scenario}\n{role}"
        if key not in columns:
            columns.append(key)
        value = number(row.get(column))
        if value is not None:
            cells.setdefault(protocol, {})[key] = value
    return columns, cells


def draw_stream(metric, title_bits, runs, out_dir, stem):
    column, nice, _, higher_better = metric
    panels = []
    for label, results in runs:
        rows = load(results / "stream_summary.csv")
        if not rows or column not in rows[0]:
            continue
        columns, cells = build_stream_matrix(rows, column, title_bits["extra"])
        if columns and cells:
            panels.append((label, columns, cells))
    if not panels:
        return None
    bits = dict(title_bits)
    bits["extra"] = "role"          # nhãn hai dòng -> cần nới chú thích
    return render(panels, column, nice, higher_better, bits, out_dir, stem)


def draw_w5(results, out_dir, suffix):
    """W5 vẽ riêng: khoá theo (giao thức, kịch bản, vai trò) hoặc lớp output."""
    written_any = []
    for filename, column, nice, stem, higher_better in W5_METRICS:
        rows = load(results / filename)
        if not rows or column not in rows[0]:
            continue
        by_class = "output_class" in rows[0]
        cells, columns = {}, []
        for row in rows:
            protocol = row.get("protocol", "")
            if protocol not in PROTOCOL_ORDER:
                continue
            if by_class:
                key = row.get("output_class", "")
            else:
                if row.get("role", "") == "ALL":
                    continue        # dòng gộp; ma trận cần từng vai trò
                key = f"{row.get('scenario','').replace('W5-','')}\n{row.get('role','')}"
            if not key:
                continue
            if key not in columns:
                columns.append(key)
            value = number(row.get(column))
            if value is not None:
                cells.setdefault(protocol, {})[key] = value
        if not columns:
            continue
        bits = {"workload": "W5", "extra": None if by_class else "role",
                "suffix": suffix}
        out = render([(("mạng thật"), columns, cells)], column, nice,
                     higher_better, bits, out_dir, f"rel_{stem}")
        if out:
            written_any.append(out[0])
    return written_any


def draw(metric, title_bits, runs, out_dir, stem):
    column, nice, _, higher_better = metric
    panels = []
    for label, results in runs:
        rows = load(results / "scenario_summary.csv")
        if not rows or column not in rows[0]:
            continue
        columns, cells = build_matrix(rows, column, title_bits["extra"])
        if columns and cells:
            panels.append((label, columns, cells))
    if not panels:
        return None
    return render(panels, column, nice, higher_better, title_bits, out_dir, stem)


def render(panels, column, nice, higher_better, title_bits, out_dir, stem):
    protocols = [p for p in PROTOCOL_ORDER
                 if any(p in cells for _, _, cells in panels)]
    widths = [len(columns) for _, columns, _ in panels]
    figure, axes = plt.subplots(
        1, len(panels), squeeze=False,
        figsize=(1.0 + sum(0.62 * w for w in widths) + 0.9 * len(panels),
                 1.1 + 0.52 * len(protocols)),
        gridspec_kw={"width_ratios": widths},
    )

    # Màu theo mức THIẾU HỤT so với 100 %, không theo giá trị tuyệt đối.
    #
    # Thang tự dựng chứ không dùng thẳng `Reds`: `Reds` bắt đầu ở #fff5f0, nên
    # ô hoàn hảo vẫn bị ám hồng và người đọc tưởng có lỗi nhẹ. Ở đây 0 là
    # TRẮNG TINH, để "không thiếu gì" trông đúng là không có gì.
    norm = PowerNorm(gamma=0.35, vmin=0.0, vmax=100.0)
    cmap = LinearSegmentedColormap.from_list(
        "shortfall",
        ["#ffffff", "#fde0d3", "#fbaa8a", "#f2694c", "#cb2418", "#67000d"])
    image = None

    for axis, (label, columns, cells) in zip(axes[0], panels):
        grid = []
        for protocol in protocols:
            line = []
            for key in columns:
                value = cells.get(protocol, {}).get(key)
                line.append(None if value is None
                            else (100.0 - value if higher_better else value))
            grid.append(line)
        drawable = [[0.0 if v is None else v for v in line] for line in grid]
        image = axis.imshow(drawable, cmap=cmap, norm=norm, aspect="auto")

        for r, protocol in enumerate(protocols):
            for c, key in enumerate(columns):
                value = cells.get(protocol, {}).get(key)
                if value is None:
                    axis.add_patch(plt.Rectangle(
                        (c - 0.5, r - 0.5), 1, 1, facecolor="#eceff1",
                        edgecolor="#d0d3d6", linewidth=0.8, zorder=1))
                    axis.text(c, r, "—", ha="center", va="center",
                              fontsize=7, color="#9aa0a6", zorder=2)
                    continue
                shortfall = grid[r][c]
                # Chữ trắng trên ô đậm để vẫn đọc được.
                ink = "white" if norm(shortfall) > 0.55 else "#202124"
                axis.text(c, r, f"{value:.4g}" if value < 100 else "100",
                          ha="center", va="center", fontsize=7.5, color=ink)

        axis.set_xticks(range(len(columns)), columns, fontsize=7)
        axis.set_yticks(range(len(protocols)),
                        [PROTOCOL_LABEL[p] for p in protocols], fontsize=8)
        axis.set_title(label, fontsize=9)
        # Kẻ ô bằng XÁM NHẠT chứ không phải trắng. Khi mọi ô đều hoàn hảo thì
        # nền ô là trắng tinh; kẻ trắng sẽ làm cả ma trận tan vào nền giấy và
        # người đọc không còn thấy đây là một bảng.
        axis.set_xticks([x - 0.5 for x in range(1, len(columns))], minor=True)
        axis.set_yticks([y - 0.5 for y in range(1, len(protocols))], minor=True)
        axis.grid(which="minor", color="#d0d3d6", linewidth=0.8)
        axis.tick_params(which="minor", length=0)
        axis.tick_params(which="major", length=0)
        for spine in axis.spines.values():
            spine.set_visible(True)
            spine.set_color("#b8bcc0")
            spine.set_linewidth(0.8)
        if axis is not axes[0][0]:
            # Bỏ hẳn tick chứ không chỉ bỏ nhãn: vạch tick trơ lại trông như
            # một dấu gạch lạc lõng bên trái panel.
            axis.set_yticks([])

    bar = figure.colorbar(image, ax=axes[0], fraction=0.018, pad=0.012,
                          shrink=0.85)
    bar.set_label("thiếu hụt so với 100 %\n(điểm phần trăm)", fontsize=6.5)
    bar.ax.tick_params(labelsize=6)

    figure.suptitle(f"{title_bits['workload']} — {nice}{title_bits['suffix']}",
                    fontsize=11, y=1.10)
    # Nhãn trục x có thể hai dòng (editor + kịch bản), khi đó chú thích đặt ở
    # -0.06 sẽ đè lên nhãn. Đẩy xuống theo số dòng thật.
    caption_y = -0.20 if title_bits["extra"] else -0.10
    figure.text(0.5, caption_y,
                "Số trong ô là giá trị đo; màu là mức thiếu hụt so với 100 %, "
                "nên ô càng đậm càng hỏng nhiều. Ô trắng = hoàn hảo, "
                "— = cấu hình không được đo.",
                ha="center", fontsize=6.5)

    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for suffix in ("png", "pdf"):
        path = out_dir / f"{stem}.{suffix}"
        figure.savefig(path, dpi=200, bbox_inches="tight")
        written.append(path)
    plt.close(figure)
    return written


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("workload", choices=sorted(set(METRICS) | {"w5"}))
    parser.add_argument("runset")
    parser.add_argument("--out", default="")
    parser.add_argument("--label", default="")
    args = parser.parse_args(argv[1:])

    root = Path(args.runset)
    out_dir = Path(args.out) if args.out else root / "figures_reliability"
    if args.workload == "w5":
        suffix = f" ({args.label})" if args.label else ""
        written = draw_w5(root, out_dir, suffix)
        for path in written:
            print(f"  {path}")
        if not written:
            print(f"  (không có chỉ số W5 nào trong {root})")
        return 0

    runs = find_runs(root)
    if not runs:
        print(f"không tìm thấy results/ trong {root}", file=sys.stderr)
        return 1
    suffix = f" ({args.label})" if args.label else ""
    bits = {"workload": args.workload.upper(),
            "extra": EXTRA_DIM.get(args.workload),
            "suffix": suffix}

    made = 0
    for metric in METRICS[args.workload]:
        written = draw(metric, bits, runs, out_dir, f"rel_{metric[2]}")
        if written:
            made += 1
            print(f"  {written[0]}")
    for metric in STREAM_METRICS.get(args.workload, []):
        written = draw_stream(metric, bits, runs, out_dir, f"rel_{metric[2]}")
        if written:
            made += 1
            print(f"  {written[0]}")
    if not made:
        print(f"  (không có chỉ số nào trong {root})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
