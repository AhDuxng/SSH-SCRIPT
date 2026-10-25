#!/usr/bin/env python3
"""Vẽ hình W2 từ bảng tổng hợp đã xử lý."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_DIR))

import matplotlib.pyplot as plt

from harness.plotting import (
    DOUBLE_COLUMN,
    Series,
    clear_figures,
    deduplicated_legend,
    grouped_bars,
    per_stream_panels,
    percent_panels,
    save_figure,
    use_paper_style,
    value_or_none,
)
from stream_mux.capability import (
    label as protocol_label, supports_stream_count,
)

SCENARIOS = ("W2-S1", "W2-S2", "W2-S4")
PROTOCOL_ORDER = ("ssh", "ssh3", "mosh")

MIN_COMPLETION_RATE_PCT = 95.0


def load(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def scenario_index(rows) -> dict:
    return {(row["protocol"], row["scenario"]): row for row in rows}


def stream_index(rows) -> dict:
    return {
        (row["protocol"], row["scenario"], row["stream_role"]): row
        for row in rows
    }


def gated_value(lookup, key, column):
    value = value_or_none(lookup, key, column)
    if value is None or not column.startswith("completion_"):
        return value
    rate = value_or_none(lookup, key, "attempted_transfer_completion_rate_pct")
    if rate is None or rate < MIN_COMPLETION_RATE_PCT:
        return None
    return value


def build_series(lookup, column, gated=False):
    reader = gated_value if gated else value_or_none
    return [
        Series(
            protocol,
            [reader(lookup, (protocol, scenario), column) for scenario in SCENARIOS],
        )
        for protocol in PROTOCOL_ORDER
    ]


def matrix_note(lookup) -> str:
    missing = [
        protocol
        for protocol in PROTOCOL_ORDER
        if any((protocol, scenario) in lookup for scenario in SCENARIOS)
        and not all((protocol, scenario) in lookup for scenario in SCENARIOS)
    ]
    if not missing:
        return ""
    names = ", ".join(protocol_label(item) for item in missing)
    return (
        f"{names} chỉ được đo với một workload: giao thức này không cung cấp "
        "stream logic tương đương SSH channel hay QUIC stream."
    )


def plot_scenario_metric(lookup, output_dir, column, title, ylabel, stem, *, gated=False):
    figure, axis = plt.subplots(figsize=DOUBLE_COLUMN)
    series = build_series(lookup, column, gated=gated)
    grouped_bars(axis, SCENARIOS, series)
    axis.set_ylabel(ylabel)
    axis.set_title(title)
    deduplicated_legend(axis, ncol=3, loc="upper left")
    note = matrix_note(lookup)
    if gated:
        note = (note + " " if note else "") + (
            f"Không hiển thị nhóm có dưới {MIN_COMPLETION_RATE_PCT:.0f}% phép "
            "truyền hoàn tất."
        )
    if note:
        figure.text(0.5, -0.04, note, ha="center", fontsize=6.5, wrap=True)
    save_figure(figure, output_dir, stem)


INTEGRITY_MEASURES = (
    ("transfer_completion_rate_pct", "Hoàn thành"),
    ("completion_marker_rate_pct", "Marker"),
    ("content_complete_rate_pct", "Payload"),
    ("fully_verified_output_rate_pct", "+SHA-256"),
    ("raw_capture_exact_rate_pct", "Byte thô"),
)

COMPLETENESS_MEASURES = (
    ("output_completeness_pct", "Output đủ"),
    ("verified_output_ratio_pct", "Byte xác thực"),
    ("mean_content_coverage_pct", "Bao phủ"),
)


SCENARIO_TITLES = {
    "W2-S1": "W2-S1 · 1 workload",
    "W2-S2": "W2-S2 · 2 workload",
    "W2-S4": "W2-S4 · 4 workload",
}
SCENARIO_STREAMS = {"W2-S1": 1, "W2-S2": 2, "W2-S4": 4}


def role_label(protocol: str, role: str) -> str:
    if protocol == "mosh":
        return "Terminal"
    if role.startswith("output_"):
        return f"Stream {role.split('_', 1)[1]}"
    return role.replace("_", " ").title()


def plot_per_stream(
    streams, output_dir, column, title, ylabel, stem, *, percent=False,
):
    keep = [
        row for row in streams
        if supports_stream_count(
            row["protocol"], SCENARIO_STREAMS[row["scenario"]]
        )
    ]
    dropped = sorted({
        row["protocol"] for row in streams if row not in keep
    })
    note = ""
    if dropped:
        names = ", ".join(protocol_label(item) for item in dropped)
        note = (
            f"{names} chỉ được đo với một workload: giao thức này không cung "
            "cấp stream logic tương đương SSH channel hay QUIC stream."
        )
    figure = per_stream_panels(
        SCENARIOS, stream_index(keep), column, PROTOCOL_ORDER,
        ylabel=ylabel, title=title, scenario_titles=SCENARIO_TITLES,
        role_label=role_label, note=note, percent=percent,
    )
    save_figure(figure, output_dir, stem)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("result_dir", type=Path)
    parser.add_argument("output_dir", type=Path)
    parser.add_argument("--network", default="unspecified")
    args = parser.parse_args()

    use_paper_style()
    clear_figures(args.output_dir)
    scenarios = load(args.result_dir / "scenario_summary.csv")
    streams = load(args.result_dir / "stream_summary.csv")
    lookup = scenario_index(scenarios)
    suffix = f" ({args.network})"

    for metric in ("mean", "median", "p95", "p99"):
        plot_scenario_metric(
            lookup, args.output_dir, f"content_complete_{metric}_ms",
            f"W2 — thời điểm quan sát đủ payload, {metric.upper()}{suffix}",
            "Độ trễ (ms)", f"figure_1_content_complete_{metric}",
        )
        plot_scenario_metric(
            lookup, args.output_dir, f"completion_{metric}_ms",
            f"W2 — byte cuối của luồng, {metric.upper()}{suffix}",
            "Độ trễ (ms)", f"figure_1b_lossless_completion_{metric}", gated=True,
        )
        plot_scenario_metric(
            lookup, args.output_dir, f"setup_{metric}_ms",
            f"W2 — mở connection và sẵn sàng, {metric.upper()}{suffix}",
            "Thời gian thiết lập (ms)", f"figure_4_setup_{metric}",
        )
    plot_scenario_metric(
        lookup, args.output_dir, "command_visible_median_ms",
        f"W2 — thời điểm lệnh hiện là đã kết thúc, MEDIAN{suffix}",
        "Độ trễ (ms)", "figure_0_command_visible_median",
    )
    plot_scenario_metric(
        lookup, args.output_dir, "first_byte_median_ms",
        f"W2 — byte đầu tiên, MEDIAN{suffix}",
        "Độ trễ (ms)", "figure_2_first_byte_median",
    )
    plot_scenario_metric(
        lookup, args.output_dir, "throughput_mean_mib_s",
        f"W2 — thông lượng payload đã xác thực, MEAN{suffix}",
        "Thông lượng (MiB/s)", "figure_3_throughput_mean",
    )
    for metric in ("mean", "median", "p95", "p99"):
        plot_per_stream(
            streams, args.output_dir, f"content_complete_{metric}_ms",
            f"W2 — quan sát đủ payload theo từng stream, {metric.upper()}{suffix}",
            "Độ trễ (ms)", f"figure_6_per_stream_content_complete_{metric}",
        )
        plot_per_stream(
            streams, args.output_dir, f"completion_{metric}_ms",
            f"W2 — byte cuối của luồng theo từng stream, {metric.upper()}{suffix}",
            "Độ trễ (ms)", f"figure_6b_per_stream_completion_{metric}",
        )

    print(f"Đã lưu hình W2 vào {args.output_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
