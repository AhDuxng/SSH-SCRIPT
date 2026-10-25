#!/usr/bin/env python3
"""Tổng hợp chiến dịch v2 thành bảng CSV trong analysis/tables/.

    python3 analysis/summarize_v2.py

Chỉ đọc results/; không sửa dữ liệu. Các hàm đọc ss/pcap/qlog//proc/stat dùng lại từ
supplementary_runs_2026-10/analysis/summarize.py (đã kiểm chứng ở v1).

Khoảng tin cậy 95% (cột *_ci_lo/*_ci_hi): bootstrap theo TRIAL (đơn vị lặp lại độc lập),
2000 lần, hạt giống cố định. Mỗi trial được tóm bằng trung bình các mẫu của nó; khoảng tin cậy
là của trung bình các trial. Với so sánh SSH3/SSH, trial của hai giao thức được lấy mẫu lại độc lập.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import random
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path

SUPP = Path(__file__).resolve().parents[1]
REPO = SUPP.parent
RES = SUPP / "results"
OUT = SUPP / "analysis" / "tables"

_spec = importlib.util.spec_from_file_location(
    "v1", REPO / "supplementary_runs_2026-10" / "analysis" / "summarize.py")
v1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(v1)
aqs = v1.aqs
B = 2000
rng = random.Random(20261019)


# ---------------------------------------------------------------- tiện ích ------------
def write(name: str, rows: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    if not rows:
        path.write_text("")
        print(f"  {name}: (trống)")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"  {name}  ({len(rows)} dòng)")


def read_csv(p: Path) -> list[dict]:
    return list(csv.DictReader(p.open())) if p.exists() else []


def r2(x):
    return round(x, 2) if isinstance(x, (int, float)) else x


def boot_mean(groups: list[list[float]]) -> tuple:
    """CI 95% của trung bình các trung-bình-trial."""
    means = [statistics.mean(g) for g in groups if g]
    if len(means) < 2:
        return ("", "")
    bs = sorted(statistics.mean(rng.choices(means, k=len(means))) for _ in range(B))
    return (bs[int(0.025 * B)], bs[int(0.975 * B) - 1])


def boot_diff_pct(a: list[list[float]], b: list[list[float]]) -> tuple:
    """CI 95% của 100*(mean(b)-mean(a))/mean(a), lấy lại trial của a và b độc lập."""
    ma = [statistics.mean(g) for g in a if g]
    mb = [statistics.mean(g) for g in b if g]
    if len(ma) < 2 or len(mb) < 2:
        return ("", "")
    bs = []
    for _ in range(B):
        x = statistics.mean(rng.choices(ma, k=len(ma)))
        y = statistics.mean(rng.choices(mb, k=len(mb)))
        bs.append(100 * (y - x) / x)
    bs.sort()
    return (bs[int(0.025 * B)], bs[int(0.975 * B) - 1])


def cells() -> list[tuple[Path, dict]]:
    out = []
    for f in sorted(RES.glob("path*/**/run_info.json")):
        info = json.loads(f.read_text())
        out.append((f.parent, info))
    return out


def env_of(info: dict) -> dict:
    return dict(e.split("=", 1) for e in info.get("env", []) if "=" in e)


def profile_label(info: dict) -> str:
    return "real_internet" if info.get("network") == "none" else info.get("network", "")


# ---------------------------------------------------------------- độ trễ --------------
def latency_samples(cell: Path, wl: str) -> list[dict]:
    """Mỗi mẫu: protocol, scenario, editor, trial, value, ok."""
    res = cell / "results"
    out = []
    if wl == "w2":
        for r in read_csv(res / "transfers.csv"):
            ok = r["status"] == "completed"
            out.append({"protocol": r["protocol"], "scenario": r["scenario"], "editor": "",
                        "trial": r["trial_tag"], "ok": ok,
                        "value": float(r["completion_latency_ms"]) if ok and r["completion_latency_ms"] else None})
    elif wl == "w1":
        for r in read_csv(res / "samples.csv"):
            ok = r["status"] == "completed"
            out.append({"protocol": r["protocol"], "scenario": r["scenario"], "editor": "",
                        "trial": r["trial_tag"], "ok": ok,
                        "value": float(r["latency_ms"]) if ok and r["latency_ms"] else None})
    else:  # w3, w4: độ trễ phím
        for r in read_csv(res / "keystrokes.csv"):
            ok = r["status"] == "completed"
            out.append({"protocol": r["protocol"], "scenario": r["scenario"], "editor": r.get("editor", ""),
                        "trial": r["trial_tag"], "ok": ok,
                        "value": float(r["latency_ms"]) if ok and r["latency_ms"] else None})
    return out


def latency_tables() -> None:
    rows, groups_by_key = [], {}
    for cell, info in cells():
        wl = info["workload"]
        qlog = info.get("qlog", 0)
        exp = info["cell"].split("/")[0]
        samples = latency_samples(cell, wl)
        if not samples:
            continue
        keyed = defaultdict(list)
        for s in samples:
            keyed[(s["protocol"], s["scenario"], s["editor"])].append(s)
            if s["editor"]:
                keyed[(s["protocol"], s["scenario"], "all")].append(s)
        for (proto, sc, ed), ss in sorted(keyed.items()):
            vals = [s["value"] for s in ss if s["value"] is not None]
            by_trial = defaultdict(list)
            for s in ss:
                if s["value"] is not None:
                    by_trial[s["trial"]].append(s["value"])
            lo, hi = boot_mean(list(by_trial.values()))
            row = {"path": info["path"], "experiment": exp, "profile": profile_label(info), "workload": wl.upper(),
                   "scenario": sc, "editor": ed, "protocol": proto, "qlog_on": qlog, "cell": info["cell"],
                   "trials": len(by_trial), "samples": len(ss),
                   "completed_pct": round(100 * sum(s["ok"] for s in ss) / len(ss), 2)}
            if vals:
                row.update({"mean_ms": r2(statistics.mean(vals)),
                            "mean_ci_lo": r2(lo), "mean_ci_hi": r2(hi),
                            "median_ms": r2(statistics.median(vals)),
                            "p95_ms": r2(v1.pct(vals, 0.95)), "p99_ms": r2(v1.pct(vals, 0.99))})
            rows.append(row)
            groups_by_key[(info["path"], exp, profile_label(info), wl, sc, ed, proto, qlog)] = list(by_trial.values())
    write("V2_latency.csv", rows)

    # SSH3 so với SSH trong CÙNG thí nghiệm, đường, profile, kịch bản, editor
    cmp_rows = []
    for (path, exp, prof, wl, sc, ed, proto, qlog), g in sorted(groups_by_key.items()):
        if proto != "ssh":
            continue
        cands = [(k, v) for k, v in groups_by_key.items()
                 if k[:6] == (path, exp, prof, wl, sc, ed) and k[6] == "ssh3"]
        if not cands:
            continue
        cands.sort(key=lambda kv: kv[0][7])          # ưu tiên SSH3 không qlog
        (k3, g3) = cands[0]
        a = [x for t in g for x in t]
        b = [x for t in g3 for x in t]
        lo, hi = boot_diff_pct(g, g3)
        cmp_rows.append({"path": path, "experiment": exp, "profile": prof, "workload": wl.upper(),
                         "scenario": sc, "editor": ed, "ssh3_qlog_on": k3[7],
                         "ssh_trials": len(g), "ssh3_trials": len(g3),
                         "ssh_mean_ms": r2(statistics.mean(a)), "ssh3_mean_ms": r2(statistics.mean(b)),
                         "ssh3_vs_ssh_pct": r2(100 * (statistics.mean(b) - statistics.mean(a)) / statistics.mean(a)),
                         "pct_ci_lo": r2(lo), "pct_ci_hi": r2(hi),
                         "ssh_p99_ms": r2(v1.pct(a, 0.99)), "ssh3_p99_ms": r2(v1.pct(b, 0.99))})
    write("V2_ssh3_vs_ssh.csv", cmp_rows)


# ---------------------------------------------------------------- hoàn tất trial ------
def completion_table() -> None:
    rows = []
    for cell, info in cells():
        tr = read_csv(cell / "results" / "trials.csv")
        cnt = defaultdict(lambda: defaultdict(int))
        for r in tr:
            cnt[(r["protocol"], r["scenario"], r.get("editor", ""))][r["status"]] += 1
        for (p, sc, ed), c in sorted(cnt.items()):
            tot = sum(c.values())
            rows.append({"path": info["path"], "cell": info["cell"], "profile": profile_label(info),
                         "workload": info["workload"].upper(), "protocol": p, "scenario": sc, "editor": ed,
                         "trials": tot, "completed": c.get("completed", 0),
                         "partial": c.get("partial", 0), "other": tot - c.get("completed", 0) - c.get("partial", 0),
                         "completed_pct": round(100 * c.get("completed", 0) / tot, 1)})
    write("V2_trial_completion.csv", rows)


# ---------------------------------------------------------------- qlog -----------------
def qlog_table() -> None:
    rows = []
    for cell, info in cells():
        if not info.get("qlog"):
            continue
        srv = sorted((cell / "qlog" / "server").glob("*.sqlog"))
        cli = sorted((cell / "qlog" / "client").glob("*.sqlog"))
        lost = spur = pto = 0
        cw, timers = [], []
        for f in srv:
            ev = aqs.read_events(f)
            rec = aqs.recovery(ev)
            lost += rec["packets_lost"]
            spur += rec["spurious_retransmits"]
            if rec["cwnd_median"] != "":
                cw.append(rec["cwnd_median"])
            q = v1.qlog_pto(f)
            pto += q["pto_expired"]
            if q["pto_timer_median_ms"] != "":
                timers.append(q["pto_timer_median_ms"])
        cli_pto = sum(v1.qlog_pto(f)["pto_expired"] for f in cli)
        n = info.get("trials_total") or 1
        rows.append({"path": info["path"], "cell": info["cell"], "profile": profile_label(info),
                     "workload": info["workload"].upper(), "scenarios": env_of(info).get("SCENARIOS", ""),
                     "trials": n, "server_traces": len(srv), "client_traces": len(cli),
                     "packets_lost_server": lost, "spurious": spur,
                     "spurious_pct": round(100 * spur / lost, 1) if lost else "",
                     "pto_expired_server": pto, "pto_expired_client": cli_pto,
                     "pto_expired_per_trial": round((pto + cli_pto) / n, 2),
                     "pto_timer_median_ms": r2(statistics.median(timers)) if timers else "",
                     "cwnd_median_bytes": statistics.median(cw) if cw else ""})
    write("V2_qlog_loss_recovery.csv", rows)


# ---------------------------------------------------------------- tcp_info SSH --------
def measured(cell: Path, info: dict) -> dict:
    f = cell / "tcpinfo" / "ss_tin_server.txt.gz"
    if not f.exists():
        return {}
    conns = v1.parse_ss(f)
    ip = info.get("client_seen_by_server") or info.get("client", "").split()[-1]
    own = [k for k in conns if k.rsplit(":", 1)[0] == ip]
    n = info.get("trials_total") or 1
    ranked = sorted(own, key=lambda k: conns[k][-1][0] - conns[k][0][0], reverse=True)
    return {k: conns[k] for k in ranked[:n]}


def tcpinfo_table() -> None:
    rows = []
    for cell, info in cells():
        if not info.get("tcpinfo_sampler"):
            continue
        conns = measured(cell, info)
        rto_n, rto_vals, reord, rseen, dsack, retr, cw1 = 0, [], [], 0, 0, 0, 0
        gaps = []
        for peer, smp in conns.items():
            ep = v1.rto_episodes(smp)
            rto_n += len(ep)
            rto_vals += [v for _, v in ep]
            col = lambda k: [x[k] for _, x in smp if x[k] is not None]
            reord.append(max(col("reordering"), default=3))
            rseen += int(max(col("reord_seen"), default=0))
            dsack += int(max(col("dsack_dups"), default=0))
            retr += int(max(col("retrans_total"), default=0))
            cw1 += min(col("cwnd"), default=99) == 1
            ts = [t for t, _ in smp]
            gaps += [b - a for a, b in zip(ts, ts[1:])]
        rows.append({"path": info["path"], "cell": info["cell"], "profile": profile_label(info),
                     "workload": info["workload"].upper(), "scenarios": env_of(info).get("SCENARIOS", ""),
                     "connections": len(conns), "expected_connections": info.get("trials_total"),
                     "sample_gap_median_ms": round(1000 * statistics.median(gaps), 1) if gaps else "",
                     "reordering_max": max(reord, default=""), "conns_reordering_gt3": sum(r > 3 for r in reord),
                     "reord_seen_sum": rseen, "dsack_dups_sum": dsack, "retrans_sum": retr,
                     "rto_events_inferred": rto_n,
                     "rto_events_per_conn": round(rto_n / len(conns), 2) if conns else "",
                     "rto_timer_at_event_median_ms": statistics.median(rto_vals) if rto_vals else "",
                     "conns_with_cwnd_eq1": cw1})
    write("V2_ssh_tcp_info.csv", rows)


# ---------------------------------------------------------------- CPU ------------------
def cpu_rows(cell: Path, base: dict) -> list[dict]:
    out = []
    for host in ("client", "server"):
        f = cell / "cpu" / f"proc_stat_{host}.txt"
        if not f.exists() or f.stat().st_size == 0:
            continue
        snaps = v1.parse_proc_stat(f)
        per = defaultdict(list)
        for (_, a), (_, b) in zip(snaps, snaps[1:]):
            for core in b:
                if core in a:
                    d = [y - x for x, y in zip(a[core], b[core])]
                    tot = sum(d) or 1
                    per[core].append(100 * (tot - d[3] - d[4]) / tot)
        cores = {k: v for k, v in per.items() if k != "cpu"}
        if not cores:
            continue
        top = max(cores, key=lambda k: statistics.mean(cores[k]))
        out.append({**base, "host": host, "cores": len(cores), "seconds": len(per.get("cpu", [])),
                    "all_cores_busy_mean_pct": round(statistics.mean(per["cpu"]), 1) if per.get("cpu") else "",
                    "busiest_core": top, "busiest_core_mean_pct": round(statistics.mean(cores[top]), 1),
                    "any_core_max_1s_pct": round(max(max(v) for v in cores.values()), 1),
                    "core_seconds_ge95pct": sum(sum(x >= 95 for x in v) for v in cores.values())})
    return out


def proc_cpu_delta(cell: Path, host: str, names: tuple) -> tuple:
    """CPU (giây) của các tiến trình theo tên, chênh lệch after-before, và thời lượng ô (giây)."""
    def parse(tag):
        f = cell / "snapshots" / f"{tag}_{host}.txt"
        if not f.exists():
            return {}, None
        procs, t, sec = {}, None, ""
        for line in f.read_text(errors="replace").splitlines():
            if line.startswith("## "):
                sec = line
                m = re.search(r"realtime_ns monotonic_ns (\d+)", line)
                if m:
                    t = int(m.group(1)) / 1e9
                continue
            if "processes" in sec:
                p = line.split()
                if len(p) >= 5 and p[2] in names:
                    procs[(p[0], p[2])] = float(p[3])
        return procs, t
    a, ta = parse("before")
    b, tb = parse("after")
    cpu = sum(v - a.get(k, 0.0) for k, v in b.items())
    dur = (tb - ta) if ta and tb else None
    return cpu, dur


def cpu_table() -> None:
    rows = []
    for cell, info in cells():
        if info.get("cpu_sampler"):
            rows += cpu_rows(cell, {"path": info["path"], "cell": info["cell"], "profile": profile_label(info),
                                    "workload": info["workload"].upper(),
                                    "protocols": env_of(info).get("PROTOCOLS", ""),
                                    "scenarios": env_of(info).get("SCENARIOS", "")})
    for f in sorted(RES.glob("path2_second_agent/AI_agent/*/*/run_info.json")):
        cell, info = f.parent, json.loads(f.read_text())
        # CPU theo tiến trình của LLM không dùng được: Ollama khởi động lại llama-server (PID đổi) trong
        # lúc chạy, nên hiệu giữa hai snapshot làm mất CPU của runner đã thoát. Dùng CPU toàn máy theo nhân.
        base = {"path": info["path"], "cell": info["cell"], "profile": info["network"],
                "workload": "AGENT-" + info["workload"].upper(), "protocols": "ssh;ssh3;mosh", "scenarios": "all",
                "note": "client = PC chạy agent + LLM (Ollama qwen2.5:3b); server = Pi"}
        rows += cpu_rows(cell, base)
    write("V2_cpu.csv", rows)


# ---------------------------------------------------------------- AI agent ------------
def agent_table() -> None:
    rows = []
    for f in sorted(RES.glob("path2_second_agent/AI_agent/*/*/agent/agents.csv")):
        prof = f.parents[2].name
        recs = read_csv(f)
        calls = read_csv(f.parent / "calls.csv")
        tool_by = defaultdict(list)
        for c in calls:
            if c.get("t_tool_ms"):
                tool_by[c.get("session_tag", "")].append(float(c["t_tool_ms"]))
        g = defaultdict(list)
        for r in recs:
            g[(r["workload"], r["protocol"], r["scenario"], r.get("editor", ""))].append(r)
        for (wl, p, sc, ed), rs in sorted(g.items()):
            tc = [float(r["t_complete_ms"]) for r in rs if r["status"] == "completed" and r["t_complete_ms"]]
            tools = [x for r in rs for x in tool_by.get(r["session_tag"], [])]
            lo, hi = boot_mean([[x] for x in tc])          # mỗi phiên là một trial
            rows.append({"profile": prof, "workload": wl, "protocol": p, "scenario": sc, "editor": ed,
                         "sessions": len(rs), "completed": sum(r["status"] == "completed" for r in rs),
                         "t_complete_mean_s": r2(statistics.mean(tc) / 1000) if tc else "",
                         "t_complete_ci_lo_s": r2(lo / 1000) if lo != "" else "",
                         "t_complete_ci_hi_s": r2(hi / 1000) if hi != "" else "",
                         "tool_calls": len(tools),
                         "t_tool_mean_ms": r2(statistics.mean(tools)) if tools else "",
                         "t_tool_p95_ms": r2(v1.pct(tools, 0.95)) if tools else "",
                         "api_ms_mean": r2(statistics.mean(float(r["api_ms"]) for r in rs if r["api_ms"])),
                         "rejected_calls": sum(int(r["rejected"] or 0) for r in rs),
                         "hallucinated_results": sum(int(r["hallucinated_results"] or 0) for r in rs)})
    write("V2_agent_sessions.csv", rows)


# ---------------------------------------------------------------- E5: echo Vim/Nano ----
def echo_table() -> None:
    rows = []
    for cell, info in cells():
        if not (info["workload"] == "w3" and info.get("pcap_client") and "E4_" in info["cell"]):
            continue
        off = v1.clock_offset_ns(cell)
        pc = cell / "pcap" / "client_ssh.pcap"
        if off is None or not pc.exists():
            continue
        conns = measured(cell, info)
        retrans = {p: [(t, s["retrans_total"] or 0) for t, s in smp] for p, smp in conns.items()}
        spans = {p: (smp[0][0], smp[-1][0]) for p, smp in conns.items()}
        segs = defaultdict(list)
        for t, src, sport, dst, dport, seq, plen, flags in v1.read_pcap(pc):
            if sport == 22 and plen > 0:
                segs[dport].append(t)
        g = defaultdict(list)
        for r in read_csv(cell / "results" / "keystrokes.csv"):
            if r["status"] != "completed" or not r["send_ns"] or not r["render_ns"]:
                continue
            t0, t1 = (int(r["send_ns"]) + off) / 1e9, (int(r["render_ns"]) + off) / 1e9
            peer = next((p for p, (a, b) in spans.items() if a - 1 <= t0 <= b + 1), None)
            if not peer:
                continue
            port = int(peer.rsplit(":", 1)[1])
            seq_ = retrans.get(peer, [])
            before = max((v for t, v in seq_ if t <= t0), default=0)
            after = max((v for t, v in seq_ if t <= t1 + 0.04), default=before)
            g[r["editor"]].append((float(r["latency_ms"]), sum(t0 <= t <= t1 for t in segs.get(port, [])),
                                   after - before > 0))
        for ed, ks in sorted(g.items()):
            hit = [k for k in ks if k[2]]
            clean = [k for k in ks if not k[2]]
            rows.append({"path": info["path"], "profile": profile_label(info),
                         "scenario": env_of(info).get("SCENARIOS", ""), "editor": ed, "keystrokes": len(ks),
                         "echo_segments_mean": r2(statistics.mean(k[1] for k in ks)),
                         "keystrokes_2plus_segments_pct": round(100 * sum(k[1] >= 2 for k in ks) / len(ks), 1),
                         "hit_by_server_retrans_pct": round(100 * len(hit) / len(ks), 1),
                         "latency_mean_hit_ms": r2(statistics.mean(k[0] for k in hit)) if hit else "",
                         "latency_mean_clean_ms": r2(statistics.mean(k[0] for k in clean)) if clean else "",
                         "latency_mean_all_ms": r2(statistics.mean(k[0] for k in ks))})
    write("V2_echo_vim_nano.csv", rows)


def main() -> int:
    print("Ghi bảng vào", OUT)
    for fn in (completion_table, latency_tables, qlog_table, tcpinfo_table, cpu_table, agent_table, echo_table):
        try:
            fn()
        except Exception as exc:
            import traceback
            traceback.print_exc()
            print(f"  {fn.__name__}: LỖI {exc!r}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
