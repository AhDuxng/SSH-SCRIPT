#!/usr/bin/env python3
"""Hình độ đầy đủ và tỷ lệ hoàn thành cho W1–W5, dạng MA TRẬN NHIỆT."""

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

EXTRA_DIM = {"w3": "editor", "w4": "editor", "w5": "role"}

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


def draw_w5(results, out_dir, suffix, panel_label="điều kiện mạng"):
    written_any = []
    for filename, column, nice, stem, higher_better in W5_METRICS:
        rows = load(results / filename)
        if not rows or column not in rows[0]:
            continue
        by_class = "output_class" in rows[0]
        cells, columns = {}, []
        totals = {}
        for row in rows:
            protocol = row.get("protocol", "")
            if protocol not in PROTOCOL_ORDER:
                continue
            if by_class:
                key = row.get("output_class", "")
            else:
                if row.get("role", "") == "ALL":
                    continue
                key = row.get("scenario", "").replace("W5-", "")
            if not key:
                continue
            if key not in columns:
                columns.append(key)
            if by_class:
                value = number(row.get(column))
                if value is not None:
                    cells.setdefault(protocol, {})[key] = value
                continue
            done, total = number(row.get("n_completed")), number(row.get("n_turns"))
            if done is None or not total:
                continue
            acc = totals.setdefault((protocol, key), [0.0, 0.0])
            acc[0] += done
            acc[1] += total
        for (protocol, key), (done, total) in totals.items():
            cells.setdefault(protocol, {})[key] = 100.0 * done / total
        if not columns:
            continue
        bits = {"workload": "W5", "extra": None, "suffix": suffix}
        out = render([(panel_label, columns, cells)], column, nice,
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
                ink = "white" if norm(shortfall) > 0.55 else "#202124"
                axis.text(c, r, f"{value:.4g}" if value < 100 else "100",
                          ha="center", va="center", fontsize=7.5, color=ink)

        axis.set_xticks(range(len(columns)), columns, fontsize=7)
        axis.set_yticks(range(len(protocols)),
                        [PROTOCOL_LABEL[p] for p in protocols], fontsize=8)
        axis.set_title(label, fontsize=9)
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
            axis.set_yticks([])

    bar = figure.colorbar(image, ax=axes[0], fraction=0.018, pad=0.012,
                          shrink=0.85)
    bar.set_label("MÀU: phần thiếu = 100 − giá trị\n(điểm phần trăm)", fontsize=6.5)
    bar.ax.tick_params(labelsize=6)

    figure.suptitle(f"{title_bits['workload']} — {nice}{title_bits['suffix']}",
                    fontsize=11, y=1.10)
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
        label = args.label.strip()
        written = draw_w5(root, out_dir, "", label or "điều kiện mạng")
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
    for stale in out_dir.glob("rel_stream_*"):
        stale.unlink()
    if not made:
        print(f"  (không có chỉ số nào trong {root})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
