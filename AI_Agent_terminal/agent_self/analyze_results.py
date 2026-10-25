#!/usr/bin/env python3
"""Bảng thống kê và hình cấp AGENT cho kết quả agent_self (W1–W4).

    python3 agent_self/analyze_results.py results-new-pc [--baseline results-old-pc]

`plot_streams.py` vẽ số liệu của primitive gốc theo từng stream; script này bổ sung phần
còn thiếu: thời gian một phiên agent tách thành LLM / tool / phần còn lại, thời gian một
tool call (nối → làm → ngắt) và từng pha của nó, độ tin cậy của agent, điều kiện mạng thực
tế (netem/tbf), CPU hai đầu và GPU. `--baseline` so với một bộ kết quả khác cùng ma trận
(vd. PC cũ chạy LLM trên CPU) để tách phần thay đổi do máy client khỏi phần do mạng.

Ra ở `<results>/analysis/`: `tables/*.csv`, `figures/*.png|pdf`, `summary.md`.
Trung vị kèm khoảng tin cậy 95 % bootstrap cho tỷ số SSH3/SSH và Mosh/SSH.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
REPO_DIR = HERE.parents[1]
sys.path.insert(0, str(REPO_DIR))

from harness.plotting import PROTOCOL_STYLE, save_figure, use_paper_style  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

PROFILES = ("low", "medium", "high")
WORKLOADS = ("w1", "w2", "w3", "w4")
PROTOCOLS = ("ssh", "ssh3", "mosh")
SCENARIO_ORDER = ["W1-S1", "W1-S2", "W1-S4", "W2-S1", "W2-S2", "W2-S4",
                  "W3-I1", "W3-I2", "W3-I4", "W4-CMD", "W4-OUTPUT", "W4-MIX"]
PROFILE_LABEL = {"low": "low (20 ms, 0 %)", "medium": "medium (20±4 ms, 1,5 %)",
                 "high": "high (20±16 ms, 3 %)"}
RNG = np.random.default_rng(20261023)


def load(base: Path, name: str) -> pd.DataFrame:
    frames = []
    for profile in PROFILES:
        for workload in WORKLOADS:
            path = base / profile / workload / name
            if path.exists():
                frame = pd.read_csv(path, low_memory=False)
                frame.insert(0, "profile", profile)
                frame.insert(1, "wl", workload)
                frames.append(frame)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def cell(frame: pd.DataFrame) -> pd.DataFrame:
    # W3/W4 có thêm chiều editor; gộp vào khoá kịch bản để mỗi ô là một tổ hợp thật của ma trận.
    frame = frame.copy()
    editor = frame["editor"].fillna("").astype(str) if "editor" in frame else ""
    frame["cell"] = frame["scenario"] + np.where(editor != "", "/" + editor, "")
    return frame


def q(values, p):
    values = np.asarray(values, dtype=float)
    values = values[~np.isnan(values)]
    return float(np.percentile(values, p)) if len(values) else np.nan


def describe(frame: pd.DataFrame, keys: list, column: str, prefix: str) -> pd.DataFrame:
    grouped = frame.groupby(keys, sort=False)[column]
    out = grouped.agg(n="count", mean="mean", median="median").reset_index()
    out["p95"] = grouped.apply(lambda v: q(v, 95)).values
    out["p99"] = grouped.apply(lambda v: q(v, 99)).values
    return out.rename(columns={c: f"{prefix}_{c}" for c in ("n", "mean", "median", "p95", "p99")})


# Tỷ số trung vị a/b với khoảng tin cậy 95 % bootstrap (lấy mẫu lại độc lập từng nhóm).
def median_ratio(a, b, reps: int = 2000):
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if len(a) < 5 or len(b) < 5:
        return np.nan, np.nan, np.nan
    ra = np.median(RNG.choice(a, (reps, len(a))), axis=1)
    rb = np.median(RNG.choice(b, (reps, len(b))), axis=1)
    ratios = ra / rb
    return float(np.median(a) / np.median(b)), float(np.percentile(ratios, 2.5)), \
        float(np.percentile(ratios, 97.5))


def sort_cells(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["_p"] = frame["profile"].map({p: i for i, p in enumerate(PROFILES)})
    frame["_s"] = frame["cell"].str.split("/").str[0].map(
        {s: i for i, s in enumerate(SCENARIO_ORDER)})
    frame["_e"] = frame["cell"].str.contains("nano").astype(int)
    frame["_r"] = frame["protocol"].map({p: i for i, p in enumerate(PROTOCOLS)})
    return frame.sort_values(["_p", "wl", "_s", "_e", "_r"]).drop(columns=["_p", "_s", "_e", "_r"])


# ---------------------------------------------------------------- kiểm chứng điều kiện

def validation(base: Path) -> pd.DataFrame:
    rows = []
    counters = load(base, "network_counters.csv")
    for (profile, workload), group in counters.groupby(["profile", "wl"], sort=False):
        meta = json.loads((base / profile / workload / "metadata.json").read_text())
        prov = meta.get("transport_provenance", {})
        info_path = base / profile / workload / "instrumentation" / "run_info.json"
        info = json.loads(info_path.read_text()) if info_path.exists() else {}
        row = {"profile": profile, "wl": workload, "trials": meta.get("trials"),
               "cc_client": prov.get("ssh3_client_binary", {}).get("congestion_control"),
               "cc_server": prov.get("ssh3_server_binary", {}).get("congestion_control"),
               "sessions": f"{info.get('sessions_completed', '?')}/{info.get('sessions_total', '?')}",
               "start_utc": info.get("start_utc", ""), "end_utc": info.get("end_utc", "")}
        for side in ("server", "client"):
            sub = group[group["side"] == side]
            total = sub.groupby("counter")["delta"].sum()
            packets, dropped = total.get("tc.netem.packets", 0), total.get("tc.netem.dropped", 0)
            row[f"netem_loss_{side}_pct"] = 100 * dropped / (packets + dropped) if packets else np.nan
            row[f"tbf_overlimits_{side}"] = int(total.get("tc.tbf.overlimits", 0))
            row[f"tbf_dropped_{side}"] = int(total.get("tc.tbf.dropped", 0))
        rows.append(row)
    return pd.DataFrame(rows)


def cpu_busy(path: Path) -> tuple[float, float]:
    # proc_stat_*.txt: các khối `### <epoch>` rồi dòng `cpu …` tổng. busy = tổng − idle − iowait.
    if not path.exists():
        return np.nan, np.nan
    totals = []
    for line in path.read_text().splitlines():
        if line.startswith("cpu "):
            fields = [int(x) for x in line.split()[1:9]]
            totals.append((sum(fields), fields[3] + fields[4]))
    if len(totals) < 2:
        return np.nan, np.nan
    arr = np.array(totals, dtype=float)
    d_total, d_idle = np.diff(arr[:, 0]), np.diff(arr[:, 1])
    ok = d_total > 0
    busy = 100 * (1 - d_idle[ok] / d_total[ok])
    overall = 100 * (1 - (arr[-1, 1] - arr[0, 1]) / (arr[-1, 0] - arr[0, 0]))
    return float(overall), float(np.percentile(busy, 95))


def resources(base: Path) -> pd.DataFrame:
    rows = []
    for profile in PROFILES:
        for workload in WORKLOADS:
            inst = base / profile / workload / "instrumentation"
            if not inst.exists():
                continue
            row = {"profile": profile, "wl": workload}
            for side in ("client", "server"):
                row[f"cpu_{side}_mean_pct"], row[f"cpu_{side}_p95_pct"] = \
                    cpu_busy(inst / f"proc_stat_{side}.txt")
            gpu_path = inst / "gpu_client.csv"
            if gpu_path.exists():
                gpu = pd.read_csv(gpu_path, header=None, skipinitialspace=True,
                                  names=["time", "util", "memutil", "mem", "power", "clock"])
                util = gpu["util"].astype(str).str.rstrip(" %").astype(float)
                mem = gpu["mem"].astype(str).str.rstrip(" MiB").astype(float)
                row.update({"gpu_util_mean_pct": util.mean(), "gpu_util_p95_pct": util.quantile(.95),
                            "gpu_mem_max_mib": mem.max()})
            rows.append(row)
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- bảng chính

def agent_tables(agents: pd.DataFrame):
    keys = ["profile", "wl", "cell", "protocol"]
    time = describe(agents, keys, "t_complete_ms", "t_complete")
    sums = agents.groupby(keys, sort=False).agg(
        api_ms_mean=("api_ms", "mean"), tool_ms_mean=("tool_ms", "mean"),
        other_ms_mean=("other_ms", "mean"), think_ms_mean=("think_ms_sum", "mean"),
        api_req_median=("api_req", "median"), calls_median=("calls", "median"),
        t_receive_median=("t_receive_ms", "median")).reset_index()
    time = time.merge(sums, on=keys)
    time["tool_share_pct"] = 100 * time["tool_ms_mean"] / time["t_complete_mean"]
    time["api_share_pct"] = 100 * time["api_ms_mean"] / time["t_complete_mean"]

    rel = agents.groupby(keys, sort=False).agg(
        sessions=("status", "size"),
        completed_pct=("status", lambda s: 100 * (s == "completed").mean()),
        sequence_exact_pct=("sequence_exact", lambda s: 100 * s.mean()),
        answer_ok_pct=("answer_ok", lambda s: 100 * s.mean()),
        done_field_ok_pct=("done_field_ok", lambda s: 100 * s.mean()),
        commands_expected=("commands_expected", "first"),
        nudges_per_session=("nudges", "mean"),
        hallucinated_per_session=("hallucinated_results", "mean"),
        rejected_per_session=("rejected", "mean"),
        out_of_order_total=("out_of_order", "sum"),
        failed_total=("failed", "sum"),
        batched_extra_per_session=("batched_extra_calls", "mean"),
        restarts_total=("restarts", "sum"),
        context_resets_total=("context_resets", "sum"),
        context_truncated_total=("context_truncated", "sum")).reset_index()
    return sort_cells(time), sort_cells(rel)


def call_table(calls: pd.DataFrame) -> pd.DataFrame:
    keys = ["profile", "wl", "cell", "protocol"]
    ran = calls[calls["rejected"] == 0]
    out = describe(ran, keys, "t_tool_ms", "t_tool")
    out = out.merge(ran.groupby(keys, sort=False).agg(
        failed=("status", lambda s: int((s == "failed").sum())),
        think_median=("think_ms", "median")).reset_index(), on=keys)
    return sort_cells(out)


def connection_table(conns: pd.DataFrame) -> pd.DataFrame:
    keys = ["profile", "wl", "cell", "protocol"]
    valid = conns[conns["connection_valid"] == 1].copy()
    # W1-S2/S4 ghi startup/open/close riêng; W2–W4 chỉ ghi setup_ms (khởi chạy + mở).
    valid["setup_ms"] = valid["setup_ms"].fillna(valid["startup_ms"] + valid["open_ms"])
    out = None
    for phase in ("setup", "startup", "open", "work", "close"):
        part = describe(valid, keys, f"{phase}_ms", phase)[keys + [f"{phase}_median", f"{phase}_p95"]]
        out = part if out is None else out.merge(part, on=keys)
    counts = conns.groupby(keys, sort=False).agg(
        connections=("connection_valid", "size"),
        valid_pct=("connection_valid", lambda s: 100 * s.mean())).reset_index()
    return sort_cells(out.merge(counts, on=keys))


def ratio_table(frame: pd.DataFrame, column: str) -> pd.DataFrame:
    rows = []
    for (profile, wl, cell_key), group in frame.groupby(["profile", "wl", "cell"], sort=False):
        ssh = group.loc[group["protocol"] == "ssh", column].dropna().values
        for other in ("ssh3", "mosh"):
            values = group.loc[group["protocol"] == other, column].dropna().values
            if len(values) and len(ssh):
                ratio, low, high = median_ratio(values, ssh)
                rows.append({"profile": profile, "wl": wl, "cell": cell_key,
                             "pair": f"{other}/ssh", "metric": column,
                             "median_other": float(np.median(values)),
                             "median_ssh": float(np.median(ssh)),
                             "ratio": ratio, "ci_low": low, "ci_high": high,
                             "significant": bool(high < 1 or low > 1)})
    return pd.DataFrame(rows)


def workload_metrics(base: Path) -> pd.DataFrame:
    # Gộp mọi stream của một ô: chỉ số gốc của W1–W4 (cùng định nghĩa với plot_streams.py).
    specs = [
        ("w1", "w1_streams.csv", "latency_ms", lambda f: f["status"] == "completed",
         lambda f: f["status"] == "completed"),
        ("w2", "w2_transfers.csv", "content_complete_latency_ms",
         lambda f: f["content_complete"] == 1, lambda f: f["content_complete"] == 1),
        ("w3", "w3_keystrokes.csv", "latency_ms", lambda f: f["completed"] == 1,
         lambda f: f["completed"] == 1),
        ("w4", "w4_keystrokes.csv", "latency_ms", lambda f: f["completed"] == 1,
         lambda f: f["completed"] == 1),
        ("w4", "w4_background.csv", "completion_latency_ms", lambda f: f["status"] == "completed",
         lambda f: f["status"] == "completed"),
    ]
    frames = []
    for workload, name, column, keep, success in specs:
        frame = load(base, name)
        if frame.empty:
            continue
        frame = cell(frame[frame["wl"] == workload])
        frame["ok"] = success(frame)
        keys = ["profile", "wl", "cell", "protocol"]
        stats = describe(frame[keep(frame)], keys, column, "lat")
        rate = frame.groupby(keys, sort=False)["ok"].agg(samples="size", success_pct="mean").reset_index()
        rate["success_pct"] *= 100
        merged = rate.merge(stats, on=keys, how="left")
        merged.insert(2, "metric", f"{name.removesuffix('.csv')}:{column}")
        frames.append(merged)
    return sort_cells(pd.concat(frames, ignore_index=True))


# ---------------------------------------------------------------- hình

def style(protocol):
    return PROTOCOL_STYLE.get(protocol, {"color": "#777777", "hatch": ""})


def cells_of(frame, wl):
    present = frame[frame["wl"] == wl]["cell"].unique().tolist()
    return [c for c in sort_cells(pd.DataFrame({"cell": present, "profile": "low", "wl": wl,
                                                "protocol": "ssh"}))["cell"]]


def fig_time_breakdown(time: pd.DataFrame, out: Path):
    # Thanh chồng TRUNG BÌNH (cộng được): LLM + tool + phần còn lại = t_complete.
    parts = [("api_ms_mean", "LLM (api_ms)", 1.0), ("tool_ms_mean", "Tool call (tool_ms)", 0.55),
             ("other_ms_mean", "Còn lại", 0.2)]
    for wl in WORKLOADS:
        sub = time[time["wl"] == wl]
        if sub.empty:
            continue
        cells = cells_of(sub, wl)
        fig, axes = plt.subplots(1, 3, figsize=(7.0, 2.8), sharey=True)
        for ax, profile in zip(axes, PROFILES):
            data = sub[sub["profile"] == profile]
            labels, x = [], 0
            for cell_key in cells:
                start = x
                for protocol in PROTOCOLS:
                    row = data[(data["cell"] == cell_key) & (data["protocol"] == protocol)]
                    if row.empty:
                        continue
                    bottom = 0.0
                    for column, name, alpha in parts:
                        value = row[column].iloc[0] / 1000
                        ax.bar(x, value, bottom=bottom, color=style(protocol)["color"],
                               alpha=alpha, edgecolor="black", linewidth=0.3,
                               label=name if protocol == "ssh" else None)
                        bottom += value
                    x += 1
                labels.append(((start + x - 1) / 2, cell_key.split("-", 1)[1]))
                x += 0.6
            ax.set_xticks([p for p, _ in labels], [t for _, t in labels], fontsize=6, rotation=90)
            ax.set_title(PROFILE_LABEL[profile], fontsize=8)
        axes[0].set_ylabel("Thời gian một phiên agent (s)")
        handles = [plt.Rectangle((0, 0), 1, 1, color="grey", alpha=a) for _, _, a in parts]
        handles += [plt.Rectangle((0, 0), 1, 1, color=style(p)["color"]) for p in PROTOCOLS]
        fig.legend(handles, [n for _, n, _ in parts] + ["SSH", "SSH3", "Mosh"], loc="upper center", ncol=6,
                   bbox_to_anchor=(0.5, 1.04))
        fig.suptitle(f"{wl.upper()} — t_complete tách thành LLM / tool / còn lại (trung bình)",
                     y=1.1, fontsize=9)
        fig.tight_layout()
        save_figure(fig, out, f"agent_time_breakdown_{wl}")


def fig_tool_boxes(calls: pd.DataFrame, out: Path, column="t_tool_ms", stem="tool_call",
                   title="Thời gian một tool call (nối → làm → ngắt)"):
    ran = calls[(calls.get("rejected", 0) == 0)] if "rejected" in calls else calls
    fig, axes = plt.subplots(4, 3, figsize=(7.0, 8.4), sharey="row")
    for row, wl in enumerate(WORKLOADS):
        sub = ran[ran["wl"] == wl]
        cells = cells_of(sub, wl)
        for col, profile in enumerate(PROFILES):
            ax = axes[row, col]
            data = sub[sub["profile"] == profile]
            positions, ticks, x = [], [], 0
            for cell_key in cells:
                for protocol in PROTOCOLS:
                    values = data[(data["cell"] == cell_key) & (data["protocol"] == protocol)][column].dropna()
                    if values.empty:
                        continue
                    box = ax.boxplot(values / 1000, positions=[x], widths=0.7, whis=(5, 95),
                                     showfliers=False, patch_artist=True)
                    box["boxes"][0].set(facecolor=style(protocol)["color"], alpha=0.8, linewidth=0.4)
                    box["medians"][0].set(color="black", linewidth=0.8)
                    positions.append(x)
                    ticks.append(cell_key.split("-", 1)[1])
                    x += 1
                x += 0.5
            ax.set_xticks(positions, ticks, fontsize=5, rotation=90)
            if row == 0:
                ax.set_title(PROFILE_LABEL[profile], fontsize=8)
            if col == 0:
                ax.set_ylabel(f"{wl.upper()} (s)")
    handles = [plt.Rectangle((0, 0), 1, 1, color=style(p)["color"]) for p in PROTOCOLS]
    fig.legend(handles, ["SSH", "SSH3", "Mosh"], loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.01))
    fig.suptitle(f"{title}; hộp = p25–p75, râu = p5–p95", y=1.03, fontsize=9)
    fig.tight_layout()
    save_figure(fig, out, stem)


def fig_connection_phases(conn: pd.DataFrame, out: Path):
    phases = [("setup_median", "Khởi chạy + mở kết nối/stream", 1.0),
              ("work_median", "Làm việc", 0.5), ("close_median", "Đóng (chỉ W1)", 0.15)]
    fig, axes = plt.subplots(4, 3, figsize=(7.0, 8.4), sharey="row")
    for row, wl in enumerate(WORKLOADS):
        sub = conn[conn["wl"] == wl]
        cells = cells_of(sub, wl)
        for col, profile in enumerate(PROFILES):
            ax = axes[row, col]
            data = sub[sub["profile"] == profile]
            positions, ticks, x = [], [], 0
            for cell_key in cells:
                for protocol in PROTOCOLS:
                    r = data[(data["cell"] == cell_key) & (data["protocol"] == protocol)]
                    if r.empty:
                        continue
                    bottom = 0.0
                    for column, _, alpha in phases:
                        value = float(np.nan_to_num(r[column].iloc[0])) / 1000
                        ax.bar(x, value, bottom=bottom, color=style(protocol)["color"], alpha=alpha,
                               edgecolor="black", linewidth=0.25)
                        bottom += value
                    positions.append(x)
                    ticks.append(cell_key.split("-", 1)[1])
                    x += 1
                x += 0.5
            ax.set_xticks(positions, ticks, fontsize=5, rotation=90)
            if row == 0:
                ax.set_title(PROFILE_LABEL[profile], fontsize=8)
            if col == 0:
                ax.set_ylabel(f"{wl.upper()} (s)")
    handles = [plt.Rectangle((0, 0), 1, 1, color="grey", alpha=a) for _, _, a in phases]
    handles += [plt.Rectangle((0, 0), 1, 1, color=style(p)["color"]) for p in PROTOCOLS]
    fig.legend(handles, [n for _, n, _ in phases] + ["SSH", "SSH3", "Mosh"], loc="upper center",
               ncol=6, bbox_to_anchor=(0.5, 1.01), fontsize=6)
    fig.suptitle("Các pha của một lần mux (trung vị từng pha; W1-S1 dùng client gốc nên không có)\n"
                 "trục y riêng từng hàng; W4 OUTPUT/MIX của SSH kéo dài vì phím bị timeout",
                 y=1.065, fontsize=9)
    fig.tight_layout()
    save_figure(fig, out, "connection_phases")


def fig_ratios(ratios: pd.DataFrame, out: Path, metric: str, stem: str, title: str):
    sub = ratios[ratios["metric"] == metric]
    if sub.empty:
        return
    fig, axes = plt.subplots(1, 3, figsize=(7.0, max(3.0, 0.16 * sub["cell"].nunique() * 2 + 1)),
                             sharey=True)
    labels = sort_cells(sub[["profile", "wl", "cell"]].assign(protocol="ssh").drop_duplicates(
        ["wl", "cell"]).assign(profile="low"))["cell"].tolist()
    y_of = {c: i for i, c in enumerate(labels)}
    for ax, profile in zip(axes, PROFILES):
        data = sub[sub["profile"] == profile]
        for pair, offset in (("ssh3/ssh", -0.17), ("mosh/ssh", 0.17)):
            d = data[data["pair"] == pair]
            if d.empty:
                continue
            y = d["cell"].map(y_of) + offset
            color = style(pair.split("/")[0])["color"]
            ax.errorbar(d["ratio"], y, xerr=[d["ratio"] - d["ci_low"], d["ci_high"] - d["ratio"]],
                        fmt="o", ms=3, color=color, elinewidth=0.8, capsize=1.5,
                        label=pair.upper().replace("/", " / "))
        ax.axvline(1, color="black", linewidth=0.6)
        ax.set_xscale("log")
        ax.set_xticks([0.25, 0.5, 1, 2], ["0,25", "0,5", "1", "2"])
        ax.xaxis.set_minor_formatter(plt.NullFormatter())
        ax.set_title(PROFILE_LABEL[profile], fontsize=8)
    axes[0].set_yticks(range(len(labels)), labels, fontsize=6)
    axes[0].invert_yaxis()
    axes[0].legend(loc="lower left", fontsize=6)
    fig.suptitle(f"{title}\n(tỷ số trung vị, KTC 95 % bootstrap; < 1 = nhanh hơn SSH)", fontsize=9)
    fig.tight_layout()
    save_figure(fig, out, stem)


def fig_reliability(rel: pd.DataFrame, out: Path):
    sub = rel[rel["wl"].isin(["w1", "w2"])]
    fig, axes = plt.subplots(2, 3, figsize=(7.0, 4.6), sharey="row")
    metrics = [("nudges_per_session", "Lần nhắc / phiên"),
               ("hallucinated_per_session", "Kết quả bịa / phiên")]
    for row, (column, label) in enumerate(metrics):
        for col, profile in enumerate(PROFILES):
            ax = axes[row, col]
            data = sub[sub["profile"] == profile]
            positions, ticks, x = [], [], 0
            for wl in ("w1", "w2"):
                for cell_key in cells_of(sub, wl):
                    for protocol in PROTOCOLS:
                        r = data[(data["cell"] == cell_key) & (data["protocol"] == protocol)]
                        if r.empty:
                            continue
                        ax.bar(x, r[column].iloc[0], color=style(protocol)["color"],
                               edgecolor="black", linewidth=0.3)
                        positions.append(x)
                        ticks.append(cell_key)
                        x += 1
                    x += 0.4
                x += 0.6
            ax.set_xticks(positions, ticks, fontsize=5, rotation=90)
            if row == 0:
                ax.set_title(PROFILE_LABEL[profile], fontsize=8)
            if col == 0:
                ax.set_ylabel(label)
    handles = [plt.Rectangle((0, 0), 1, 1, color=style(p)["color"]) for p in PROTOCOLS]
    fig.legend(handles, ["SSH", "SSH3", "Mosh"], loc="upper center", ncol=3, bbox_to_anchor=(0.5, 1.02))
    fig.suptitle("Độ tin cậy của agent ở W1/W2 (W3/W4: 0 nhắc, 0 bịa)", y=1.06, fontsize=9)
    fig.tight_layout()
    save_figure(fig, out, "agent_reliability_w1_w2")


def fig_baseline(new_calls, old_calls, new_agents, old_agents, out: Path, name: str):
    keys = ["profile", "wl", "cell", "protocol"]
    a = new_calls[new_calls["rejected"] == 0].groupby(keys)["t_tool_ms"].median()
    b = old_calls[old_calls["rejected"] == 0].groupby(keys)["t_tool_ms"].median()
    both = pd.concat([a.rename("new"), b.rename("old")], axis=1).dropna().reset_index()
    fig, axes = plt.subplots(1, 2, figsize=(7.0, 3.0))
    ax = axes[0]
    for protocol in PROTOCOLS:
        d = both[both["protocol"] == protocol]
        ax.scatter(d["old"] / 1000, d["new"] / 1000, s=10, color=style(protocol)["color"],
                   label=protocol.upper(), edgecolor="black", linewidth=0.2)
    lim = [both[["old", "new"]].min().min() / 1000 * 0.8, both[["old", "new"]].max().max() / 1000 * 1.2]
    ax.plot(lim, lim, color="black", linewidth=0.6)
    ax.set_xscale("log"), ax.set_yscale("log")
    ax.set_xlabel(f"t_tool trung vị — {name} (s)")
    ax.set_ylabel("t_tool trung vị — PC mới (s)")
    ax.set_title("Tool call: mỗi điểm một ô ma trận", fontsize=8)
    ax.legend(fontsize=6)
    ax = axes[1]
    per_call = []
    for label, frame in (("PC mới", new_agents), (name, old_agents)):
        g = frame.assign(per=frame["api_ms"] / frame["api_req"]).groupby("wl")["per"].median()
        per_call.append(g.rename(label))
    table = pd.concat(per_call, axis=1).reindex(list(WORKLOADS))
    x = np.arange(len(table))
    ax.bar(x - 0.2, table["PC mới"] / 1000, 0.4, color="#56B4E9", label="PC mới (GPU)")
    ax.bar(x + 0.2, table[name] / 1000, 0.4, color="#999999", label=name)
    ax.set_xticks(x, [w.upper() for w in table.index])
    ax.set_yscale("log")
    ax.set_ylabel("Thời gian một request LLM, trung vị (s)")
    ax.set_title("LLM: api_ms / api_req", fontsize=8)
    ax.legend(fontsize=6)
    fig.tight_layout()
    save_figure(fig, out, "baseline_comparison")
    return both


# ---------------------------------------------------------------- main

def md(frame: pd.DataFrame, digits=1) -> str:
    # Không dùng to_markdown để khỏi phụ thuộc gói tabulate.
    def fmt(value):
        return f"{value:.{digits}f}" if isinstance(value, float) else str(value)
    lines = ["| " + " | ".join(frame.columns) + " |", "|" + "---|" * len(frame.columns)]
    lines += ["| " + " | ".join(fmt(v) for v in row) + " |" for row in frame.itertuples(index=False)]
    return "\n".join(lines)


def main(argv) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("results")
    parser.add_argument("--baseline", help="thư mục kết quả để so (cùng ma trận)")
    parser.add_argument("--baseline-name", default="PC cũ (CPU)")
    args = parser.parse_args(argv[1:])
    base = Path(args.results)
    out = base / "analysis"
    tables, figures = out / "tables", out / "figures"
    tables.mkdir(parents=True, exist_ok=True)
    use_paper_style()

    agents = cell(load(base, "agents.csv"))
    calls = cell(load(base, "calls.csv"))
    conns = cell(load(base, "connections.csv"))

    valid = validation(base)
    res = resources(base)
    time, rel = agent_tables(agents)
    tool = call_table(calls)
    conn = connection_table(conns)
    ratios = pd.concat([ratio_table(calls[calls["rejected"] == 0], "t_tool_ms"),
                        ratio_table(conns[conns["connection_valid"] == 1], "open_ms"),
                        ratio_table(agents, "t_complete_ms")], ignore_index=True)
    wm = workload_metrics(base)

    for name, frame in (("validation", valid), ("resources", res), ("agent_time", time),
                        ("agent_reliability", rel), ("tool_calls", tool), ("connection_phases", conn),
                        ("ratios_vs_ssh", ratios), ("workload_metrics", wm)):
        frame.to_csv(tables / f"{name}.csv", index=False, float_format="%.3f")

    fig_time_breakdown(time, figures)
    fig_tool_boxes(calls, figures)
    fig_connection_phases(conn, figures)
    fig_ratios(ratios, figures, "t_tool_ms", "ratio_tool_call",
               "Tool call: SSH3 và Mosh so với SSH")
    fig_ratios(ratios, figures, "open_ms", "ratio_open", "Pha mở kết nối: SSH3 so với SSH")
    fig_reliability(rel, figures)

    sections = [
        ("Kiểm chứng điều kiện", valid), ("Tài nguyên", res),
        ("Thời gian phiên agent", time), ("Độ tin cậy", rel), ("Tool call", tool),
        ("Pha kết nối", conn), ("Tỷ số so với SSH", ratios), ("Chỉ số workload gốc", wm)]
    if args.baseline:
        old = Path(args.baseline)
        old_agents, old_calls = cell(load(old, "agents.csv")), cell(load(old, "calls.csv"))
        both = fig_baseline(calls, old_calls, agents, old_agents, figures, args.baseline_name)
        both["new_over_old"] = both["new"] / both["old"]
        both.to_csv(tables / "baseline_tool_call.csv", index=False, float_format="%.3f")
        old_time, old_rel = agent_tables(old_agents)
        keys = ["profile", "wl", "cell", "protocol"]
        cmp = time[keys + ["t_complete_median", "api_ms_mean", "tool_ms_mean"]].merge(
            old_time[keys + ["t_complete_median", "api_ms_mean", "tool_ms_mean"]],
            on=keys, suffixes=("_new", "_old"))
        cmp = cmp.merge(rel[keys + ["nudges_per_session", "hallucinated_per_session", "answer_ok_pct"]],
                        on=keys).merge(
            old_rel[keys + ["nudges_per_session", "hallucinated_per_session", "answer_ok_pct"]],
            on=keys, suffixes=("_new", "_old"))
        cmp.to_csv(tables / "baseline_agent.csv", index=False, float_format="%.3f")
        sections += [("So với baseline — tool call", both), ("So với baseline — agent", cmp)]

    text = "\n\n".join(f"## {title}\n\n{md(frame)}" for title, frame in sections)
    (out / "summary.md").write_text(f"# Bảng tổng hợp {base.name}\n\n{text}\n", encoding="utf-8")
    print(f"bảng: {tables}\nhình: {figures}\ntóm tắt: {out / 'summary.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
