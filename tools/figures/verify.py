#!/usr/bin/env python3
"""Đối chiếu độc lập mọi số trong `figures/` với dữ liệu gốc và bảng của harness.

    python3 tools/figures/verify.py

Không dùng `data.py` hay numpy để tính lại: đọc CSV bằng module `csv`, tính
phân vị bằng đúng công thức của `harness/statistics.py`, rồi so với (1) CSV đi
kèm hình và (2) `scenario_summary.csv` mà harness ghi lúc đo. Thoát mã 1 nếu
có bất kỳ chỗ nào lệch.
"""

from __future__ import annotations

import csv
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIG = REPO / "figures"
PROFILES = ("low", "medium", "high")
TOL = 0.0051          # CSV làm tròn 2 chữ số → sai số tối đa 0,005
SUMMARY_TOL = 0.0051  # summary của harness làm tròn 3 chữ số, hình làm tròn 2
FAILURES: list[str] = []
CHECKS = 0


def check(condition: bool, message: str) -> None:
    global CHECKS
    CHECKS += 1
    if not condition:
        FAILURES.append(message)


def rows(path: Path):
    with open(path, newline="") as handle:
        return list(csv.DictReader(handle))


def raw(workload: str, profile: str, name: str):
    return rows(REPO / f"{workload}-mux-tt" / "pi_runs_LAN" / profile / "results" / name)


def percentile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def stats(values):
    return {"mean": statistics.fmean(values), "median": statistics.median(values),
            "p95": percentile(values, 0.95)}


def num(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


VALUE = {"w1": ("samples.csv", "latency_ms"), "w2": ("transfers.csv", "completion_latency_ms"),
         "w3": ("keystrokes.csv", "latency_ms"), "w4": ("keystrokes.csv", "latency_ms")}


def recompute_latency(workload):
    name, column = VALUE[workload]
    groups = defaultdict(list)
    counts = defaultdict(int)
    for profile in PROFILES:
        for row in raw(workload, profile, name):
            counts[(profile, row["protocol"], row["scenario"])] += 1
            if workload == "w2" and row["status"] != "completed":
                continue
            value = num(row[column])
            if value is not None:
                groups[(profile, row["protocol"], row["scenario"])].append(value)
    return groups, counts


def figure_table(path):
    table = {}
    for row in rows(path):
        table[(row["profile"], row["protocol"], row["scenario"], row["stat"])] = row
    return table


# 1. Số trên hình (CSV đi kèm) khớp phép tính lại từ dữ liệu thô.
def check_latency_against_raw():
    for workload in VALUE:
        groups, _ = recompute_latency(workload)
        table = figure_table(FIG / f"{workload}-fig" / f"{workload}_latency_stats.csv")
        check(len(table) == 3 * len(groups),
              f"{workload}: CSV có {len(table)} dòng, cần {3 * len(groups)}")
        for key, values in groups.items():
            for stat, value in stats(values).items():
                row = table.get(key + (stat,))
                check(row is not None, f"{workload} thiếu {key} {stat}")
                if row:
                    check(abs(float(row["value"]) - value) <= TOL,
                          f"{workload} {key} {stat}: hình {row['value']} ≠ thô {value:.4f}")
                    check(int(row["n"]) == len(values),
                          f"{workload} {key}: n {row['n']} ≠ {len(values)}")


# 2. Phép tính lại khớp bảng tổng hợp mà harness ghi lúc đo (theo editor với W3/W4).
SUMMARY_COLUMNS = {"w1": ("mean_ms", "median_ms", "p95_ms"),
                   "w2": ("completion_mean_ms", "completion_median_ms", "completion_p95_ms"),
                   "w3": ("mean_ms", "median_ms", "p95_ms"),
                   "w4": ("mean_ms", "median_ms", "p95_ms")}


def check_against_harness_summary():
    for workload, columns in SUMMARY_COLUMNS.items():
        name, column = VALUE[workload]
        for profile in PROFILES:
            by_editor = defaultdict(list)
            for row in raw(workload, profile, name):
                if workload == "w2" and row["status"] != "completed":
                    continue
                value = num(row[column])
                if value is not None:
                    by_editor[(row["protocol"], row["scenario"], row.get("editor", ""))].append(value)
            for summary in raw(workload, profile, "scenario_summary.csv"):
                key = (summary["protocol"], summary["scenario"], summary.get("editor", ""))
                computed = stats(by_editor[key])
                for stat, col in zip(("mean", "median", "p95"), columns):
                    check(abs(computed[stat] - float(summary[col])) <= SUMMARY_TOL,
                          f"{workload} {profile} {key} {stat}: tính lại {computed[stat]:.4f} "
                          f"≠ harness {summary[col]}")


# 3. Tỉ lệ hoàn thành khớp harness (gộp editor theo trọng số số phím).
COMPLETION = {"w1": ("completed_commands", "expected_commands"),
              "w2": ("completed_transfers", "expected_transfers"),
              "w3": ("completed_keystrokes", "expected_keystrokes"),
              "w4": ("completed_keystrokes", "expected_keystrokes")}


def check_completion():
    for workload, (done, expected) in COMPLETION.items():
        table = {(r["profile"], r["protocol"], r["scenario"]): r
                 for r in rows(FIG / f"{workload}-fig" / f"{workload}_completion.csv")}
        for profile in PROFILES:
            totals = defaultdict(lambda: [0, 0])
            for summary in raw(workload, profile, "scenario_summary.csv"):
                key = (profile, summary["protocol"], summary["scenario"])
                totals[key][0] += int(float(summary[done]))
                totals[key][1] += int(float(summary[expected]))
            for key, (d, e) in totals.items():
                row = table.get(key)
                check(row is not None, f"{workload} thiếu hoàn thành {key}")
                if row:
                    check(abs(float(row["completion_pct"]) - 100 * d / e) <= TOL,
                          f"{workload} {key}: hoàn thành {row['completion_pct']} ≠ harness "
                          f"{100 * d / e:.4f}")
                    check(int(row["units"]) == e, f"{workload} {key}: units {row['units']} ≠ {e}")


# 4. Phân rã trạng thái cộng lại đúng 100 % và khớp số đếm thô.
def check_breakdown():
    for workload in VALUE:
        name, _ = VALUE[workload]
        for row in rows(FIG / f"{workload}-fig" / f"{workload}_completion.csv"):
            parts = sum(float(row[c]) for c in ("completed_pct", "stalled_pct", "partial_pct",
                                                "timeout_pct", "other_pct"))
            check(abs(parts - 100) <= 0.03, f"{workload} {row['profile']} {row['protocol']} "
                  f"{row['scenario']}: phân rã cộng {parts}")
        for profile in PROFILES:
            counts = defaultdict(lambda: defaultdict(int))
            for unit in raw(workload, profile, name):
                counts[(unit["protocol"], unit["scenario"])][unit["status"]] += 1
            table = {(r["protocol"], r["scenario"]): r
                     for r in rows(FIG / f"{workload}-fig" / f"{workload}_completion.csv")
                     if r["profile"] == profile}
            for key, by_status in counts.items():
                total = sum(by_status.values())
                for status, column in (("completed", "completed_pct"), ("stall", "stalled_pct"),
                                       ("timeout", "timeout_pct"), ("partial", "partial_pct")):
                    expected = 100 * by_status.get(status, 0) / total
                    check(abs(float(table[key][column]) - expected) <= TOL,
                          f"{workload} {profile} {key} {column}: {table[key][column]} ≠ {expected:.4f}")


# 5. Độ đầy đủ: W1/W2 khớp harness, W4 khớp tệp lưu ra trong trials/streams, Mosh W1 là N/A.
def check_completeness():
    for workload in ("w1", "w2"):
        table = {(r["profile"], r["protocol"], r["scenario"]): r
                 for r in rows(FIG / f"{workload}-fig" / f"{workload}_completion.csv")}
        for profile in PROFILES:
            for summary in raw(workload, profile, "scenario_summary.csv"):
                key = (profile, summary["protocol"], summary["scenario"])
                mine = table[key]["completeness_pct"]
                if workload == "w1" and summary["protocol"] == "mosh":
                    check(mine == "", f"w1 {key}: Mosh phải là N/A, đang là {mine!r}")
                    continue
                check(abs(float(mine) - float(summary["output_completeness_pct"])) <= TOL,
                      f"{workload} {key}: đầy đủ {mine} ≠ harness {summary['output_completeness_pct']}")
    table = {(r["profile"], r["protocol"], r["scenario"]): r
             for r in rows(FIG / "w4-fig" / "w4_completion.csv")}
    for profile in PROFILES:
        tally = defaultdict(lambda: [0, 0])
        for stream in raw("w4", profile, "streams.csv"):
            if stream["stream_role"] != "interactive_0":
                continue
            key = (profile, stream["protocol"], stream["scenario"])
            tally[key][0] += int(float(stream["output_completeness_pct"]) == 100.0)
            tally[key][1] += 1
        for key, (ok, total) in tally.items():
            check(abs(float(table[key]["completeness_pct"]) - 100 * ok / total) <= TOL,
                  f"w4 {key}: đầy đủ {table[key]['completeness_pct']} ≠ {100 * ok / total:.4f}")
    for row in rows(FIG / "w3-fig" / "w3_completion.csv"):
        check(row["completeness_pct"] == "", "w3 không kiểm nội dung nên phải là N/A")


# 6. Thời gian dựng phiên khớp trials.csv và harness.
def check_setup():
    for workload in VALUE:
        table = figure_table(FIG / f"{workload}-fig" / f"{workload}_setup_stats.csv")
        for profile in PROFILES:
            groups = defaultdict(list)
            by_editor = defaultdict(list)
            for trial in raw(workload, profile, "trials.csv"):
                value = num(trial["setup_ms"])
                if value is not None:
                    groups[(profile, trial["protocol"], trial["scenario"])].append(value)
                    by_editor[(trial["protocol"], trial["scenario"], trial.get("editor", ""))].append(value)
            for key, values in groups.items():
                for stat, value in stats(values).items():
                    check(abs(float(table[key + (stat,)]["value"]) - value) <= TOL,
                          f"{workload} setup {key} {stat}")
            for summary in raw(workload, profile, "scenario_summary.csv"):
                key = (summary["protocol"], summary["scenario"], summary.get("editor", ""))
                computed = stats(by_editor[key])
                for stat in ("mean", "median", "p95"):
                    check(abs(computed[stat] - float(summary[f"setup_{stat}_ms"])) <= SUMMARY_TOL,
                          f"{workload} setup harness {profile} {key} {stat}")


# 7. Độ thay đổi tương đối khớp phép tính lại từ thô.
def check_relative():
    for workload in VALUE:
        groups, _ = recompute_latency(workload)
        for row in rows(FIG / f"{workload}-fig" / f"{workload}_ssh3_vs_ssh.csv"):
            a = stats(groups[(row["profile"], "ssh3", row["scenario"])])[row["stat"]]
            b = stats(groups[(row["profile"], "ssh", row["scenario"])])[row["stat"]]
            check(abs(float(row["change_pct"]) - 100 * (a - b) / b) <= TOL,
                  f"{workload} {row['profile']} {row['scenario']} {row['stat']}: "
                  f"{row['change_pct']} ≠ {100 * (a - b) / b:.4f}")


# 8. Khoảng tin cậy chứa điểm ước lượng; mọi số thực đúng hai chữ số.
def check_ci_and_rounding():
    for path in sorted(FIG.glob("**/*.csv")):
        for row in rows(path):
            if {"value", "ci_low", "ci_high"} <= row.keys() and row["ci_low"]:
                v, lo, hi = float(row["value"]), float(row["ci_low"]), float(row["ci_high"])
                check(lo - TOL <= v <= hi + TOL, f"{path.name}: CI [{lo}, {hi}] không chứa {v}")
            for column, text in row.items():
                if text and "." in text and num(text) is not None:
                    check(len(text.split(".")[1]) == 2, f"{path.name} {column}={text} không đủ 2 chữ số")


# 9. CSV của thư mục paper là đúng các số của thư mục workload.
def check_paper_consistency():
    for workload in ("w1", "w3", "w4"):
        source = figure_table(FIG / f"{workload}-fig" / f"{workload}_latency_stats.csv")
        tag = workload.upper()
        for row in rows(FIG / "paper" / "supplementary" / "fig_latency_heatmap.csv"):
            if row["workload"] == tag:
                key = (row["profile"], row["protocol"], row["scenario"], row["stat"])
                check(row["value"] == source[key]["value"], f"paper heatmap {key}")
    source = figure_table(FIG / "w2-fig" / "w2_latency_stats.csv")
    for row in rows(FIG / "paper" / "supplementary" / "fig_w2_completion.csv"):
        key = (row["profile"], row["protocol"], row["scenario"], row["stat"])
        check(row["value"] == source[key]["value"], f"paper W2 {key}")
    for row in rows(FIG / "paper" / "supplementary" / "fig_ssh3_vs_ssh_stats.csv"):
        source = {(r["profile"], r["scenario"], r["stat"]): r
                  for r in rows(FIG / f"{row['workload'].lower()}-fig" /
                                f"{row['workload'].lower()}_ssh3_vs_ssh.csv")}
        key = (row["profile"], row["scenario"], row["stat"])
        check(row["change_pct"] == source[key]["change_pct"], f"paper relative {key}")
    for row in rows(FIG / "paper" / "supplementary" / "fig_reliability_heatmap.csv"):
        source = {(r["profile"], r["protocol"], r["scenario"]): r
                  for r in rows(FIG / f"{row['workload'].lower()}-fig" /
                                f"{row['workload'].lower()}_completion.csv")}
        key = (row["profile"], row["protocol"], row["scenario"])
        check(row["completion_pct"] == source[key]["completion_pct"] and
              row["completeness_pct"] == source[key]["completeness_pct"], f"paper reliability {key}")


# 10. Đủ tệp, mỗi hình có cả PDF và PNG, PDF nhúng font TrueType (Type 42).
def check_files():
    pdfs = sorted(FIG.glob("**/*.pdf"))
    check(len(pdfs) > 0, "không có PDF nào")
    for pdf in pdfs:
        check(pdf.with_suffix(".png").exists(), f"{pdf.name} thiếu PNG")
        content = pdf.read_bytes()
        check(content.startswith(b"%PDF") and len(content) > 5000, f"{pdf.name} hỏng")
        check(b"/Type3" not in content, f"{pdf.name} có font Type 3")
        check(b"/FontFile2" in content, f"{pdf.name} không nhúng font")


# 11. Bộ hình chính của paper: số khớp thư mục workload và phép tính lại từ thô.
def check_paper_main():
    main = FIG / "paper"
    for number, workload in enumerate(("w1", "w2", "w3", "w4"), start=1):
        source = figure_table(FIG / f"{workload}-fig" / f"{workload}_latency_stats.csv")
        mean_rows = rows(main / f"fig{number}_{workload}_latency_mean.csv")
        check(len(mean_rows) == sum(1 for k in source if k[3] == "mean"),
              f"fig{number}: số dòng mean không khớp")
        for row in mean_rows:
            key = (row["profile"], row["protocol"], row["scenario"], "mean")
            check(row["value"] == source[key]["value"], f"fig{number} {key}")

    columns = {"w1": ("samples.csv", "latency_ms", "stream_index"),
               "w2": ("transfers.csv", "completion_latency_ms", "stream_index"),
               "w3": ("keystrokes.csv", "latency_ms", "stream_role")}
    table = {(r["workload"], r["profile"], r["protocol"], r["scenario"], r["stat"]): r
             for r in rows(main / "fig5_per_stream_mean_4streams.csv")}
    for workload, (name, column, stream_col) in columns.items():
        for profile in PROFILES:
            groups = defaultdict(list)
            for unit in raw(workload, profile, name):
                if unit["stream_count"] != "4":
                    continue
                value = num(unit[column])
                index = unit[stream_col].rsplit("_", 1)[-1]
                if value is not None:
                    groups[(unit["protocol"], f"stream{index}")].append(value)
            check(len(groups) == 8, f"fig5 {workload} {profile}: {len(groups)} nhóm, cần 8")
            for (protocol, stream), values in groups.items():
                check(len(values) == (1000 if workload == "w3" else 500),
                      f"fig5 {workload} {profile} {protocol} {stream}: {len(values)} mẫu")
                for stat, value in stats(values).items():
                    row = table.get((workload.upper(), profile, protocol, stream, stat))
                    check(row is not None and abs(float(row["value"]) - value) <= TOL,
                          f"fig5 {workload} {profile} {protocol} {stream} {stat}")

    for row in rows(main / "fig6_p95_vs_streams.csv"):
        source = figure_table(FIG / f"{row['workload'].lower()}-fig" /
                              f"{row['workload'].lower()}_latency_stats.csv")
        key = (row["profile"], row["protocol"], row["scenario"], "p95")
        check(row["stat"] == "p95" and row["value"] == source[key]["value"], f"fig6 {key}")

    source = {(r["profile"], r["protocol"], r["scenario"]): r
              for r in rows(FIG / "w4-fig" / "w4_completion.csv")}
    for row in rows(main / "fig7_w4_completion_breakdown.csv"):
        key = (row["profile"], row["protocol"], row["scenario"])
        check(row == source[key], f"fig7 {key}")


# 12. Tải nền W4: khớp thô và khớp background_summary của harness.
def check_background():
    table = figure_table(FIG / "w4-fig" / "w4_background_stats.csv")
    for profile in PROFILES:
        groups, by_editor = defaultdict(list), defaultdict(list)
        for unit in raw("w4", profile, "background.csv"):
            value = num(unit["completion_latency_ms"])
            if value is None:
                continue
            role = unit["stream_role"].replace("_0", "")
            groups[(profile, unit["protocol"], f"{unit['scenario']}/{role}")].append(value)
            by_editor[(unit["protocol"], unit["editor"], unit["scenario"],
                       unit["stream_role"])].append(value)
        for key, values in groups.items():
            for stat, value in stats(values).items():
                check(abs(float(table[key + (stat,)]["value"]) - value) <= TOL,
                      f"background {key} {stat}")
        for summary in raw("w4", profile, "background_summary.csv"):
            key = (summary["protocol"], summary["editor"], summary["scenario"],
                   summary["stream_role"])
            computed = stats(by_editor[key])
            for stat in ("mean", "median", "p95"):
                check(abs(computed[stat] - float(summary[f"{stat}_ms"])) <= SUMMARY_TOL,
                      f"background harness {profile} {key} {stat}: {computed[stat]:.4f} "
                      f"≠ {summary[f'{stat}_ms']}")
    main = rows(FIG / "paper" / "fig8_w4_background_mean.csv")
    for row in main:
        key = (row["profile"], row["protocol"], row["scenario"], "mean")
        check(row["value"] == table[key]["value"], f"fig8 {key}")


# 13. Burst W2 (pi_runs_reno/{4,8,16}kb/high): thô, harness và các hình paper.
def check_burst():
    root = REPO / "w2-mux-tt" / "pi_runs_reno"
    folder = FIG / "w2-fig" / "burst"
    stats_table = {(r["burst"], r["protocol"], r["scenario"], r["stat"]): r
                   for r in rows(folder / "w2_burst_completion_stats.csv")}
    events = {(r["burst"], r["protocol"], r["scenario"]): r
              for r in rows(folder / "w2_burst_loss_events.csv")}
    change = {(r["burst"], r["scenario"], r["stat"]): r
              for r in rows(folder / "w2_burst_ssh3_vs_ssh.csv")}
    check(len(stats_table) == 3 * 7 * 3, f"burst stats: {len(stats_table)} dòng, cần 63")
    for burst in ("4kb", "8kb", "16kb"):
        results = root / burst / "high" / "results"
        groups = defaultdict(list)
        for unit in rows(results / "transfers.csv"):
            if unit["status"] != "completed":
                continue
            value = num(unit["completion_latency_ms"])
            if value is not None:
                groups[(unit["protocol"], unit["scenario"])].append(value)
        for (protocol, scenario), values in groups.items():
            for stat, value in stats(values).items():
                row = stats_table.get((burst, protocol, scenario, stat))
                check(row is not None and abs(float(row["value"]) - value) <= TOL,
                      f"burst {burst} {protocol} {scenario} {stat}")
        for summary in rows(results / "scenario_summary.csv"):
            computed = stats(groups[(summary["protocol"], summary["scenario"])])
            for stat in ("mean", "median", "p95"):
                check(abs(computed[stat] - float(summary[f"completion_{stat}_ms"])) <= SUMMARY_TOL,
                      f"burst harness {burst} {summary['protocol']} {summary['scenario']} {stat}")
        for scenario in ("W2-S1", "W2-S2", "W2-S4"):
            a = stats(groups[("ssh3", scenario)])
            b = stats(groups[("ssh", scenario)])
            for stat in ("mean", "median", "p95"):
                expected = 100 * (a[stat] - b[stat]) / b[stat]
                check(abs(float(change[(burst, scenario, stat)]["change_pct"]) - expected) <= TOL,
                      f"burst change {burst} {scenario} {stat}")
        expected_transfers = {t["trial_id"]: int(t["expected_transfers"])
                              for t in rows(results / "trials.csv")}
        per_trial = defaultdict(list)
        for counter in rows(results / "network_counters.csv"):
            if counter["side"] == "server" and counter["counter"] == "tc.netem.dropped":
                per_trial[(counter["protocol"], counter["scenario"])].append(
                    float(counter["delta"]) / expected_transfers[counter["trial_id"]])
        for (protocol, scenario), values in per_trial.items():
            check(len(values) == 5, f"burst {burst} {protocol} {scenario}: {len(values)} trial")
            row = events[(burst, protocol, scenario)]
            check(abs(float(row["value"]) - statistics.fmean(values)) <= TOL,
                  f"burst loss {burst} {protocol} {scenario}: {row['value']}")
    for name, source in (("fig9_w2_burst_completion_mean", "w2_burst_completion_stats"),
                         ("fig10_w2_burst_loss_events", "w2_burst_loss_events"),
                         ("fig11_w2_burst_ssh3_vs_ssh", "w2_burst_ssh3_vs_ssh")):
        paper = rows(FIG / "paper" / f"{name}.csv")
        origin = rows(folder / f"{source}.csv")
        if name.startswith("fig9"):
            origin = [r for r in origin if r["stat"] == "mean"]
        check(paper == origin, f"{name} khác {source}")


# 14. Ba cặp thiết bị: thô, harness, và bản chép vào paper.
TESTBED_DIRS = {"pi-pi": ("pi_runs", ("low", "medium", "high")),
                "pi-pc-lan": ("pi_runs_LAN", ("low", "medium", "high")),
                "pi-aws": ("pi_runs_server", ("real",))}


def testbed_results(workload, folder, condition):
    base = REPO / f"{workload}-mux-tt" / folder
    if condition != "real":
        return base / condition / "results"
    for candidate in (base / "artifacts" / "results", base / "results"):
        if candidate.exists():
            return candidate
    raise FileNotFoundError(base)


def check_testbeds():
    folder = FIG / "testbeds"
    for number, workload in enumerate(("w1", "w2", "w3", "w4"), start=12):
        name, column = VALUE[workload]
        table = {(r["testbed"], r["condition"], r["protocol"], r["scenario"], r["stat"]): r
                 for r in rows(folder / f"{workload}_testbeds_latency_stats.csv")}
        expected_rows = 0
        for testbed, (directory, conditions) in TESTBED_DIRS.items():
            for condition in conditions:
                results = testbed_results(workload, directory, condition)
                groups, by_editor = defaultdict(list), defaultdict(list)
                for unit in rows(results / name):
                    if workload == "w2" and unit["status"] != "completed":
                        continue
                    value = num(unit[column])
                    if value is None:
                        continue
                    groups[(unit["protocol"], unit["scenario"])].append(value)
                    by_editor[(unit["protocol"], unit["scenario"], unit.get("editor", ""))].append(value)
                for (protocol, scenario), values in groups.items():
                    expected_rows += 3
                    for stat, value in stats(values).items():
                        row = table.get((testbed, condition, protocol, scenario, stat))
                        check(row is not None and abs(float(row["value"]) - value) <= TOL
                              and int(row["n"]) == len(values),
                              f"testbed {workload} {testbed} {condition} {protocol} {scenario} {stat}")
                columns = SUMMARY_COLUMNS[workload]
                for summary in rows(results / "scenario_summary.csv"):
                    key = (summary["protocol"], summary["scenario"], summary.get("editor", ""))
                    computed = stats(by_editor[key])
                    for stat, col in zip(("mean", "median", "p95"), columns):
                        check(abs(computed[stat] - float(summary[col])) <= SUMMARY_TOL,
                              f"testbed harness {workload} {testbed} {condition} {key} {stat}: "
                              f"{computed[stat]:.4f} ≠ {summary[col]}")
        check(len(table) == expected_rows, f"testbed {workload}: {len(table)} ≠ {expected_rows}")
        paper = rows(FIG / "paper" / f"fig{number}_{workload}_testbeds_mean.csv")
        origin = [r for r in rows(folder / f"{workload}_testbeds_latency_stats.csv")
                  if r["stat"] == "mean"]
        check(paper == origin, f"fig{number} khác bảng testbeds")
    completion = {(r["workload"], r["testbed"], r["condition"], r["protocol"], r["scenario"]): r
                  for r in rows(folder / "testbeds_completion.csv")}
    done_cols = COMPLETION
    for workload, (done, expected) in done_cols.items():
        for testbed, (directory, conditions) in TESTBED_DIRS.items():
            for condition in conditions:
                totals = defaultdict(lambda: [0, 0])
                for summary in rows(testbed_results(workload, directory, condition) /
                                    "scenario_summary.csv"):
                    key = (summary["protocol"], summary["scenario"])
                    totals[key][0] += int(float(summary[done]))
                    totals[key][1] += int(float(summary[expected]))
                for (protocol, scenario), (d, e) in totals.items():
                    row = completion.get((workload.upper(), testbed, condition, protocol, scenario))
                    check(row is not None and abs(float(row["completion_pct"]) - 100 * d / e) <= TOL
                          and int(row["units"]) == e,
                          f"testbed completion {workload} {testbed} {condition} {protocol} {scenario}")


# 15. AI_Agent_terminal: tính lại từ calls/connections/agents/tệp gốc.
def check_agent():
    root = REPO / "AI_Agent_terminal" / "results-new-pc"
    out = FIG / "agent"
    native = {"w1": ("w1_streams.csv", "latency_ms"), "w2": ("w2_transfers.csv", "completion_latency_ms"),
              "w3": ("w3_keystrokes.csv", "latency_ms"), "w4": ("w4_keystrokes.csv", "latency_ms")}
    phases = {(r["workload"], r["profile"], r["protocol"], r["scenario"]): r
              for r in rows(out / "agent_tool_call_phases.csv")}
    sessions = {(r["workload"], r["profile"], r["protocol"], r["scenario"]): r
                for r in rows(out / "agent_session_breakdown.csv")}
    for workload in ("w1", "w2", "w3", "w4"):
        tool = figure_table(out / f"{workload}_agent_tool_call_stats.csv")
        nat = figure_table(out / f"{workload}_agent_native_stats.csv")
        check(len(tool) > 0 and len(nat) > 0, f"agent {workload}: bảng rỗng")
        for profile in PROFILES:
            base = root / profile / workload
            calls = [c for c in rows(base / "calls.csv")
                     if c["status"] == "completed" and c["rejected"] == "0"]
            groups = defaultdict(list)
            for c in calls:
                groups[(c["protocol"], c["scenario"])].append(float(c["t_tool_ms"]))
            for (protocol, scenario), values in groups.items():
                for stat, value in stats(values).items():
                    row = tool.get((profile, protocol, scenario, stat))
                    check(row is not None and abs(float(row["value"]) - value) <= TOL
                          and int(row["n"]) == len(values),
                          f"agent tool {workload} {profile} {protocol} {scenario} {stat}")
            conns = {(k["session_tag"], k["call_no"]): k for k in rows(base / "connections.csv")}
            sums = defaultdict(lambda: defaultdict(float))
            counts = defaultdict(int)
            for c in calls:
                key = (c["protocol"], c["scenario"])
                counts[key] += 1
                total = float(c["t_tool_ms"])
                k = conns.get((c["session_tag"], c["call_no"]))
                if k is None or num(k["work_ms"]) is None:
                    sums[key]["native"] += total
                    continue
                setup = num(k["setup_ms"])
                setup = setup if setup is not None else num(k["open_ms"])
                work, close = num(k["work_ms"]), num(k["close_ms"]) or 0.0
                sums[key]["setup"] += setup
                sums[key]["work"] += work
                sums[key]["close"] += close
                sums[key]["other"] += total - setup - work - close
            for key, n in counts.items():
                row = phases[(workload.upper(), profile) + key]
                check(int(row["calls"]) == n, f"agent phase n {workload} {profile} {key}")
                parts = 0.0
                for part in ("setup", "work", "close", "other", "native"):
                    mine = sums[key][part] / n
                    parts += float(row[part])
                    check(abs(float(row[part]) - mine) <= TOL,
                          f"agent phase {workload} {profile} {key} {part}: {row[part]} ≠ {mine:.4f}")
                check(abs(parts - float(row["total"])) <= 0.03,
                      f"agent phase sum {workload} {profile} {key}: {parts} ≠ {row['total']}")
            agents = defaultdict(list)
            for a in rows(base / "agents.csv"):
                agents[(a["protocol"], a["scenario"])].append(a)
            for key, group in agents.items():
                row = sessions[(workload.upper(), profile) + key]
                check(int(row["sessions"]) == len(group), f"agent sessions n {workload} {profile} {key}")
                for column, mine in (("total", "t_complete_ms"), ("api_ms", "api_ms"),
                                     ("tool_ms", "tool_ms"), ("other_ms", "other_ms")):
                    value = statistics.fmean(float(a[mine]) / 1000 for a in group)
                    check(abs(float(row[column]) - value) <= TOL,
                          f"agent session {workload} {profile} {key} {column}")
            name, column = native[workload]
            groups = defaultdict(list)
            for unit in rows(base / name):
                if workload == "w2" and unit["status"] != "completed":
                    continue
                value = num(unit[column])
                if value is not None:
                    groups[(unit["protocol"], unit["scenario"])].append(value)
            for (protocol, scenario), values in groups.items():
                for stat, value in stats(values).items():
                    row = nat.get((profile, protocol, scenario, stat))
                    check(row is not None and abs(float(row["value"]) - value) <= TOL,
                          f"agent native {workload} {profile} {protocol} {scenario} {stat}")
    completion = {(r["profile"], r["protocol"], r["scenario"]): r
                  for r in rows(out / "agent_w4_completion_breakdown.csv")}
    for profile in PROFILES:
        tally = defaultdict(lambda: defaultdict(int))
        for unit in rows(root / profile / "w4" / "w4_keystrokes.csv"):
            key = (unit["protocol"], unit["scenario"])
            tally[key]["n"] += 1
            tally[key][unit["status"]] += 1
            tally[key]["done"] += unit["completed"] == "1"
        for key, t in tally.items():
            row = completion[(profile,) + key]
            for column, value in (("completion_pct", t["done"]), ("completed_pct", t["completed"]),
                                  ("stalled_pct", t["stall"]), ("timeout_pct", t["timeout"])):
                check(abs(float(row[column]) - 100 * value / t["n"]) <= TOL,
                      f"agent w4 completion {profile} {key} {column}")
    for paper, source in (("fig17_agent_tool_call_phases", "agent_tool_call_phases"),
                          ("fig18_agent_session_breakdown", "agent_session_breakdown"),
                          ("fig20_agent_w4_completion", "agent_w4_completion_breakdown")):
        check(rows(FIG / "paper" / f"{paper}.csv") == rows(out / f"{source}.csv"), f"{paper} khác {source}")
    # Độ trễ theo từng stream (fig21) và tải nền W4 (fig22) tính lại từ tệp thô.
    per_stream = {"w1": ("w1_streams.csv", "latency_ms", "stream_index", "W1-S2", "W1-S4"),
                  "w2": ("w2_transfers.csv", "completion_latency_ms", "stream_index", "W2-S2", "W2-S4"),
                  "w3": ("w3_keystrokes.csv", "latency_ms", "stream_role", "W3-I2", "W3-I4")}
    fig21 = []
    for workload, (name, column, index_column, two, four) in per_stream.items():
        table = figure_table(out / f"{workload}_agent_per_stream_stats.csv")
        for profile in PROFILES:
            groups = defaultdict(list)
            for unit in rows(root / profile / workload / name):
                if unit["scenario"] not in (two, four):
                    continue
                if workload == "w2" and unit["status"] != "completed":
                    continue
                value = num(unit[column])
                if value is None:
                    continue
                index = "".join(ch for ch in unit[index_column] if ch.isdigit())
                width = "s2" if unit["scenario"] == two else "s4"
                groups[(unit["protocol"], f"{width}_{int(index)}")].append(value)
            for (protocol, scenario), values in groups.items():
                for stat, value in stats(values).items():
                    row = table.get((profile, protocol, scenario, stat))
                    check(row is not None and abs(float(row["value"]) - value) <= TOL,
                          f"agent per-stream {workload} {profile} {protocol} {scenario} {stat}")
        for r in rows(out / f"{workload}_agent_per_stream_stats.csv"):
            if r["stat"] == "mean" and r["scenario"].startswith("s4_"):
                fig21.append({**r, "workload": workload.upper()})
    for r in rows(out / "w4_agent_mix_streams_stats.csv"):
        if r["stat"] == "mean":
            fig21.append({**r, "workload": "W4"})
    check(rows(FIG / "paper" / "fig21_agent_per_stream_mean_4streams.csv") == fig21,
          "fig21 khác bảng per-stream gốc")
    background = figure_table(out / "agent_w4_background_stats.csv")
    for profile in PROFILES:
        groups = defaultdict(list)
        for unit in rows(root / profile / "w4" / "w4_background.csv"):
            value = num(unit["completion_latency_ms"])
            if unit["status"] == "completed" and value is not None:
                role = unit["stream_role"].replace("_0", "")
                groups[(unit["protocol"], f"{unit['scenario']}/{role}")].append(value)
        for (protocol, scenario), values in groups.items():
            for stat, value in stats(values).items():
                row = background.get((profile, protocol, scenario, stat))
                check(row is not None and abs(float(row["value"]) - value) <= TOL,
                      f"agent w4 background {profile} {protocol} {scenario} {stat}")
    check(rows(FIG / "paper" / "fig22_agent_w4_background_mean.csv") ==
          [r for r in rows(out / "agent_w4_background_stats.csv") if r["stat"] == "mean"],
          "fig22 khác bảng tải nền gốc")
    for paper, prefix in (("fig16_agent_tool_call_mean", "tool_call"), ("fig19_agent_native_mean", "native")):
        origin = []
        for workload in ("w1", "w2", "w3", "w4"):
            for r in rows(out / f"{workload}_agent_{prefix}_stats.csv"):
                if r["stat"] == "mean":
                    origin.append({**r, "workload": workload.upper()})
        check(rows(FIG / "paper" / f"{paper}.csv") == origin, f"{paper} khác bảng gốc")


# 16. Stream nhanh nhất / chậm nhất trong cùng vòng (fig23, fig24): tính lại từ tệp thô.
def check_fairness():
    sources = {
        "script": (lambda w, p: REPO / f"{w}-mux-tt" / "pi_runs_LAN" / p / "results",
                   {"w1": ("samples.csv", "latency_ms", "stream_index", ("trial_id", "sample_index")),
                    "w2": ("transfers.csv", "completion_latency_ms", "stream_index",
                           ("trial_id", "sample_index")),
                    "w3": ("keystrokes.csv", "latency_ms", "stream_role", ("trial_id", "char_index"))}),
        "agent": (lambda w, p: REPO / "AI_Agent_terminal" / "results-new-pc" / p / w,
                  {"w1": ("w1_streams.csv", "latency_ms", "stream_index", ("session_tag", "call_no")),
                   "w2": ("w2_transfers.csv", "completion_latency_ms", "stream_index",
                          ("session_tag", "call_no", "sample_index")),
                   "w3": ("w3_keystrokes.csv", "latency_ms", "stream_role",
                          ("session_tag", "call_no", "char_index"))}),
    }
    expected_streams = {"S2": 2, "S4": 4, "I2": 2, "I4": 4}
    for source, (folder, specs) in sources.items():
        for workload, (name, column, _stream, keys) in specs.items():
            table = {(r["profile"], r["protocol"], r["scenario"]): r
                     for r in rows(FIG / "fairness" / f"{workload}_{source}_stream_spread.csv")}
            for profile in PROFILES:
                groups = defaultdict(list)
                for unit in rows(folder(workload, profile) / name):
                    suffix = unit["scenario"].split("-")[-1]
                    if suffix not in expected_streams or unit["protocol"] not in ("ssh", "ssh3"):
                        continue
                    ok = (unit["completed"] == "1") if workload == "w3" else (unit["status"] == "completed")
                    value = num(unit[column]) if ok else None
                    key = (unit["protocol"], unit["scenario"]) + tuple(unit[k] for k in keys)
                    groups[key].append(value)
                per_cell = defaultdict(lambda: {"min": [], "max": [], "spread": []})
                for key, values in groups.items():
                    n = expected_streams[key[1].split("-")[-1]]
                    if len(values) != n or any(v is None for v in values):
                        continue
                    mean = sum(values) / n
                    cell = per_cell[key[:2]]
                    cell["min"].append(min(values))
                    cell["max"].append(max(values))
                    cell["spread"].append(100 * (max(values) - min(values)) / mean)
                for (protocol, scenario), cell in per_cell.items():
                    row = table.get((profile, protocol, scenario))
                    check(row is not None and int(row["rounds"]) == len(cell["min"]),
                          f"fairness rounds {source} {workload} {profile} {protocol} {scenario}")
                    if row is None:
                        continue
                    for column_name, mine in (("fastest_median_ms", statistics.median(cell["min"])),
                                              ("slowest_median_ms", statistics.median(cell["max"])),
                                              ("spread_mean_pct", statistics.fmean(cell["spread"]))):
                        check(abs(float(row[column_name]) - mine) <= TOL,
                              f"fairness {source} {workload} {profile} {protocol} {scenario} "
                              f"{column_name}: {row[column_name]} ≠ {mine:.4f}")
    for paper in ("fig23_fastest_slowest_stream_4streams", "fig24_stream_spread_4streams"):
        check(rows(FIG / "paper" / f"{paper}.csv") ==
              rows(FIG / "fairness" / "stream_spread_4streams.csv"), f"{paper} khác bảng fairness")


# 16. Heatmap ΔM mean theo cặp thiết bị: tính lại từ bảng testbeds (đã kiểm với thô ở mục 14).
def check_delta_testbeds():
    path = FIG / "paper" / "supplementary" / "fig_ssh3_vs_ssh.csv"
    table = rows(path)
    check(len(table) == 2 * 3 * 3 * 4 + 1 * 3 * 4, f"ΔM testbeds: {len(table)} dòng, cần 84")
    for workload in ("w1", "w2", "w3", "w4"):
        source = {(r["testbed"], r["condition"], r["protocol"], r["scenario"], r["stat"]): r
                  for r in rows(FIG / "testbeds" / f"{workload}_testbeds_latency_stats.csv")}
        for row in table:
            if row["workload"] != workload.upper():
                continue
            key = (row["testbed"], row["condition"])
            a = float(source[key + ("ssh3", row["scenario"], "mean")]["value"])
            b = float(source[key + ("ssh", row["scenario"], "mean")]["value"])
            check(abs(float(row["ssh3"]) - a) <= TOL and abs(float(row["ssh"]) - b) <= TOL,
                  f"ΔM testbeds đầu vào {row['testbed']} {row['condition']} {row['scenario']}")
            check(abs(float(row["change_pct"]) - 100 * (a - b) / b) <= 0.02,
                  f"ΔM testbeds {row['testbed']} {row['condition']} {row['scenario']}")
    lan = {(r["profile"], r["scenario"]): r for r in
           rows(FIG / "paper" / "supplementary" / "fig_ssh3_vs_ssh_stats.csv") if r["stat"] == "mean"}
    for row in table:
        if row["testbed"] == "pi-pc-lan":
            check(row["change_pct"] == lan[(row["condition"], row["scenario"])]["change_pct"],
                  f"ΔM panel (a) khác bản cũ {row['condition']} {row['scenario']}")


# 17. Ma trận độ trễ từng stream (fig25): tính lại từng ô từ dữ liệu thô.
def check_stream_matrix():
    table = {(r["workload"], r["protocol"], r["scenario"], r["stream"], r["testbed"], r["condition"]): r
             for r in rows(FIG / "paper" / "fig25_stream_latency_matrix.csv")}
    files = {"w1": ("samples.csv", "w1_streams.csv", "latency_ms", "stream_index"),
             "w2": ("transfers.csv", "w2_transfers.csv", "completion_latency_ms", "stream_index"),
             "w3": ("keystrokes.csv", "w3_keystrokes.csv", "latency_ms", "stream_role"),
             "w4": ("keystrokes.csv", "w4_keystrokes.csv", "latency_ms", "stream_role")}
    sources = [(t, d, c) for t, (d, conds) in TESTBED_DIRS.items() for c in conds]
    sources += [("agent", None, c) for c in PROFILES]
    filled = 0
    for workload, (name, agent_name, column, stream_col) in files.items():
        for testbed, directory, condition in sources:
            path = (REPO / "AI_Agent_terminal" / "results-new-pc" / condition / workload / agent_name
                    if testbed == "agent" else testbed_results(workload, directory, condition) / name)
            groups = defaultdict(list)
            for unit in rows(path):
                if workload == "w2" and unit["status"] != "completed":
                    continue
                value = num(unit[column])
                if value is None:
                    continue
                stream = str(int(unit[stream_col].rsplit("_", 1)[-1]) + 1)
                groups[(unit["protocol"], unit["scenario"], stream)].append(value)
            for (protocol, scenario, stream), values in groups.items():
                row = table.get((workload.upper(), protocol, scenario, stream, testbed, condition))
                check(row is not None, f"fig25 thiếu ô {workload} {protocol} {scenario} #{stream} {testbed} {condition}")
                if row is None:
                    continue
                filled += 1
                check(abs(float(row["mean_ms"]) - statistics.fmean(values)) <= TOL
                      and int(row["n"]) == len(values),
                      f"fig25 {workload} {protocol} {scenario} #{stream} {testbed} {condition}: "
                      f"{row['mean_ms']} ≠ {statistics.fmean(values):.4f}")
    # Ô † : agent W1-S1 = mean t_tool_ms của lời gọi đã chạy, không bị từ chối.
    for profile in PROFILES:
        groups = defaultdict(list)
        for c in rows(REPO / "AI_Agent_terminal" / "results-new-pc" / profile / "w1" / "calls.csv"):
            if c["scenario"] == "W1-S1" and c["status"] == "completed" and c["rejected"] == "0":
                groups[c["protocol"]].append(float(c["t_tool_ms"]))
        for protocol, values in groups.items():
            row = table.get(("W1", protocol, "W1-S1", "1", "agent", profile))
            check(row is not None and row["metric"] == "tool_call_ms"
                  and abs(float(row["mean_ms"]) - statistics.fmean(values)) <= TOL
                  and int(row["n"]) == len(values),
                  f"fig25 ô † {protocol} {profile}")
            filled += 1
    empty = [r for r in table.values() if r["mean_ms"] == ""]
    check(not empty, f"fig25 còn {len(empty)} ô trống")
    check(filled == len(table), f"fig25: {filled} ô đã kiểm ≠ {len(table)}")
    for r in table.values():
        expected = "tool_call_ms" if (r["testbed"], r["scenario"]) == ("agent", "W1-S1") else "native_latency_ms"
        check(r["metric"] == expected, f"fig25 metric sai {r['workload']} {r['scenario']} {r['testbed']}")


# 18. Ba stream của W4-MIX (hàng W4 của fig5 và fig21) và bốn hình agent fig26–fig29.
def mix_stream_groups(keystroke_path, background_path):
    groups = defaultdict(list)
    for unit in rows(keystroke_path):
        if unit["scenario"] == "W4-MIX" and num(unit["latency_ms"]) is not None:
            groups[(unit["protocol"], "interactive")].append(float(unit["latency_ms"]))
    for unit in rows(background_path):
        if unit["scenario"] == "W4-MIX" and unit["status"] == "completed" \
                and num(unit["completion_latency_ms"]) is not None:
            role = unit["stream_role"].replace("_0", "")
            groups[(unit["protocol"], role)].append(float(unit["completion_latency_ms"]))
    return groups


def check_w4_mix_and_agent_workloads():
    fig5 = {(r["profile"], r["protocol"], r["scenario"], r["stat"]): r
            for r in rows(FIG / "paper" / "fig5_per_stream_mean_4streams.csv") if r["workload"] == "W4"}
    agent_mix = figure_table(FIG / "agent" / "w4_agent_mix_streams_stats.csv")
    for profile in PROFILES:
        base = REPO / "w4-mux-tt" / "pi_runs_LAN" / profile / "results"
        groups = mix_stream_groups(base / "keystrokes.csv", base / "background.csv")
        check(len(groups) == 6, f"fig5 W4 {profile}: {len(groups)} nhóm, cần 6")
        for (protocol, stream), values in groups.items():
            for stat, value in stats(values).items():
                row = fig5.get((profile, protocol, stream, stat))
                check(row is not None and abs(float(row["value"]) - value) <= TOL,
                      f"fig5 W4 {profile} {protocol} {stream} {stat}")
        abase = REPO / "AI_Agent_terminal" / "results-new-pc" / profile / "w4"
        groups = mix_stream_groups(abase / "w4_keystrokes.csv", abase / "w4_background.csv")
        for (protocol, stream), values in groups.items():
            for stat, value in stats(values).items():
                row = agent_mix.get((profile, protocol, stream, stat))
                check(row is not None and abs(float(row["value"]) - value) <= TOL,
                      f"fig21 W4 {profile} {protocol} {stream} {stat}")
    for number, workload in enumerate(("w1", "w2", "w3", "w4"), start=26):
        paper = rows(FIG / "paper" / f"fig{number}_agent_{workload}_latency_mean.csv")
        origin = [r for r in rows(FIG / "agent" / f"{workload}_agent_native_stats.csv")
                  if r["stat"] == "mean"]
        check(len(paper) > 0 and paper == origin, f"fig{number} khác bảng native của agent")


def main() -> int:
    for step in (check_latency_against_raw, check_against_harness_summary, check_completion,
                 check_breakdown, check_completeness, check_setup, check_relative,
                 check_ci_and_rounding, check_paper_consistency, check_files,
                 check_paper_main, check_background, check_burst,
                 check_testbeds, check_agent, check_fairness, check_delta_testbeds,
                 check_stream_matrix, check_w4_mix_and_agent_workloads):
        before, failed = CHECKS, len(FAILURES)
        step()
        print(f"{step.__name__:32s} {CHECKS - before:6d} phép kiểm, "
              f"{len(FAILURES) - failed} lỗi")
    print(f"TỔNG: {CHECKS} phép kiểm, {len(FAILURES)} lỗi")
    for failure in FAILURES[:40]:
        print("  LỖI:", failure)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
