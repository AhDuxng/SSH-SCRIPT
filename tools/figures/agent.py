#!/usr/bin/env python3
"""Hình cho kịch bản AI_Agent_terminal: agent trên PC tự nối tới Pi để làm W1–W4.

    python3 tools/figures/agent.py

Dữ liệu: `AI_Agent_terminal/results/{low,medium,high}/{w1,w2,w3,w4}/`.
Client là pc1 (agent + Ollama qwen2.5:3b), server là Pi 192.168.2.100, LAN có
dây với netem low/medium/high ở hai đầu. Mỗi tool call là một vòng nối → làm →
ngắt; W1-S1 dùng client gốc, còn lại đi qua `mux`.

Ghi vào `figures/agent/`; bảy hình chính chép sang `figures/paper/` (fig16–fig22).
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
from style import INK, PROFILE_LABELS, PROTOCOL_STYLE  # noqa: E402

ROOT = data.REPO / "AI_Agent_terminal" / "results-new-pc"
OUT = data.REPO / "figures" / "agent"
PAPER = data.REPO / "figures" / "paper"
WORKLOADS = ("w1", "w2", "w3", "w4")
WRITTEN: list[str] = []

NATIVE = {  # tệp, cột độ trễ, đơn vị đo của workload gốc
    "w1": ("w1_streams.csv", "latency_ms"),
    "w2": ("w2_transfers.csv", "completion_latency_ms"),
    "w3": ("w3_keystrokes.csv", "latency_ms"),
    "w4": ("w4_keystrokes.csv", "latency_ms"),
}
NATIVE_YLABEL = {"w1": "W1 command\nlatency (ms)", "w2": "W2 output\nlatency (ms)",
                 "w3": "W3 keystroke\nlatency (ms)", "w4": "W4 keystroke\nlatency (ms)"}
# W1-S1 chạy client gốc ssh/ssh3/mosh nên không có độ trễ theo stream của W1.
W1_MUX = data.Workload("w1mux", "", "", ("W1-S2", "W1-S4"), ("2 streams", "4 streams"),
                       "command")

PHASES = (  # pha của một tool call, theo connections.csv
    ("setup", "Session setup", "#4d4d4d", ""),
    ("work", "Workload", "#bdbdbd", ""),
    ("close", "Teardown", "#8c8c8c", "...."),
    ("other", "Process start, warm-up, exit", "#ececec", "////"),
    ("native", "Native client (not decomposed)", "#ffffff", "xxxx"),
)
SESSION_PARTS = (
    ("api_ms", "LLM inference", "#4d4d4d", ""),
    ("tool_ms", "Tool calls (protocol)", "#bdbdbd", ""),
    ("other_ms", "Agent overhead", "#ececec", "////"),
)


def read(workload: str, name: str) -> pd.DataFrame:
    frames = []
    for profile in data.PROFILES:
        frame = pd.read_csv(ROOT / profile / workload / name, low_memory=False)
        frame.insert(0, "profile", profile)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def ok_calls(workload: str) -> pd.DataFrame:
    """Tool call đã chạy xong và không bị từ chối (lệnh lạ không được chạy)."""
    calls = read(workload, "calls.csv")
    calls = calls[(calls["status"] == "completed") & (calls["rejected"] == 0)].copy()
    calls["value"] = pd.to_numeric(calls["t_tool_ms"], errors="coerce")
    return calls


def native_units(workload: str) -> pd.DataFrame:
    name, column = NATIVE[workload]
    frame = read(workload, name)
    frame["value"] = pd.to_numeric(frame[column], errors="coerce")
    if workload == "w2":
        frame.loc[frame["status"] != "completed", "value"] = np.nan
    return frame


def ordered(table: pd.DataFrame) -> pd.DataFrame:
    prof = {p: i for i, p in enumerate(data.PROFILES)}
    proto = {p: i for i, p in enumerate(data.PROTOCOLS)}
    keyed = table.assign(_a=table["profile"].map(prof), _b=table["protocol"].map(proto))
    sort = ["_a", "scenario", "_b"]
    if "stat" in table:
        keyed["_c"] = table["stat"].map({s: i for i, s in enumerate(data.STATS)})
        sort.append("_c")
    return keyed.sort_values(sort).drop(columns=[c for c in ("_a", "_b", "_c") if c in keyed]) \
        .reset_index(drop=True)


def save_csv(frame: pd.DataFrame, stem: Path) -> None:
    rounded = frame.copy()
    for column in rounded.columns:
        if pd.api.types.is_float_dtype(rounded[column]):
            rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")


def save_fig(fig, stem: Path) -> None:
    WRITTEN.extend(style.save(fig, stem))


def phase_table(workload: str) -> pd.DataFrame:
    """Trung bình từng pha trên mỗi tool call; phần còn lại = t_tool − các pha đo được."""
    calls = ok_calls(workload)
    conns = read(workload, "connections.csv")
    joined = calls.merge(conns[["profile", "session_tag", "call_no", "open_ms", "setup_ms",
                                "work_ms", "close_ms"]],
                         on=["profile", "session_tag", "call_no"], how="left")
    measured = joined["work_ms"].notna()
    setup = joined["setup_ms"].fillna(joined["open_ms"])
    joined["setup"] = np.where(measured, setup, np.nan)
    joined["work"] = np.where(measured, joined["work_ms"], np.nan)
    joined["close"] = np.where(measured, joined["close_ms"].fillna(0.0), np.nan)
    joined["other"] = np.where(measured, joined["value"] - joined["setup"] - joined["work"]
                               - joined["close"], np.nan)
    joined["native"] = np.where(measured, 0.0, joined["value"])
    for phase in ("setup", "work", "close", "other"):
        joined[phase] = joined[phase].fillna(0.0)
    table = (joined.groupby(["profile", "protocol", "scenario"])
             .agg(calls=("value", "size"), total=("value", "mean"), setup=("setup", "mean"),
                  work=("work", "mean"), close=("close", "mean"), other=("other", "mean"),
                  native=("native", "mean")).reset_index())
    return ordered(table)


def session_table(workload: str) -> pd.DataFrame:
    agents = read(workload, "agents.csv")
    for column in ("t_complete_ms", "api_ms", "tool_ms", "other_ms"):
        agents[column] = pd.to_numeric(agents[column], errors="coerce") / 1000.0
    table = (agents.groupby(["profile", "protocol", "scenario"])
             .agg(sessions=("session_tag", "size"), total=("t_complete_ms", "mean"),
                  api_ms=("api_ms", "mean"), tool_ms=("tool_ms", "mean"),
                  other_ms=("other_ms", "mean"), done=("done", "sum"),
                  nudges=("nudges", "sum"), rejected=("rejected", "sum"),
                  hallucinated=("hallucinated_results", "sum")).reset_index())
    return ordered(table)


def stacked_rows(tables, specs, parts, ylabels, total_column="total"):
    """Hàng = workload, cột = profile; mỗi cột chồng các phần, viền theo giao thức."""
    rows = len(tables)
    fig, grid = plt.subplots(rows, 3, figsize=(style.DOUBLE_COLUMN, 2.15 * rows + 0.55),
                             squeeze=False)
    for r, (table, spec, ylabel) in enumerate(zip(tables, specs, ylabels)):
        protocols = [p for p in data.PROTOCOLS if p in set(table["protocol"])]
        every = {(x.protocol, x.scenario): None for x in table.itertuples()}
        slot = charts.slot_width(spec.categories, protocols, every)
        peak = float(table[total_column].max())
        for c, profile in enumerate(data.PROFILES):
            ax = grid[r][c]
            part = table[table["profile"] == profile]
            for index, category in enumerate(spec.categories):
                present = [p for p in protocols
                           if not part[(part["protocol"] == p) & (part["scenario"] == category)].empty]
                offset0 = -(len(present) - 1) / 2 * slot
                for position, protocol in enumerate(present):
                    row = part[(part["protocol"] == protocol) & (part["scenario"] == category)].iloc[0]
                    x = index + offset0 + position * slot
                    bottom = 0.0
                    for key, _, color, hatch in parts:
                        height = float(row[key])
                        if height <= 0:
                            continue
                        # Gạch lấy màu viền, nên viền phần có gạch phải là xám để thấy.
                        ax.bar(x, height, slot * 0.94, bottom=bottom, facecolor=color,
                               hatch=hatch, edgecolor="#8c8c8c" if hatch else "white",
                               linewidth=0.4 if hatch else 0.6, zorder=2)
                        bottom += height
                    ax.bar(x, bottom, slot * 0.94, facecolor="none",
                           edgecolor=PROTOCOL_STYLE[protocol]["edge"], linewidth=1.0, zorder=3)
                    ax.annotate(f"{float(row[total_column]):.2f}", (x, bottom), xytext=(0, 1.5),
                                textcoords="offset points", ha="center", va="bottom",
                                rotation=90, fontsize=charts.LABEL_SIZE,
                                color=style.label_color(protocol))
            ax.set_xticks(range(len(spec.categories)))
            ax.set_xticklabels(spec.category_labels)
            ax.set_xlim(-0.5, len(spec.categories) - 0.5)
            ax.set_ylim(0, peak * 1.5)
            if r == 0:
                ax.set_title(PROFILE_LABELS[profile], pad=3)
            if c == 0:
                ax.set_ylabel(ylabel)
            else:
                ax.tick_params(labelleft=False)
    present_parts = [p for p in parts if any(float(t[p[0]].abs().max()) > 0 for t in tables)]
    handles = [Patch(facecolor=color, hatch=hatch, edgecolor="#6f6f6f", label=label)
               for _, label, color, hatch in present_parts]
    handles += [Patch(facecolor="white", edgecolor=PROTOCOL_STYLE[p]["edge"], linewidth=1.2,
                      label=PROTOCOL_STYLE[p]["label"]) for p in data.PROTOCOLS]
    style.top_legend(fig, handles, ncol=4)
    fig.tight_layout(h_pad=0.6, w_pad=0.5)
    return fig


def w4_completion() -> pd.DataFrame:
    frame = native_units("w4")
    rows = []
    for (profile, protocol, scenario), group in frame.groupby(["profile", "protocol", "scenario"]):
        status = group["status"]
        row = dict(profile=profile, protocol=protocol, scenario=scenario, units=len(group),
                   completion_pct=100 * (pd.to_numeric(group["completed"], errors="coerce")
                                         .fillna(0).astype(int) == 1).mean(),
                   completed_pct=100 * (status == "completed").mean(),
                   stalled_pct=100 * (status == "stall").mean(),
                   partial_pct=0.0,
                   timeout_pct=100 * (status == "timeout").mean())
        row["other_pct"] = 100 * (~status.isin(["completed", "stall", "timeout"])).mean()
        rows.append(row)
    return ordered(pd.DataFrame(rows))


# Độ trễ theo TỪNG STREAM trong một kết nối nhiều stream, đơn vị đo gốc W1–W3.
# Mỗi cột là một stream vật lý của kịch bản 2 hoặc 4 stream; cùng dữ liệu với
# fig19 nhưng không gộp, để thấy các stream chung một kết nối có được phục vụ
# đều không. W1-S1 chạy client gốc nên W1 chỉ có S2/S4.
PER_STREAM = {  # tệp, cột độ trễ, cột chỉ số stream, kịch bản 2 và 4 stream
    "w1": ("w1_streams.csv", "latency_ms", "stream_index", "W1-S2", "W1-S4"),
    "w2": ("w2_transfers.csv", "completion_latency_ms", "stream_index", "W2-S2", "W2-S4"),
    "w3": ("w3_keystrokes.csv", "latency_ms", "stream_role", "W3-I2", "W3-I4"),
}
PER_STREAM_ALL = data.Workload(
    "agent_per_stream", "", "", ("s2_0", "s2_1", "s4_0", "s4_1", "s4_2", "s4_3"),
    ("2-str\n#1", "2-str\n#2", "4-str\n#1", "4-str\n#2", "4-str\n#3", "4-str\n#4"), "unit")
PER_STREAM_FOUR = data.Workload(
    "agent_per_stream4", "", "", ("s4_0", "s4_1", "s4_2", "s4_3"),
    ("#1", "#2", "#3", "#4"), "unit")
PER_STREAM_YLABEL = {"w1": "W1 command\nlatency (ms)", "w2": "W2 output\nlatency (ms)",
                     "w3": "W3 keystroke\nlatency (ms)"}
W4_BACKGROUND = data.Workload(
    "agent_w4bg", "", "", ("W4-CMD/command", "W4-OUTPUT/output", "W4-MIX/command", "W4-MIX/output"),
    ("CMD\ncommand", "OUTPUT\noutput", "MIX\ncommand", "MIX\noutput"), "operation")


def per_stream_units(workload: str) -> pd.DataFrame:
    name, column, index_column, two, four = PER_STREAM[workload]
    frame = read(workload, name)
    frame = frame[frame["scenario"].isin((two, four))].copy()
    frame["value"] = pd.to_numeric(frame[column], errors="coerce")
    if workload == "w2":
        frame.loc[frame["status"] != "completed", "value"] = np.nan
    index = frame[index_column].astype(str).str.extract(r"(\d+)$")[0].astype(int)
    width = np.where(frame["scenario"] == two, "s2", "s4")
    frame["scenario"] = pd.Series(width, index=frame.index) + "_" + index.astype(str)
    return frame


def w4_background_units() -> pd.DataFrame:
    frame = read("w4", "w4_background.csv")
    frame = frame[frame["status"] == "completed"].copy()
    frame["value"] = pd.to_numeric(frame["completion_latency_ms"], errors="coerce")
    frame["scenario"] = frame["scenario"] + "/" + frame["stream_role"].str.replace("_0", "")
    return frame


def build_per_stream() -> None:
    tables = []
    for workload in PER_STREAM:
        table = ordered(data.summary_table(per_stream_units(workload), cluster="session_tag"))
        save_csv(table, OUT / f"{workload}_agent_per_stream_stats")
        tables.append(table)
    items = [(t, PER_STREAM_ALL, PER_STREAM_YLABEL[w]) for t, w in zip(tables, PER_STREAM)]
    for stat in data.STATS:
        save_fig(charts.bars_rows(items, stat, xlabel="Stream in a 2- or 4-stream connection"),
                 OUT / f"agent_per_stream_latency_{stat}")
    four = [t[t["scenario"].str.startswith("s4_")] for t in tables]
    mix = ordered(data.summary_table(
        data.w4_mix_streams(native_units("w4"), read("w4", "w4_background.csv")),
        cluster="session_tag"))
    save_csv(mix, OUT / "w4_agent_mix_streams_stats")
    stem = PAPER / "fig21_agent_per_stream_mean_4streams"
    save_csv(pd.concat([t[t["stat"] == "mean"].assign(workload=w.upper())
                        for t, w in zip(four + [mix], list(PER_STREAM) + ["w4"])],
                       ignore_index=True), stem)
    items = [(t, PER_STREAM_FOUR, PER_STREAM_YLABEL[w].replace("\n", " 4-stream\n", 1))
             for t, w in zip(four, PER_STREAM)]
    items.append((mix, data.W4_MIX_STREAMS, "W4-MIX per-stream\ntime (ms)"))
    save_fig(charts.bars_rows(items, "mean"), stem)

    background = ordered(data.summary_table(w4_background_units(), cluster="session_tag"))
    save_csv(background, OUT / "agent_w4_background_stats")
    for stat in data.STATS:
        save_fig(charts.bars_by_profile(background, W4_BACKGROUND, stat,
                                        "Background operation time (ms)"),
                 OUT / f"agent_w4_background_{stat}")
    stem = PAPER / "fig22_agent_w4_background_mean"
    save_csv(background[background["stat"] == "mean"], stem)
    save_fig(charts.bars_by_profile(background, W4_BACKGROUND, "mean",
                                    "Background operation time (ms)"), stem)


def main() -> int:
    style.apply()
    OUT.mkdir(parents=True, exist_ok=True)
    specs = [data.WORKLOADS[w] for w in WORKLOADS]

    tool_tables = []
    for workload in WORKLOADS:
        table = ordered(data.summary_table(ok_calls(workload), cluster="session_tag"))
        save_csv(table, OUT / f"{workload}_agent_tool_call_stats")
        tool_tables.append(table)
    tool_ylabels = [f"{w.upper()} tool-call\nlatency (ms)" for w in WORKLOADS]
    for stat in data.STATS:
        save_fig(charts.bars_rows(list(zip(tool_tables, specs, tool_ylabels)), stat),
                 OUT / f"agent_tool_call_latency_{stat}")
    combined = pd.concat([t.assign(workload=w.upper()) for t, w in zip(tool_tables, WORKLOADS)],
                         ignore_index=True)
    save_csv(combined[combined["stat"] == "mean"], PAPER / "fig16_agent_tool_call_mean")
    save_fig(charts.bars_rows(list(zip(tool_tables, specs, tool_ylabels)), "mean"),
             PAPER / "fig16_agent_tool_call_mean")

    phases = [phase_table(w) for w in WORKLOADS]
    phase_all = pd.concat([t.assign(workload=w.upper()) for t, w in zip(phases, WORKLOADS)],
                          ignore_index=True)
    for stem in (OUT / "agent_tool_call_phases", PAPER / "fig17_agent_tool_call_phases"):
        save_csv(phase_all, stem)
        save_fig(stacked_rows(phases, specs, PHASES, tool_ylabels), stem)

    sessions = [session_table(w) for w in WORKLOADS]
    session_all = pd.concat([t.assign(workload=w.upper()) for t, w in zip(sessions, WORKLOADS)],
                            ignore_index=True)
    session_ylabels = [f"{w.upper()} agent\nsession time (s)" for w in WORKLOADS]
    for stem in (OUT / "agent_session_breakdown", PAPER / "fig18_agent_session_breakdown"):
        save_csv(session_all, stem)
        save_fig(stacked_rows(sessions, specs, SESSION_PARTS, session_ylabels), stem)

    native_tables, native_specs = [], []
    for workload in WORKLOADS:
        table = ordered(data.summary_table(native_units(workload), cluster="session_tag"))
        save_csv(table, OUT / f"{workload}_agent_native_stats")
        native_tables.append(table)
        native_specs.append(W1_MUX if workload == "w1" else data.WORKLOADS[workload])
    native_ylabels = [NATIVE_YLABEL[w] for w in WORKLOADS]
    for stat in data.STATS:
        save_fig(charts.bars_rows(list(zip(native_tables, native_specs, native_ylabels)), stat),
                 OUT / f"agent_native_latency_{stat}")
    combined = pd.concat([t.assign(workload=w.upper()) for t, w in zip(native_tables, WORKLOADS)],
                         ignore_index=True)
    save_csv(combined[combined["stat"] == "mean"], PAPER / "fig19_agent_native_mean")
    save_fig(charts.bars_rows(list(zip(native_tables, native_specs, native_ylabels)), "mean"),
             PAPER / "fig19_agent_native_mean")

    # Một hình cho mỗi workload, cùng kiểu fig1–fig4: độ trễ theo định nghĩa gốc
    # bên trong tool call. W1 chỉ có 2 và 4 stream (W1-S1 chạy client gốc).
    single_ylabel = {"w1": "Command latency (ms)", "w2": "Output latency (ms)",
                     "w3": "Keystroke latency (ms)", "w4": "Keystroke latency (ms)"}
    for number, (workload, table, spec) in enumerate(
            zip(WORKLOADS, native_tables, native_specs), start=26):
        stem = PAPER / f"fig{number}_agent_{workload}_latency_mean"
        save_csv(table[table["stat"] == "mean"], stem)
        save_fig(charts.bars_by_profile(table, spec, "mean", single_ylabel[workload]), stem)

    completion = w4_completion()
    for stem in (OUT / "agent_w4_completion_breakdown", PAPER / "fig20_agent_w4_completion"):
        save_csv(completion, stem)
        save_fig(charts.completion_stacked(completion, data.WORKLOADS["w4"],
                                           ["completed_pct", "stalled_pct", "timeout_pct",
                                            "other_pct"],
                                           state_labels={**charts.KEYSTROKE_STATE_LABELS,
                                                         "other_pct": "Trial unavailable"},
                                           ylabel="Share of keystrokes (%)"), stem)
    build_per_stream()
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
