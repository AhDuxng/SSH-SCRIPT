#!/usr/bin/env python3
"""Tổng hợp kết quả E1–E5 thành các bảng CSV trong analysis/tables/.

    python3 analysis/summarize.py            # đọc results/, ghi analysis/tables/*.csv

Chỉ đọc dữ liệu; không sửa gì trong results/. qlog được phân tích bằng chính các hàm của
w2-mux-tt/tools/analyze_qlog_streams.py (import, không sửa) để số liệu cùng định nghĩa với
các bảng qlog đã có.
"""
from __future__ import annotations

import csv
import gzip
import importlib.util
import json
import re
import statistics
import struct
import sys
from collections import defaultdict
from pathlib import Path

SUPP = Path(__file__).resolve().parents[1]
REPO = SUPP.parent
RES = SUPP / "results"
OUT = SUPP / "analysis" / "tables"

_spec = importlib.util.spec_from_file_location(
    "aqs", REPO / "w2-mux-tt" / "tools" / "analyze_qlog_streams.py")
aqs = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(aqs)


def write(name: str, rows: list[dict]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / name
    if not rows:
        path.write_text("")
        return
    fields = list(dict.fromkeys(k for r in rows for k in r))
    with path.open("w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    print(f"  {path.relative_to(SUPP)}  ({len(rows)} dòng)")


def read_csv(path: Path) -> list[dict]:
    return list(csv.DictReader(path.open())) if path.exists() else []


def pct(values: list[float], q: float) -> float:
    s = sorted(values)
    if not s:
        return float("nan")
    k = (len(s) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def describe(values: list[float]) -> dict:
    if not values:
        return {"n": 0}
    return {
        "n": len(values),
        "mean_ms": round(statistics.mean(values), 2),
        "sd_ms": round(statistics.stdev(values), 2) if len(values) > 1 else "",
        "median_ms": round(statistics.median(values), 2),
        "p95_ms": round(pct(values, 0.95), 2),
        "p99_ms": round(pct(values, 0.99), 2),
        "max_ms": round(max(values), 2),
    }


# ---------------------------------------------------------------- nstat (mọi ô) -------
NSTAT_KEYS = [
    "TcpRetransSegs", "TcpOutSegs", "TcpExtTCPTimeouts", "TcpExtTCPLossProbes",
    "TcpExtTCPLossProbeRecovery", "TcpExtTCPSpuriousRTOs", "TcpExtTCPDSACKRecv",
    "TcpExtTCPDSACKOfoRecv", "TcpExtTCPSACKReorder", "TcpExtTCPTSReorder",
    "TcpExtTCPRenoReorder", "TcpExtTCPFastRetrans", "TcpExtTCPSlowStartRetrans",
    "TcpExtTCPLostRetransmit", "TcpExtTCPDSACKUndo", "TcpExtTCPLossUndo",
    "UdpInDatagrams", "UdpOutDatagrams",
]


def parse_snapshot(path: Path) -> dict:
    counters, section = {}, ""
    if not path.exists():
        return counters
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("## "):
            section = line
            continue
        if "nstat" in section:
            parts = line.split()
            if len(parts) >= 2 and parts[1].isdigit():
                counters[parts[0]] = int(parts[1])
    return counters


def cells() -> list[Path]:
    return sorted(p.parent for p in RES.glob("**/run_info.json"))


def nstat_deltas() -> list[dict]:
    rows = []
    for cell in cells():
        info = json.loads((cell / "run_info.json").read_text())
        for host in ("client", "server"):
            a = parse_snapshot(cell / "snapshots" / f"before_{host}.txt")
            b = parse_snapshot(cell / "snapshots" / f"after_{host}.txt")
            row = {"cell": info["cell"], "network": info["network"], "host": host}
            for k in NSTAT_KEYS:
                row[k] = b.get(k, 0) - a.get(k, 0) if k in a or k in b else ""
            rows.append(row)
    return rows


# ---------------------------------------------------------------- qlog ----------------
def qlog_rows(cell: Path) -> list[dict]:
    rows = []
    for side in ("server", "client"):
        qdir = cell / "qlog" / side
        if not qdir.exists():
            qdir = cell / side                 # bố cục của E0a: <ô>/{server,client}/
        for f in sorted(qdir.glob("*.sqlog")):
            events = aqs.read_events(f)
            direction = "packet_sent" if side == "server" else "packet_received"
            sched = aqs.stream_schedule(events, direction)
            rec = aqs.recovery(events)
            m = re.search(r"_(w\d-[a-z0-9]+)_r(\d+)_", f.name)
            rows.append({
                "cell": str(cell.relative_to(RES)), "side": side, "file": f.name,
                "scenario_from_label": m.group(1).upper() if m else "",
                "payload_streams": sched.get("payload_streams", ""),
                **{k: rec[k] for k in ("packets_lost", "lost_reordering_threshold",
                                       "lost_time_threshold", "spurious_retransmits",
                                       "spurious_pct_of_lost", "pto_expired",
                                       "cwnd_min", "cwnd_median", "cwnd_max")},
            })
    return rows


# ---------------------------------------------------------------- E1 ------------------
def e1() -> None:
    lat, cmp_rows, q = [], [], []
    for arm_dir in sorted((RES / "E1_loss_only_no_jitter").glob("*")):
        tr = [r for c in sorted(arm_dir.glob("latency_ssh_vs_ssh3*"))
              for r in read_csv(c / "results" / "transfers.csv")]
        groups = defaultdict(list)
        for r in tr:
            if r["status"] == "completed":
                groups[(r["scenario"], r["protocol"])].append(float(r["completion_latency_ms"]))
        for (sc, proto), vals in sorted(groups.items()):
            lat.append({"arm": arm_dir.name, "scenario": sc, "protocol": proto,
                        "attempted": sum(1 for r in tr if r["scenario"] == sc and r["protocol"] == proto),
                        **describe(vals)})
        for sc in sorted({k[0] for k in groups}):
            a, b = groups.get((sc, "ssh")), groups.get((sc, "ssh3"))
            if a and b:
                ma, mb = statistics.mean(a), statistics.mean(b)
                cmp_rows.append({"arm": arm_dir.name, "scenario": sc,
                                 "ssh_mean_ms": round(ma, 2), "ssh3_mean_ms": round(mb, 2),
                                 "ssh3_vs_ssh_pct": round(100 * (mb - ma) / ma, 1)})
        for qc in sorted(arm_dir.glob("qlog_ssh3*")):
            for r in qlog_rows(qc):
                q.append({"arm": arm_dir.name, **r})
    write("E1_latency_by_protocol.csv", lat)
    write("E1_ssh3_vs_ssh.csv", cmp_rows)
    write("E1_qlog_loss_recovery.csv", q)


# ---------------------------------------------------------------- E2 ------------------
SS_FIELDS = {
    "cwnd": r"\bcwnd:(\d+)", "ssthresh": r"\bssthresh:(\d+)", "rto": r"\brto:([\d.]+)",
    "backoff": r"\bbackoff:(\d+)", "reordering": r"\breordering:(\d+)",
    "reord_seen": r"\breord_seen:(\d+)", "dsack_dups": r"\bdsack_dups:(\d+)",
    "retrans_total": r"\bretrans:\d+/(\d+)", "lost": r"\blost:(\d+)",
    "bytes_acked": r"\bbytes_acked:(\d+)", "rtt": r"\brtt:([\d.]+)/",
}


def parse_ss(path: Path) -> dict[str, list[tuple[float, dict]]]:
    """Trả về {peer: [(t, fields)]} cho các kết nối tới cổng 22 của server."""
    conns: dict[str, list] = defaultdict(list)
    t = 0.0
    with gzip.open(path, "rt", errors="replace") as fh:
        for line in fh:
            if line.startswith("### "):
                t = float(line.split()[1])
                continue
            parts = line.split()
            # Lọc theo state nên ss bỏ cột State: Recv-Q Send-Q Local Peer ...
            if len(parts) < 4 or ":" not in parts[3]:
                continue
            peer = parts[3]
            fields = {}
            for k, rx in SS_FIELDS.items():
                m = re.search(rx, line)
                fields[k] = float(m.group(1)) if m else None
            conns[peer].append((t, fields))
    return conns


def rto_episodes(samples: list) -> list[tuple[float, float]]:
    """(thời điểm, giá trị rto ms) của mỗi sự kiện RTO suy ra từ chuỗi mẫu ss của một kết nối."""
    out, prev_bo, prev_cw = [], 0, None
    for t, s in samples:
        b, c = s["backoff"] or 0, s["cwnd"]
        if (b > 0 and prev_bo == 0) or (c == 1 and prev_cw not in (None, 1)):
            out.append((t, s["rto"] or 0))
        prev_bo, prev_cw = b, c
    return out


def e2() -> None:
    rows = []
    for cell in sorted(RES.glob("E2_ssh_tcp_info/*/*")):
        f = cell / "tcpinfo" / "ss_tin_server.txt.gz"
        if not f.exists():
            continue
        conns = measured_connections(cell)
        for peer, samples in conns.items():
            acked = max((s["bytes_acked"] or 0) for _, s in samples)
            ts = [t for t, _ in samples]
            gaps = [b - a for a, b in zip(ts, ts[1:])]
            col = lambda k: [s[k] for _, s in samples if s[k] is not None]
            cw, rto, bo = col("cwnd"), col("rto"), col("backoff")
            reord = col("reordering")
            # Một sự kiện RTO: backoff tăng từ 0, hoặc cwnd rơi về 1 từ giá trị > 1.
            rto_events, prev_bo, prev_cw = 0, 0, None
            for _, s in samples:
                b, c = s["backoff"] or 0, s["cwnd"]
                if (b > 0 and prev_bo == 0) or (c == 1 and prev_cw not in (None, 1)):
                    rto_events += 1
                prev_bo, prev_cw = b, c
            rows.append({
                "profile": cell.parent.name, "scenario": cell.name, "peer": peer,
                "samples": len(samples),
                "sample_gap_median_ms": round(1000 * statistics.median(gaps), 1) if gaps else "",
                "duration_s": round(ts[-1] - ts[0], 2),
                "bytes_acked": int(acked),
                "retrans_total_max": int(max(col("retrans_total"), default=0)),
                "lost_max": int(max(col("lost"), default=0)),
                "reordering_min": int(min(reord)) if reord else 3,
                "reordering_max": int(max(reord)) if reord else 3,
                "samples_reordering_gt3_pct": round(100 * sum(r > 3 for r in reord) / len(samples), 1),
                "reord_seen_max": int(max(col("reord_seen"), default=0)),
                "dsack_dups_max": int(max(col("dsack_dups"), default=0)),
                "cwnd_min": int(min(cw)) if cw else "",
                "cwnd_median": statistics.median(cw) if cw else "",
                "samples_cwnd_eq1_pct": round(100 * sum(c == 1 for c in cw) / len(cw), 1) if cw else "",
                "rto_events_inferred": rto_events,
                "backoff_max": int(max(bo, default=0)),
                "rto_median_ms": statistics.median(rto) if rto else "",
                "rto_max_ms": max(rto) if rto else "",
                "rtt_median_ms": statistics.median(col("rtt")) if col("rtt") else "",
            })
    write("E2_ssh_tcp_info_per_connection.csv", rows)
    agg = defaultdict(list)
    for r in rows:
        agg[(r["profile"], r["scenario"])].append(r)
    summary = []
    for (p, sc), rs in sorted(agg.items()):
        summary.append({
            "profile": p, "scenario": sc, "connections": len(rs),
            "reordering_max": max(r["reordering_max"] for r in rs),
            "conns_with_reordering_gt3": sum(r["reordering_max"] > 3 for r in rs),
            "dsack_dups_sum": sum(r["dsack_dups_max"] for r in rs),
            "retrans_sum": sum(r["retrans_total_max"] for r in rs),
            "rto_events_inferred_sum": sum(r["rto_events_inferred"] for r in rs),
            "conns_with_cwnd_eq1": sum(r["cwnd_min"] == 1 for r in rs if r["cwnd_min"] != ""),
            "backoff_max": max(r["backoff_max"] for r in rs),
        })
    write("E2_ssh_tcp_info_summary.csv", summary)


# ---------------------------------------------------------------- E3 ------------------
def parse_proc_stat(path: Path) -> list[tuple[float, dict]]:
    out, t, cur = [], None, {}
    for line in path.read_text().splitlines():
        if line.startswith("### "):
            if t is not None:
                out.append((t, cur))
            t, cur = float(line.split()[1]), {}
        elif line.startswith("cpu"):
            p = line.split()
            cur[p[0]] = [int(x) for x in p[1:9]]   # user nice system idle iowait irq softirq steal
    if t is not None:
        out.append((t, cur))
    return out


def e3() -> None:
    rows, summary = [], []
    for cell in sorted(RES.glob("E3_cpu_per_core_low/*/*")):
        for host in ("client", "server"):
            f = cell / "cpu" / f"proc_stat_{host}.txt"
            if not f.exists():
                continue
            snaps = parse_proc_stat(f)
            per_core = defaultdict(list)
            for (t0, a), (t1, b) in zip(snaps, snaps[1:]):
                for core in b:
                    if core not in a:
                        continue
                    d = [y - x for x, y in zip(a[core], b[core])]
                    tot = sum(d) or 1
                    per_core[core].append({
                        "busy": 100 * (tot - d[3] - d[4]) / tot, "user": 100 * (d[0] + d[1]) / tot,
                        "sys": 100 * d[2] / tot, "softirq": 100 * d[6] / tot, "irq": 100 * d[5] / tot,
                    })
            for core, iv in sorted(per_core.items(), key=lambda kv: (kv[0] != "cpu", kv[0])):
                busy = [x["busy"] for x in iv]
                rows.append({
                    "scenario": cell.parent.name, "protocol": cell.name, "host": host, "core": core,
                    "intervals_1s": len(iv),
                    "busy_mean_pct": round(statistics.mean(busy), 1),
                    "busy_p95_pct": round(pct(busy, 0.95), 1),
                    "busy_max_pct": round(max(busy), 1),
                    "user_mean_pct": round(statistics.mean(x["user"] for x in iv), 1),
                    "sys_mean_pct": round(statistics.mean(x["sys"] for x in iv), 1),
                    "softirq_mean_pct": round(statistics.mean(x["softirq"] for x in iv), 1),
                    "seconds_busy_ge95": sum(b >= 95 for b in busy),
                })
            cores = [r for r in rows if r["scenario"] == cell.parent.name and r["protocol"] == cell.name
                     and r["host"] == host and r["core"] != "cpu"]
            allc = [r for r in rows if r["scenario"] == cell.parent.name and r["protocol"] == cell.name
                    and r["host"] == host and r["core"] == "cpu"]
            if cores:
                top = max(cores, key=lambda r: r["busy_mean_pct"])
                summary.append({
                    "scenario": cell.parent.name, "protocol": cell.name, "host": host,
                    "cores": len(cores), "all_cores_busy_mean_pct": allc[0]["busy_mean_pct"] if allc else "",
                    "busiest_core": top["core"], "busiest_core_busy_mean_pct": top["busy_mean_pct"],
                    "any_core_busy_max_pct": max(r["busy_max_pct"] for r in cores),
                    "core_seconds_busy_ge95": sum(r["seconds_busy_ge95"] for r in cores),
                })
    write("E3_cpu_per_core.csv", rows)
    write("E3_cpu_saturation_summary.csv", summary)
    lat = []
    for cell in sorted(RES.glob("E3_cpu_per_core_low/*/*")):
        tr = [r for r in read_csv(cell / "results" / "transfers.csv") if r["status"] == "completed"]
        lat.append({"scenario": cell.parent.name, "protocol": cell.name,
                    **describe([float(r["completion_latency_ms"]) for r in tr])})
    write("E3_latency_reference.csv", lat)


# ---------------------------------------------------------------- E4 ------------------
def e4() -> None:
    rows, q = [], []
    deltas = {(r["cell"], r["host"]): r for r in nstat_deltas()}
    for cell in sorted(RES.glob("E4_tcp_timer_counters_high/*/*")):
        rel = str(cell.relative_to(RES))
        wl = cell.parent.name
        if wl.startswith("W1"):
            vals = [float(r["latency_ms"]) for r in read_csv(cell / "results" / "samples.csv")
                    if r["status"] == "completed"]
        else:
            vals = [float(r["latency_ms"]) for r in read_csv(cell / "results" / "keystrokes.csv")
                    if r["status"] == "completed"]
        lat = describe(vals)
        pto = ""
        if (cell / "qlog").exists():
            qr = qlog_rows(cell)
            q += [{"cell": rel, **r} for r in qr]
            pto = sum(r["pto_expired"] for r in qr if r["side"] == "server")
        for host in ("client", "server"):
            d = deltas.get((rel, host), {})
            rows.append({"workload": wl, "protocol": cell.name, "host": host,
                         "samples": lat.get("n", 0), "latency_mean_ms": lat.get("mean_ms", ""),
                         "latency_p99_ms": lat.get("p99_ms", ""),
                         **{k: d.get(k, "") for k in ("TcpExtTCPTimeouts", "TcpExtTCPLossProbes",
                                                       "TcpExtTCPLossProbeRecovery", "TcpRetransSegs",
                                                       "TcpExtTCPSpuriousRTOs", "TcpOutSegs")},
                         "qlog_pto_expired_server_side": pto if host == "server" else ""})
    write("E4_tcp_timer_counters.csv", rows)
    write("E4_qlog_loss_recovery.csv", q)


# ---------------------------------------------------------------- E5 ------------------
def read_pcap(path: Path):
    """Đọc pcap (Ethernet/IPv4/TCP, snaplen nhỏ). Trả về (t, src, sport, dst, dport, seq, payload_len, flags)."""
    data = path.read_bytes()
    magic = struct.unpack("<I", data[:4])[0]
    endian, nano = ("<", magic == 0xA1B23C4D) if magic in (0xA1B2C3D4, 0xA1B23C4D) else (">", False)
    off = 24
    while off + 16 <= len(data):
        ts, tfrac, incl, orig = struct.unpack(endian + "IIII", data[off:off + 16])
        pkt = data[off + 16: off + 16 + incl]
        off += 16 + incl
        if len(pkt) < 34 or pkt[12:14] != b"\x08\x00":
            continue
        ip = pkt[14:]
        ihl = (ip[0] & 0x0F) * 4
        total = struct.unpack("!H", ip[2:4])[0]
        if ip[9] != 6:
            continue
        tcp = ip[ihl:]
        sport, dport, seq = struct.unpack("!HHI", tcp[:8])
        doff = (tcp[12] >> 4) * 4
        payload = total - ihl - doff
        t = ts + tfrac / (1e9 if nano else 1e6)
        yield t, ".".join(map(str, ip[12:16])), sport, ".".join(map(str, ip[16:20])), dport, seq, payload, tcp[13]


def e5() -> None:
    rows, summary = [], []
    cells_ = sorted(RES.glob("E0c_pcap_echo_low/*/*")) + sorted(RES.glob("E5_pcap_editor_high/*/*"))
    for cell in cells_:
        f = cell / "pcap" / "client_ssh.pcap"
        if not f.exists():
            f = cell / "ssh_client.pcap"          # bố cục của E0c
        exp = cell.parts[len(RES.parts)]
        if not f.exists():
            continue
        # Kết nối chở phiên editor = kết nối có nhiều dữ liệu server->client nhất.
        per_conn = defaultdict(list)
        for p in read_pcap(f):
            t, src, sport, dst, dport, seq, plen, flags = p
            if sport == 22 and plen > 0:
                per_conn[dport].append((t, seq, plen))
        if not per_conn:
            continue
        port = max(per_conn, key=lambda k: sum(x[2] for x in per_conn[k]))
        segs = per_conn[port]
        seen, bursts, cur, last_t = set(), [], [], None
        for t, seq, plen in segs:
            retx = (seq, plen) in seen
            seen.add((seq, plen))
            if last_t is not None and t - last_t > 0.030:
                bursts.append(cur)
                cur = []
            cur.append((t, plen, retx))
            last_t = t
        if cur:
            bursts.append(cur)
        for i, b in enumerate(bursts):
            rows.append({"experiment": exp, "editor": cell.name, "burst": i, "segments": len(b),
                         "bytes": sum(x[1] for x in b), "retransmitted_segments": sum(x[2] for x in b),
                         "span_ms": round(1000 * (b[-1][0] - b[0][0]), 2),
                         "segment_sizes": " ".join(str(x[1]) for x in b)})
        keys = [r for r in read_csv(cell / "results" / "keystrokes.csv") if r["status"] == "completed"]
        lat = [float(r["latency_ms"]) for r in keys]
        nb = [r for r in rows if r["editor"] == cell.name and r["experiment"] == exp]
        summary.append({
            "experiment": exp, "editor": cell.name, "client_port": port, "server_data_segments": len(segs),
            "retransmitted_segments": sum(r["retransmitted_segments"] for r in nb),
            "echo_bursts": len(nb), "keystrokes_completed": len(keys),
            "segments_per_burst_mean": round(statistics.mean(r["segments"] for r in nb), 2),
            "bursts_with_2plus_segments_pct": round(100 * sum(r["segments"] >= 2 for r in nb) / len(nb), 1),
            "bytes_per_burst_median": statistics.median(r["bytes"] for r in nb),
            "bursts_with_retransmission": sum(r["retransmitted_segments"] > 0 for r in nb),
            **{f"key_latency_{k}": v for k, v in describe(lat).items()},
        })
    write("E5_echo_bursts.csv", rows)
    write("E5_echo_summary.csv", summary)


# ---------------------------------------------------------------- E4b -----------------
def measured_connections(cell: Path) -> dict[str, list]:
    """Các kết nối SSH được đo: chỉ kết nối từ IP client của ô, lấy N kết nối sống lâu nhất
    (N = số trial). Mỗi trial dùng một ControlMaster riêng, sống suốt trial; các phiên chuẩn bị
    của harness thì ngắn, còn phiên từ máy khác (vd. qua Tailscale) bị loại theo IP."""
    f = cell / "tcpinfo" / "ss_tin_server.txt.gz"
    if not f.exists():
        return {}
    conns = parse_ss(f)
    info = json.loads((cell / "run_info.json").read_text())
    n = info.get("trials_total") or 1
    client_ip = info.get("client", "").split()[-1]
    own = [k for k in conns if k.rsplit(":", 1)[0] == client_ip]
    ranked = sorted(own, key=lambda k: conns[k][-1][0] - conns[k][0][0], reverse=True)
    return {k: conns[k] for k in ranked[:n]}


def qlog_pto(path: Path) -> dict:
    expired, timers, lost = 0, [], 0
    for e in aqs.read_events(path):
        name, d = e.get("name"), e.get("data", {})
        if name == "recovery:loss_timer_updated" and d.get("timer_type") == "pto" \
                and d.get("packet_number_space") == "application_data":
            if d.get("event_type") == "expired":
                expired += 1
            elif d.get("event_type") == "set" and d.get("delta") is not None:
                timers.append(float(d["delta"]))
        elif name == "recovery:packet_lost":
            lost += 1
    return {"pto_expired": expired, "pto_timer_median_ms": round(statistics.median(timers), 1) if timers else "",
            "pto_timer_p90_ms": round(pct(timers, 0.9), 1) if timers else "", "packets_lost": lost}


def latency_values(cell: Path) -> list[float]:
    name = "samples.csv" if "W1" in cell.parent.name else "keystrokes.csv"
    return [float(r["latency_ms"]) for r in read_csv(cell / "results" / name) if r["status"] == "completed"]


def e4b() -> None:
    conn_rows, cmp_rows = [], []
    base = RES / "E4b_timer_recovery_per_socket_high"
    for sc_dir in sorted(base.glob("*")):
        sc = sc_dir.name
        ssh, q3 = sc_dir / "ssh", sc_dir / "ssh3_qlog"
        rto_vals, rto_n, conns = [], 0, measured_connections(ssh)
        for peer, samples in conns.items():
            ep = rto_episodes(samples)
            rto_n += len(ep)
            rto_vals += [v for _, v in ep]
            col = lambda k: [x[k] for _, x in samples if x[k] is not None]
            conn_rows.append({"scenario": sc, "peer": peer, "samples": len(samples),
                              "rto_events_inferred": len(ep),
                              "rto_at_event_median_ms": statistics.median([v for _, v in ep]) if ep else "",
                              "rto_median_ms": statistics.median(col("rto")) if col("rto") else "",
                              "retrans_total_max": int(max(col("retrans_total"), default=0)),
                              "cwnd_min": int(min(col("cwnd"))) if col("cwnd") else "",
                              "backoff_max": int(max(col("backoff"), default=0))})
        q_srv = [qlog_pto(f) for f in sorted((q3 / "qlog" / "server").glob("*.sqlog"))]
        q_cli = [qlog_pto(f) for f in sorted((q3 / "qlog" / "client").glob("*.sqlog"))]
        pto_t = [x["pto_timer_median_ms"] for x in q_srv + q_cli if x["pto_timer_median_ms"] != ""]
        ls, l3 = describe(latency_values(ssh)), describe(latency_values(q3))
        trials_ssh = len(conns) or 1
        trials_q = max(len(q_srv), 1)
        cmp_rows.append({
            "scenario": sc,
            "ssh_trials": len(conns), "ssh_rto_events_total": rto_n,
            "ssh_rto_events_per_trial": round(rto_n / trials_ssh, 1),
            "ssh_rto_timer_at_event_median_ms": statistics.median(rto_vals) if rto_vals else "",
            "ssh3_trials": len(q_srv),
            "ssh3_pto_expired_server": sum(x["pto_expired"] for x in q_srv),
            "ssh3_pto_expired_client": sum(x["pto_expired"] for x in q_cli),
            "ssh3_pto_expired_per_trial": round(sum(x["pto_expired"] for x in q_srv + q_cli) / trials_q, 1),
            "ssh3_pto_timer_median_ms": round(statistics.median(pto_t), 1) if pto_t else "",
            "ssh_latency_mean_ms": ls.get("mean_ms", ""), "ssh3_latency_mean_ms": l3.get("mean_ms", ""),
            "ssh_latency_p99_ms": ls.get("p99_ms", ""), "ssh3_latency_p99_ms": l3.get("p99_ms", ""),
            "ssh3_vs_ssh_mean_pct": round(100 * (l3["mean_ms"] - ls["mean_ms"]) / ls["mean_ms"], 1)
                                     if ls.get("n") and l3.get("n") else "",
            "note": "ssh3 chạy có qlog (chậm hơn bản không qlog một chút)",
        })
    write("E4b_ssh_rto_per_connection.csv", conn_rows)
    write("E4b_timer_comparison.csv", cmp_rows)


# ---------------------------------------------------------------- E5b -----------------
def clock_offset_ns(cell: Path) -> int | None:
    """realtime - monotonic của client, trung bình hai mốc trước/sau ô."""
    offs = []
    for tag in ("before", "after"):
        f = cell / "snapshots" / f"{tag}_client.txt"
        if f.exists():
            for line in f.read_text().splitlines():
                if line.startswith("## clock realtime_ns monotonic_ns"):
                    a, b = line.split()[-2:]
                    offs.append(int(a) - int(b))
    return int(statistics.mean(offs)) if offs else None


def e5b() -> None:
    rows, summary = [], []
    base = RES / "E4b_timer_recovery_per_socket_high"
    for sc_dir in sorted(base.glob("W3-*")):
        cell = sc_dir / "ssh"
        off = clock_offset_ns(cell)
        if off is None or not (cell / "pcap" / "client_ssh.pcap").exists():
            continue
        conns = measured_connections(cell)
        # chuỗi retrans tích luỹ (thời điểm, giá trị) cho từng kết nối được đo
        retrans = {peer: [(t, s["retrans_total"] or 0) for t, s in smp] for peer, smp in conns.items()}
        spans = {peer: (smp[0][0], smp[-1][0]) for peer, smp in conns.items()}
        # segment dữ liệu server->client trong pcap client, theo cổng client
        segs = defaultdict(list)
        for t, src, sport, dst, dport, seq, plen, flags in read_pcap(cell / "pcap" / "client_ssh.pcap"):
            if sport == 22 and plen > 0:
                segs[dport].append(t)
        for r in read_csv(cell / "results" / "keystrokes.csv"):
            if r["status"] != "completed" or not r["send_ns"] or not r["render_ns"]:
                continue
            t0 = (int(r["send_ns"]) + off) / 1e9
            t1 = (int(r["render_ns"]) + off) / 1e9
            peer = next((p for p, (a, b) in spans.items() if a - 1 <= t0 <= b + 1), None)
            port = int(peer.rsplit(":", 1)[1]) if peer else None
            seq_ = retrans.get(peer, [])
            before = max((v for t, v in seq_ if t <= t0), default=0)
            after = max((v for t, v in seq_ if t <= t1 + 0.04), default=before)
            n_seg = sum(t0 <= t <= t1 for t in segs.get(port, []))
            rows.append({"scenario": sc_dir.name, "editor": r["editor"], "trial": r["trial_tag"],
                         "stream": r["stream_role"], "latency_ms": float(r["latency_ms"]),
                         "echo_segments_in_window": n_seg,
                         "server_retrans_in_window": after - before, "matched_connection": bool(peer)})
    write("E5b_keystrokes_with_loss.csv", rows)
    groups = defaultdict(list)
    for r in rows:
        if r["matched_connection"]:
            groups[(r["scenario"], r["editor"])].append(r)
    for (sc, ed), rs in sorted(groups.items()):
        hit = [r for r in rs if r["server_retrans_in_window"] > 0]
        clean = [r for r in rs if r["server_retrans_in_window"] == 0]
        dh, dc = describe([r["latency_ms"] for r in hit]), describe([r["latency_ms"] for r in clean])
        summary.append({
            "scenario": sc, "editor": ed, "keystrokes": len(rs),
            "echo_segments_mean": round(statistics.mean(r["echo_segments_in_window"] for r in rs), 2),
            "keystrokes_2plus_segments_pct": round(100 * sum(r["echo_segments_in_window"] >= 2 for r in rs) / len(rs), 1),
            "keystrokes_hit_by_server_retrans": len(hit),
            "hit_pct": round(100 * len(hit) / len(rs), 1),
            "latency_mean_hit_ms": dh.get("mean_ms", ""), "latency_mean_clean_ms": dc.get("mean_ms", ""),
            "latency_p95_hit_ms": dh.get("p95_ms", ""), "latency_p95_clean_ms": dc.get("p95_ms", ""),
            "latency_mean_all_ms": round(statistics.mean(r["latency_ms"] for r in rs), 2),
        })
    write("E5b_echo_loss_by_editor.csv", summary)


# ---------------------------------------------------------------- E0a / E0b --------------
def e0a() -> None:
    """qlog W2 đầy đủ (08–11/10): mỗi trace một dòng, và tổng hợp theo kịch bản × profile."""
    rows, summary = [], []
    for sc_dir in sorted((RES / "E0a_qlog_W2_full").glob("W2-S*")):
        for prof in ("low", "medium", "high"):
            cell = sc_dir / prof
            if not cell.exists():
                continue
            rs = qlog_rows(cell)
            rows += [{"scenario": sc_dir.name, "profile": prof, **r} for r in rs]
            srv = [r for r in rs if r["side"] == "server"]
            lost = sum(r["packets_lost"] for r in srv)
            spur = sum(r["spurious_retransmits"] for r in srv)
            cw = [r["cwnd_median"] for r in srv if r["cwnd_median"] != ""]
            summary.append({"scenario": sc_dir.name, "profile": prof, "server_traces": len(srv),
                            "packets_lost": lost, "spurious": spur,
                            "spurious_pct": round(100 * spur / lost, 1) if lost else "",
                            "pto_expired": sum(r["pto_expired"] for r in srv),
                            "cwnd_median_of_traces": statistics.median(cw) if cw else ""})
    write("E0a_qlog_per_trace.csv", rows)
    write("E0a_qlog_summary.csv", summary)


def e0b() -> None:
    """CPU tổng (08/10): jiffies bận ở hai đầu và CPU tiến trình client, chia theo số lần truyền."""
    base = RES / "E0b_cpu_total_low" / "W2-S1"
    rows = []
    def busy(path, host):
        lines = path.read_text().splitlines()
        i = lines.index(f"[{host}]")
        v = [int(x) for x in lines[i + 1].split()[1:9]]
        return sum(v) - v[3] - v[4], sum(v)
    for proto in ("ssh", "ssh3"):
        b, a = base / f"cpu_{proto}_before.txt", base / f"cpu_{proto}_after.txt"
        if not (b.exists() and a.exists()):
            continue
        n = len([r for r in read_csv(base / proto / "transfers.csv") if r["status"] == "completed"])
        row = {"scenario": "W2-S1", "protocol": proto, "transfers": n}
        for host in ("client", "server"):
            (b1, t1), (b2, t2) = busy(b, host), busy(a, host)
            row[f"{host}_busy_jiffies"] = b2 - b1
            row[f"{host}_busy_pct_all_cores"] = round(100 * (b2 - b1) / (t2 - t1), 2)
            row[f"{host}_busy_ms_per_transfer"] = round(10 * (b2 - b1) / n, 2) if n else ""
        t = (base / f"time_client_{proto}.txt").read_text()
        user = float(re.search(r"User time \(seconds\): ([\d.]+)", t).group(1))
        sys_ = float(re.search(r"System time \(seconds\): ([\d.]+)", t).group(1))
        row["client_harness_cpu_s"] = round(user + sys_, 2)
        row["note"] = "jiffies 100 Hz, cộng mọi nhân của cả máy trong suốt ô (gồm warm-up và harness Python)"
        rows.append(row)
    write("E0b_cpu_total.csv", rows)


def main() -> int:
    print("Ghi bảng vào", OUT)
    write("ALL_nstat_deltas.csv", nstat_deltas())
    for fn in (e0a, e0b, e1, e2, e3, e4, e5, e4b, e5b):
        try:
            fn()
        except Exception as exc:          # một thí nghiệm lỗi không chặn các thí nghiệm khác
            print(f"  {fn.__name__}: LỖI {exc!r}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
