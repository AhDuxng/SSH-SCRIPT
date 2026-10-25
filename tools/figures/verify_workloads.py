#!/usr/bin/env python3
"""Kiểm độc lập bộ hình `workloads.py`: tính lại mọi mean từ dữ liệu thô.

    python3 tools/figures/verify_workloads.py

Không dùng pandas hay mã vẽ: đọc CSV bằng module `csv`, gom theo
thiết bị · điều kiện · giao thức · kịch bản#stream rồi so với CSV đi kèm hình.
Thoát mã 1 nếu lệch.
"""

from __future__ import annotations

import csv
import math
import statistics
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIG = REPO / "figures"
TOL = 0.0051
PROFILES = ("low", "medium", "high")
SCRIPT = {"pi-pi": ("pi_runs", PROFILES), "pi-pc-lan": ("pi_runs_LAN", PROFILES),
          "pi-aws": ("pi_runs_server", ("real",))}
FILES = {  # tệp script, tệp agent, cột giá trị, cột stream
    "w1": ("samples.csv", "w1_streams.csv", "latency_ms", "stream_index"),
    "w2": ("transfers.csv", "w2_transfers.csv", "completion_latency_ms", "stream_index"),
    "w3": ("keystrokes.csv", "w3_keystrokes.csv", "latency_ms", "stream_role"),
    "w4": ("keystrokes.csv", "w4_keystrokes.csv", "latency_ms", "stream_role"),
}
FAILURES: list[str] = []
CHECKS = 0


def check(ok: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not ok:
        FAILURES.append(message)


def rows(path: Path):
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def num(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def script_dir(workload, folder, condition):
    base = REPO / f"{workload}-mux-tt" / folder
    if condition != "real":
        return base / condition / "results"
    for candidate in (base / "artifacts" / "results", base / "results"):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(base)


def sources(workload, script_name, agent_name):
    for testbed, (folder, conditions) in SCRIPT.items():
        for condition in conditions:
            yield testbed, condition, script_dir(workload, folder, condition) / script_name
    for condition in PROFILES:
        yield "agent", condition, REPO / "AI_Agent_terminal" / "results-new-pc" / condition / workload / agent_name


def compare(table, groups, label):
    for key, values in groups.items():
        row = table.get(key)
        check(row is not None, f"{label}: thiếu {key}")
        if row is None:
            continue
        mean = statistics.fmean(values)
        check(abs(float(row["mean_ms"]) - mean) <= TOL and int(row["n"]) == len(values),
              f"{label} {key}: {row['mean_ms']} (n={row['n']}) ≠ {mean:.4f} (n={len(values)})")
        low, high = float(row["ci_low"]), float(row["ci_high"])
        check(low - TOL <= float(row["mean_ms"]) <= high + TOL, f"{label} {key}: CI không chứa mean")
    check(len(table) == len(groups), f"{label}: CSV {len(table)} dòng, tính lại {len(groups)} nhóm")


def keyed(path):
    return {(r["testbed"], r["condition"], r["protocol"], r["category"]): r for r in rows(path)}


def check_streams(workload):
    script_name, agent_name, column, stream_col = FILES[workload]
    name = f"{workload}_streams_mean"
    table = keyed(FIG / f"{workload}-fig" / f"{name}.csv")
    groups = defaultdict(list)
    for testbed, condition, path in sources(workload, script_name, agent_name):
        for unit in rows(path):
            if workload == "w2" and unit["status"] != "completed":
                continue
            value = num(unit[column])
            if value is None:
                continue
            stream = int(unit[stream_col].rsplit("_", 1)[-1])
            groups[(testbed, condition, unit["protocol"], f"{unit['scenario']}#{stream}")].append(value)
    if workload in ("w1", "w2"):
        # Agent W1/W2 use tool-call time, verified separately below.
        groups = {k: g for k, g in groups.items() if k[0] != "agent"}
    compare(table, groups, name)
    for key, row in table.items():
        check(row["metric"] == "native_latency_ms", f"{name} {key}: metric {row['metric']}")


def check_w1_tool_call():
    """Thời gian tool call theo stream = t_tool − (stream cuối xong − stream này xong)."""
    table = keyed(FIG / "w1-fig" / "w1_tool_call_mean_agent_pc_to_pi_lan.csv")
    groups = defaultdict(list)
    for condition in PROFILES:
        base = REPO / "AI_Agent_terminal" / "results-new-pc" / condition / "w1"
        calls = {}
        for call in rows(base / "calls.csv"):
            if call["status"] == "completed" and call["rejected"] == "0":
                calls[(call["session_tag"], call["call_no"])] = call
                if call["scenario"] == "W1-S1":
                    groups[("agent", condition, call["protocol"], "W1-S1#0")].append(
                        float(call["t_tool_ms"]))
        by_call = defaultdict(list)
        for stream in rows(base / "w1_streams.csv"):
            by_call[(stream["session_tag"], stream["call_no"])].append(stream)
        for key, streams in by_call.items():
            call = calls.get(key)
            if call is None:
                continue
            start, end = int(call["start_ns"]), int(call["end_ns"])
            last = max(int(s["end_mono_ns"]) for s in streams)
            for s in streams:
                stream_end = int(s["end_mono_ns"])
                check(start < stream_end <= end, f"mốc stream ngoài tool call {key}")
                value = float(call["t_tool_ms"]) - (last - stream_end) / 1e6
                groups[("agent", condition, s["protocol"], f"{s['scenario']}#{s['stream_index']}")].append(value)
    compare(table, groups, "w1_tool_call_mean")
    for key, row in table.items():
        check(row["metric"] == "tool_call_per_stream_ms", f"w1_tool_call {key}: metric")


def check_w2_tool_call():
    """Recompute W2 tool-call time from raw CSVs without the plotting code."""
    table = keyed(FIG / "w2-fig" / "w2_tool_call_mean_agent_pc_to_pi_lan.csv")
    groups = defaultdict(list)
    for condition in PROFILES:
        base = REPO / "AI_Agent_terminal" / "results-new-pc" / condition / "w2"
        calls = {(r["session_tag"], r["call_no"]): r for r in rows(base / "calls.csv")
                 if r["status"] == "completed" and r["rejected"] == "0"}
        by_call = defaultdict(list)
        for transfer in rows(base / "w2_transfers.csv"):
            by_call[(transfer["session_tag"], transfer["call_no"])].append(transfer)
        for key, transfers in by_call.items():
            call = calls.get(key)
            if call is None:
                continue
            check(len({r["stream_index"] for r in transfers}) == int(call["stream_count"]),
                  f"W2 missing stream {condition} {key}")
            tool_ms = float(call["t_tool_ms"])
            check(abs(tool_ms - (int(call["end_ns"]) - int(call["start_ns"])) / 1e6) <= 0.0006,
                  f"W2 tool-call duration mismatch {condition} {key}")
            endpoints = [int(r["last_byte_time_ns"]) for r in transfers if r["last_byte_time_ns"]]
            if not endpoints:
                continue
            last = max(endpoints)
            for transfer in transfers:
                if transfer["status"] != "completed":
                    continue
                end = int(transfer["last_byte_time_ns"])
                wait_ms = (last - end) / 1e6
                check(0 <= wait_ms < tool_ms, f"W2 invalid stream wait {condition} {key}")
                value = tool_ms - wait_ms
                groups[("agent", condition, transfer["protocol"],
                        f"{transfer['scenario']}#{transfer['stream_index']}")].append(value)
    compare(table, groups, "w2_tool_call_mean")
    for key, row in table.items():
        check(row["metric"] == "tool_call_per_stream_ms", f"w2_tool_call {key}: metric")
    for path in [FIG / "design" / f"w2_{kind}.csv" for kind in ("range", "shaded")] + [
            FIG / "horizontal" / "W2" / f"w2_streams_mean_{kind}.csv"
            for kind in ("range", "grouped_bars")]:
        derived = {k: r for k, r in keyed(path).items() if k[0] == "agent"}
        compare(derived, groups, str(path.relative_to(FIG)))


def check_w4_streams():
    """W4 gộp: stream gõ phím (độ trễ phím) và stream tải nền (thao tác hoàn tất)."""
    table = keyed(FIG / "w4-fig" / "w4_streams_mean.csv")
    groups = defaultdict(list)
    for testbed, condition, path in sources("w4", "keystrokes.csv", "w4_keystrokes.csv"):
        for unit in rows(path):
            value = num(unit["latency_ms"])
            if value is not None:
                groups[(testbed, condition, unit["protocol"], f"{unit['scenario']}#interactive")].append(value)
    for testbed, condition, path in sources("w4", "background.csv", "w4_background.csv"):
        for unit in rows(path):
            value = num(unit["completion_latency_ms"])
            if unit["status"] != "completed" or value is None:
                continue
            role = unit["stream_role"].replace("_0", "")
            groups[(testbed, condition, unit["protocol"], f"{unit['scenario']}#{role}")].append(value)
    compare(table, groups, "w4_streams_mean")
    for key, row in table.items():
        expected = "keystroke_latency_ms" if key[3].endswith("#interactive") else "background_operation_ms"
        check(row["metric"] == expected, f"w4 metric {key}")


def check_burst_streams():
    table = keyed(FIG / "w2-fig" / "w2_burst_streams_mean_pi_to_pi_lan.csv")
    groups = defaultdict(list)
    for burst in ("4kb", "8kb", "16kb"):
        path = REPO / "w2-mux-tt" / "pi_runs_reno" / burst / "high" / "results" / "transfers.csv"
        for unit in rows(path):
            value = num(unit["completion_latency_ms"])
            if unit["status"] == "completed" and value is not None:
                groups[("burst", burst, unit["protocol"],
                        f"{unit['scenario']}#{unit['stream_index']}")].append(value)
    compare(table, groups, "w2_burst_streams")


def check_heatmap():
    """Mỗi ô heatmap phải trùng đúng ô tương ứng trong CSV của hình workload (đã kiểm với thô)."""
    heat = rows(FIG / "heatmap" / "streams_workloads_testbeds_mean.csv")
    check(len(heat) == 59 * 10, f"heatmap: {len(heat)} ô, cần 590")
    sources = {"W1": [FIG / "w1-fig" / "w1_streams_mean.csv",
                      FIG / "w1-fig" / "w1_tool_call_mean_agent_pc_to_pi_lan.csv"],
               "W2": [FIG / "w2-fig" / "w2_streams_mean.csv",
                      FIG / "w2-fig" / "w2_tool_call_mean_agent_pc_to_pi_lan.csv"],
               "W3": [FIG / "w3-fig" / "w3_streams_mean.csv"],
               "W4": [FIG / "w4-fig" / "w4_streams_mean.csv"]}
    lookup = {}
    for workload, paths in sources.items():
        for path in paths:
            for r in rows(path):
                lookup[(workload, r["testbed"], r["condition"], r["protocol"], r["category"])] = r
    for cell in heat:
        source = lookup.get((cell["workload"], cell["testbed"], cell["condition"],
                             cell["protocol"], cell["category"]))
        check(source is not None, f"heatmap ô không có nguồn: {cell}")
        if source is None:
            continue
        check(cell["mean_ms"] == source["mean_ms"] and cell["metric"] == source["metric"],
              f"heatmap {cell['workload']} {cell['testbed']} {cell['condition']} "
              f"{cell['protocol']} {cell['category']}: {cell['mean_ms']} ≠ {source['mean_ms']}")


def check_delta():
    """ΔM của mean gộp mọi stream: tính lại từ dữ liệu thô (script, ba cặp thiết bị)."""
    table = rows(FIG / "heatmap" / "ssh3_vs_ssh_mean_testbeds.csv")
    check(len(table) == 2 * 3 * 3 * 4 + 3 * 4, f"ΔM: {len(table)} dòng, cần 84")
    means = {}
    for workload, (name, _, column, _) in FILES.items():
        for testbed, (folder, conditions) in SCRIPT.items():
            for condition in conditions:
                groups = defaultdict(list)
                for unit in rows(script_dir(workload, folder, condition) / name):
                    if workload == "w2" and unit["status"] != "completed":
                        continue
                    value = num(unit[column])
                    if value is not None:
                        groups[(unit["protocol"], unit["scenario"])].append(value)
                for (protocol, scenario), values in groups.items():
                    means[(testbed, condition, protocol, scenario)] = statistics.fmean(values)
    for row in table:
        key = (row["testbed"], row["condition"])
        a, b = means[key + ("ssh3", row["scenario"])], means[key + ("ssh", row["scenario"])]
        check(abs(float(row["change_pct"]) - 100 * (a - b) / b) <= TOL,
              f"ΔM {row['testbed']} {row['condition']} {row['scenario']}: "
              f"{row['change_pct']} ≠ {100 * (a - b) / b:.4f}")


def check_rates():
    """Hoàn thành và đầy đủ, gộp mọi kịch bản và stream: đếm lại từ dữ liệu thô."""
    table = {(r["workload"], r["testbed"], r["condition"], r["protocol"]): r
             for r in rows(FIG / "reliability" / "completion_rate.csv")}
    check(rows(FIG / "reliability" / "output_completeness.csv") ==
          [r for r in rows(FIG / "reliability" / "completion_rate.csv") if r["workload"] == "W2"],
          "CSV độ đầy đủ phải đúng các dòng W2 của CSV hoàn thành")
    counts = defaultdict(lambda: [0, 0, 0, 0])   # n, hoàn thành, kiểm được, đầy đủ
    for workload, (name, agent_name, _, _) in FILES.items():
        for testbed, condition, path in sources(workload, name, agent_name):
            for unit in rows(path):
                c = counts[(workload.upper(), testbed, condition, unit["protocol"])]
                c[0] += 1
                c[1] += (unit["completed"] == "1") if workload in ("w3", "w4") \
                    else (unit["status"] == "completed")
                if workload == "w1" and unit.get("output_verifiable") == "1" or workload == "w2":
                    c[2] += 1
                    c[3] += unit["output_complete"] == "1"
    for condition in PROFILES:
        for call in rows(REPO / "AI_Agent_terminal" / "results-new-pc" / condition / "w1" / "calls.csv"):
            if call["scenario"] == "W1-S1" and call["rejected"] == "0":
                c = counts[("W1", "agent", condition, call["protocol"])]
                c[0] += 1
                c[1] += call["status"] == "completed"
    for testbed, (folder, conditions) in SCRIPT.items():
        for condition in conditions:
            for stream in rows(script_dir("w4", folder, condition) / "streams.csv"):
                if stream["stream_role"] == "interactive_0":
                    c = counts[("W4", testbed, condition, stream["protocol"])]
                    c[2] += 1
                    c[3] += int(float(stream["complete_outputs"])) == 1
    check(len(table) == len(counts), f"tỉ lệ: CSV {len(table)} dòng, đếm {len(counts)} nhóm")
    for key, (n, done, verifiable, complete) in counts.items():
        row = table.get(key)
        check(row is not None, f"tỉ lệ thiếu {key}")
        if row is None:
            continue
        check(int(row["units"]) == n and abs(float(row["completion_pct"]) - 100 * done / n) <= TOL,
              f"hoàn thành {key}: {row['completion_pct']} ≠ {100 * done / n:.4f}")
        if verifiable:
            check(row["completeness_pct"] != "" and
                  abs(float(row["completeness_pct"]) - 100 * complete / verifiable) <= TOL,
                  f"đầy đủ {key}: {row['completeness_pct']} ≠ {100 * complete / verifiable:.4f}")
        else:
            check(row["completeness_pct"] == "", f"đầy đủ {key} phải là N/A")


def check_files():
    every = ("pi_to_pi_lan", "pi_to_pc_lan", "pi_to_aws_internet", "agent_pc_to_pi_lan")
    stems = [("w3-fig/w3_streams_mean", every)] + \
        [(f"{w}-fig/{w}_streams_mean", every[:3]) for w in ("w1", "w2")] + \
        [(f"{w}-fig/{w}_tool_call_mean", every[3:]) for w in ("w1", "w2")] + \
        [
         ("w4-fig/w4_streams_mean", every), ("heatmap/ssh3_vs_ssh_mean_testbeds", None),
         ("w2-fig/w2_burst_streams_mean", ("pi_to_pi_lan",)),
         ("heatmap/streams_workloads_testbeds_mean_w1_w2", None),
         ("heatmap/streams_workloads_testbeds_mean_w3_w4", None),
         ("reliability/completion_rate", None), ("reliability/output_completeness", None)] + \
        [(f"{w}-fig/{w}_keystroke_cdf", every) for w in ("w3", "w4")]
    for stem, testbeds in stems:
        if testbeds is None:
            for suffix in (".pdf", ".png"):
                check((FIG / f"{stem}{suffix}").exists(), f"thiếu {stem}{suffix}")
            continue
        for testbed in testbeds:
            for suffix in (".pdf", ".png"):
                path = FIG / f"{stem}_{testbed}{suffix}"
                check(path.exists() and path.stat().st_size > 5000, f"thiếu hoặc hỏng {path.name}")
            pdf = (FIG / f"{stem}_{testbed}.pdf").read_bytes()
            check(b"/Type3" not in pdf and b"/FontFile2" in pdf, f"font PDF {stem}_{testbed}")
    for path in FIG.glob("*/*.csv"):
        for row in rows(path):
            for column, text in row.items():
                if text and "." in text and num(text) is not None:
                    check(len(text.split(".")[1]) == 2, f"{path.name} {column}={text}")


def main() -> int:
    for step, args in [(check_streams, (w,)) for w in ("w1", "w2", "w3")] + \
            [(check_w1_tool_call, ()), (check_w2_tool_call, ()), (check_w4_streams, ()), (check_burst_streams, ()),
             (check_heatmap, ()), (check_delta, ()), (check_rates, ()), (check_files, ())]:
        before, failed = CHECKS, len(FAILURES)
        step(*args)
        name = step.__name__ + (f"({args[0]})" if args else "")
        print(f"{name:28s} {CHECKS - before:6d} phép kiểm, {len(FAILURES) - failed} lỗi")
    print(f"TỔNG: {CHECKS} phép kiểm, {len(FAILURES)} lỗi")
    for failure in FAILURES[:30]:
        print("  LỖI:", failure)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
