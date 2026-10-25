#!/usr/bin/env python3
"""Hình hiệu năng THEO TỪNG STREAM cho kết quả agent_self (W1–W4).

    python3 agent_self/plot_streams.py [results_dir] [--profiles low,medium,high]

Mỗi kịch bản một panel, mỗi stream một cột, nhóm theo giao thức — cùng bố cục,
màu và hatch với hình per-stream của bộ script W1–W4 (`harness.plotting.
per_stream_panels`). Số liệu tính thẳng từ bảng thô theo schema gốc mà `mux`
ghi ra (w1_streams, w2_transfers, w3_keystrokes, w4_keystrokes, w4_background),
nên mỗi cột là MỘT stream vật lý trong connection, không phải trung bình kịch bản.

Hình ra ở `<results>/<profile>/figures/`:
  w1_per_stream_latency_<stat>                 độ trễ lệnh trong connection
  w2_per_stream_content_complete_<stat>        thời điểm quan sát đủ 100 KiB
  w3_<editor>_per_stream_keystroke_<stat>      echo từng phím
  w4_<editor>_editor_stream_keystroke_<stat>   echo phím của stream editor
  w4_<editor>_background_streams_<stat>        từng lệnh nền (Cmd / Output)
"""

from __future__ import annotations

import argparse
import csv
import statistics
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_DIR = HERE.parents[1]
sys.path.insert(0, str(REPO_DIR))

from harness.plotting import (  # noqa: E402
    per_stream_panels, save_figure, use_paper_style,
)

PROTOCOL_ORDER = ("ssh", "ssh3", "mosh")
STATS = ("mean", "median", "p95", "p99")
STAT_LABEL = {"mean": "MEAN", "median": "MEDIAN", "p95": "P95", "p99": "P99"}
SCENARIOS = {
    "w1": ("W1-S1", "W1-S2", "W1-S4"),
    "w2": ("W2-S1", "W2-S2", "W2-S4"),
    "w3": ("W3-I1", "W3-I2", "W3-I4"),
    "w4": ("W4-CMD", "W4-OUTPUT", "W4-MIX"),
}
STREAMS = {"S1": 1, "S2": 2, "S4": 4, "I1": 1, "I2": 2, "I4": 4}
MOSH_NOTE = ("Mosh chỉ được đo với một workload: nó đồng bộ một màn hình terminal, "
             "không có stream logic tương đương SSH channel hay QUIC stream.")


def read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def percentile(values: list[float], p: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * p
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


# {(giao thức, kịch bản, role): [giá trị]} → bảng thống kê đúng dạng
# per_stream_panels đọc (khoá → {"<stat>_ms": "..."}).
def summarize(samples: dict) -> dict:
    out = {}
    for key, values in samples.items():
        if not values:
            continue
        out[key] = {
            "mean_ms": statistics.mean(values), "median_ms": statistics.median(values),
            "p95_ms": percentile(values, 0.95), "p99_ms": percentile(values, 0.99),
            "n": len(values),
        }
    return out


def collect(rows: list[dict], value_column: str, keep, role_column="stream_role") -> dict:
    samples: dict = defaultdict(list)
    for row in rows:
        if not keep(row) or row.get(value_column) in ("", None):
            continue
        samples[(row["protocol"], row["scenario"], row[role_column])].append(
            float(row[value_column]))
    return samples


def stream_label(prefix: str):
    def label(protocol: str, role: str) -> str:
        if protocol == "mosh":
            return "Terminal"
        return f"Stream {role.rsplit('_', 1)[-1]}" if role.startswith(prefix) else role
    return label


def draw(lookup: dict, scenarios, out_dir: Path, stem: str, title: str, ylabel: str,
         role_label, note: str = "") -> int:
    present = [s for s in scenarios if any(k[1] == s for k in lookup)]
    if not present:
        return 0
    count = 0
    for stat in STATS:
        figure = per_stream_panels(
            present, lookup, f"{stat}_ms", PROTOCOL_ORDER, ylabel=ylabel,
            title=f"{title}, {STAT_LABEL[stat]}",
            scenario_titles={s: f"{s} · {STREAMS.get(s.split('-')[-1], '?')} workload"
                             if s.split("-")[-1] in STREAMS else s for s in present},
            role_label=role_label, note=note)
        save_figure(figure, out_dir, f"{stem}_{stat}")
        count += 1
    return count


def plot_profile(base: Path, profile: str) -> int:
    folder = base / profile
    out = folder / "figures"
    suffix = f" — agent ({profile})"
    made = 0

    # W1: độ trễ lệnh của primitive gốc bên trong connection (marker DONE).
    # S1 do agent tự chạy `ssh host lệnh`, không qua mux nên không có số theo stream.
    w1 = summarize(collect(read(folder / "w1" / "w1_streams.csv"), "latency_ms",
                           lambda r: r["status"] == "completed"))
    made += draw(w1, SCENARIOS["w1"], out, "w1_per_stream_latency",
                 f"W1 — độ trễ lệnh theo từng stream{suffix}", "Độ trễ (ms)",
                 stream_label("command_"),
                 "W1-S1 không có cột: agent tự chạy một lệnh ssh/ssh3/mosh cho mỗi tool "
                 "call, không đi qua mux nên không có độ trễ đo bên trong connection.")

    # W2: thời điểm quan sát đủ 25 dòng payload — so được chéo cả ba giao thức.
    w2 = summarize(collect(read(folder / "w2" / "w2_transfers.csv"),
                           "content_complete_latency_ms",
                           lambda r: r.get("content_complete") == "1"))
    made += draw(w2, SCENARIOS["w2"], out, "w2_per_stream_content_complete",
                 f"W2 — quan sát đủ payload theo từng stream{suffix}", "Độ trễ (ms)",
                 stream_label("output_"), MOSH_NOTE)

    # W3: echo từng phím, mỗi editor một hình.
    keys = read(folder / "w3" / "w3_keystrokes.csv")
    for editor in ("vim", "nano"):
        lookup = summarize(collect(keys, "latency_ms",
                                   lambda r: r["editor"] == editor and r["completed"] == "1"))
        made += draw(lookup, SCENARIOS["w3"], out, f"w3_{editor}_per_stream_keystroke",
                     f"W3 — echo từng phím theo từng stream, {editor}{suffix}",
                     "Độ trễ (ms)",
                     lambda p, r: "Terminal" if p == "mosh" else f"Stream {r.rsplit('_', 1)[-1]}",
                     MOSH_NOTE + " Số của Mosh là local prediction.")

    # W4: stream editor và các stream nền tách hai hình — hai thang đo khác nhau
    # (echo phím ~10 ms so với hoàn tất một lệnh nền hàng trăm ms).
    keys = read(folder / "w4" / "w4_keystrokes.csv")
    background = read(folder / "w4" / "w4_background.csv")
    for editor in ("vim", "nano"):
        lookup = summarize(collect(keys, "latency_ms",
                                   lambda r: r["editor"] == editor and r["completed"] == "1"))
        made += draw(lookup, SCENARIOS["w4"], out, f"w4_{editor}_editor_stream_keystroke",
                     f"W4 — echo phím của stream editor khi có tải nền, {editor}{suffix}",
                     "Độ trễ (ms)", lambda p, r: "Editor",
                     "Mỗi panel là một loại tải nền: CMD = lệnh ngắn, OUTPUT = cat 1 MiB, "
                     "MIX = cả hai. W4 không đo Mosh.")
        lookup = summarize(collect(background, "completion_latency_ms",
                                   lambda r: r["editor"] == editor and r["status"] == "completed"))
        made += draw(lookup, SCENARIOS["w4"], out, f"w4_{editor}_background_streams",
                     f"W4 — từng stream tải nền, {editor}{suffix}", "Độ trễ (ms)",
                     lambda p, r: {"command_0": "Cmd", "output_0": "Output 1 MiB"}.get(r, r),
                     "Cmd = một lệnh ngắn của W1 (gửi → nhận hết output); Output = cat 1 MiB.")
    return made


def main(argv: list) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results", nargs="?", default=str(HERE.parent / "results"))
    parser.add_argument("--profiles", default="low,medium,high")
    args = parser.parse_args(argv[1:])
    use_paper_style()
    base = Path(args.results)
    for profile in [p for p in args.profiles.split(",") if p]:
        if not (base / profile).exists():
            print(f"bỏ qua {profile}: không có {base / profile}")
            continue
        made = plot_profile(base, profile)
        print(f"{profile}: {made} hình (PNG + PDF) trong {base / profile / 'figures'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
