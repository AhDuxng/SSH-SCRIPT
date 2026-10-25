#!/usr/bin/env python3
"""Hình theo workload: kịch bản × thiết bị × stream, tất cả bằng mean.

    python3 tools/figures/workloads.py

Mỗi workload một bộ hình, mỗi cặp thiết bị một hình (W4 có hai bộ: phím và tải
nền). Trong một hình, mỗi điều kiện mạng là một hàng, trục x là TỪNG STREAM của
từng kịch bản, màu/gạch/chú
giải theo `style.py`. Thanh sai số: khoảng tin cậy 95 % bootstrap theo trial
(script) hoặc theo phiên (AI agent).

Nguồn dữ liệu:
    Pi → Pi      w*-mux-tt/pi_runs/{low,medium,high}
    Pi → PC      w*-mux-tt/pi_runs_LAN/{low,medium,high}
    Pi → cloud server     w*-mux-tt/pi_runs_server (không giả lập mạng)
    AI agent     AI_Agent_terminal/results/{low,medium,high}  (PC → Pi)

Quy tắc mẫu giống harness: W2 bỏ lượt truyền thiếu nội dung, W3/W4 tính cả phím
kẹt, tải nền W4 chỉ tính thao tác hoàn tất. W1 một stream của AI agent chạy
client gốc nên chỉ có thời gian cả tool call (gồm dựng phiên); cột đó có dấu †.

Ghi `figures/wN-fig/` (pdf, png và csv đúng các số đã vẽ).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.transforms import blended_transform_factory, offset_copy

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import agent  # noqa: E402
import charts  # noqa: E402
import data  # noqa: E402
import style  # noqa: E402
import testbeds  # noqa: E402
from style import PROFILE_LABELS  # noqa: E402

OUT = data.REPO / "figures"
WRITTEN: list[str] = []


@dataclass(frozen=True)
class Row:
    key: str
    title: str
    conditions: tuple[str, ...]


ROWS = (
    Row("pi-pi", "Pi → Pi, emulated path", ("low", "medium", "high")),
    Row("pi-pc-lan", "Pi → PC, emulated path", ("low", "medium", "high")),
    Row("pi-aws", "Pi → cloud server, Internet", ("real",)),
    Row("agent", "AI agent, PC → Pi", ("low", "medium", "high")),
)
STREAM_COLUMN = {"w1": "stream_index", "w2": "stream_index", "w3": "stream_role",
                 "w4": "stream_role"}
YLABEL = {"w1": "Command latency (ms)", "w2": "Output latency (ms)",
          "w3": "Keystroke latency (ms)", "w4": "Keystroke latency (ms)",
          "w4bg": "Operation time (ms)"}
TOOL_CALL_MARK = "†"
# Tiêu đề hàng ghi cả mức mất gói của profile (Bảng network profiles trong bài).
CONDITION_TITLES = {**PROFILE_LABELS, "low": "Low (0% loss)", "medium": "Medium (1.5% loss)",
                    "high": "High (3% loss)", "4kb": "Token-bucket burst 4 KB",
                    "8kb": "Token-bucket burst 8 KB", "16kb": "Token-bucket burst 16 KB"}


@dataclass(frozen=True)
class Axis:
    """Trục x hai tầng: nhãn từng cột (tầng trên) và nhóm kịch bản (tầng dưới)."""
    spec: data.Workload
    groups: tuple[tuple[str, int, int], ...] = ()
    show_ticks: bool = True


def multi_stream_axis(workload: str) -> Axis:
    one, two, four = data.WORKLOADS[workload].categories
    keys = [f"{one}#0"] + [f"{two}#{i}" for i in range(2)] + [f"{four}#{i}" for i in range(4)]
    ticks = ["Stream 1"] + [f"Stream {i + 1}" for i in range(2)] + \
        [f"Stream {i + 1}" for i in range(4)]
    spec = data.Workload(f"{workload}_streams", "", "", tuple(keys), tuple(ticks), "unit")
    # Không ghi nhãn từng stream: vị trí cột trong nhóm đã cho biết stream nào.
    return Axis(spec, (("1 stream", 0, 0), ("2 streams", 1, 2), ("4 streams", 3, 6)),
                show_ticks=False)


# W4: mỗi kịch bản là một nhóm, mỗi cột là một stream của kết nối đó. Stream gõ phím
# đo độ trễ phím; stream tải nền đo thời gian một thao tác (lệnh hoặc `cat` 1 MiB).
W4_STREAMS = Axis(
    data.Workload("w4_streams", "", "",
                  ("W4-CMD#interactive", "W4-CMD#command",
                   "W4-OUTPUT#interactive", "W4-OUTPUT#output",
                   "W4-MIX#interactive", "W4-MIX#command", "W4-MIX#output"),
                  ("Keystroke", "Command", "Keystroke", "Output",
                   "Keystroke", "Command", "Output"), "unit"),
    (("W4-CMD", 0, 1), ("W4-OUTPUT", 2, 3), ("W4-Multi-Workload", 4, 6)))
W4_METRIC = {"interactive": "keystroke_latency_ms", "command": "background_operation_ms",
             "output": "background_operation_ms"}


def w4_frames() -> pd.DataFrame:
    keys = frames("w4")
    keys["category"] = keys["category"].str.replace("#0", "#interactive", regex=False)
    return pd.concat([keys, background_frames()], ignore_index=True)


def stream_number(series: pd.Series) -> pd.Series:
    return series.astype(str).str.extract(r"(\d+)$")[0].astype(int)


def frames(workload: str) -> pd.DataFrame:
    """Mọi đơn vị đo của một workload trên bốn hàng thiết bị, cột `category` = kịch bản#stream."""
    script = testbeds.units(workload)
    script["cluster"] = script["trial_id"]
    native = agent.native_units(workload).rename(columns={"profile": "condition"})
    native["testbed"] = "agent"
    native["cluster"] = native["session_tag"]
    parts = []
    for frame in (script, native):
        frame = frame.copy()
        frame["category"] = frame["scenario"] + "#" + \
            stream_number(frame[STREAM_COLUMN[workload]]).astype(str)
        parts.append(_with_stratum(frame)[
            ["testbed", "condition", "protocol", "category", "cluster", "stratum", "value"]])
    return pd.concat(parts, ignore_index=True)


def _with_stratum(frame: pd.DataFrame) -> pd.DataFrame:
    """Cột `stratum` = editor (W3/W4) để bootstrap lấy lại mẫu riêng trong từng editor."""
    if "editor" in frame.columns:
        frame["stratum"] = frame["editor"].fillna("").astype(str)
    else:
        frame["stratum"] = ""
    return frame


# W1 của AI agent: kịch bản 1 stream chạy client gốc nên không có độ trễ lệnh như
# 2/4 stream. Để cùng một metric, hình agent W1 dùng THỜI GIAN TOOL CALL, tách theo
# stream: t_tool − (lúc stream cuối xong − lúc stream này xong), tức cả tool call
# trừ phần stream này chỉ đứng chờ stream khác. Với 1 stream nó đúng bằng t_tool.
# Mốc kết thúc từng stream (w1_streams.end_mono_ns) và mốc tool call (calls.start_ns,
# end_ns) cùng CLOCK_MONOTONIC trên PC; mọi mốc stream đều nằm trong khoảng tool call.
def w1_agent_tool_calls() -> pd.DataFrame:
    calls = agent.ok_calls("w1")
    single = calls[calls["scenario"] == "W1-S1"]
    parts = [single.assign(category="W1-S1#0")]
    streams = agent.read("w1", "w1_streams.csv")
    joined = streams.merge(calls[["profile", "session_tag", "call_no", "value"]],
                           on=["profile", "session_tag", "call_no"], how="inner")
    last = joined.groupby(["profile", "session_tag", "call_no"])["end_mono_ns"].transform("max")
    joined["value"] = joined["value"] - (last - joined["end_mono_ns"]) / 1e6
    joined["category"] = joined["scenario"] + "#" + joined["stream_index"].astype(int).astype(str)
    parts.append(joined)
    frame = pd.concat(parts, ignore_index=True).rename(columns={"profile": "condition"})
    return frame.assign(testbed="agent", cluster=frame["session_tag"])[
        ["testbed", "condition", "protocol", "category", "cluster", "value"]]


def w2_agent_tool_calls() -> pd.DataFrame:
    """Full tool-call time minus the wait for the last output stream.

    W2 exports last_byte_time_ns on the wall clock, whereas calls.csv uses
    CLOCK_MONOTONIC. Only differences between W2 stream endpoints are used;
    absolute timestamps from these two clocks must never be subtracted.
    Keep completed, content-verified transfers, as for native W2 latency.
    """
    keys = ["profile", "session_tag", "call_no"]
    calls = agent.ok_calls("w2")
    streams = agent.read("w2", "w2_transfers.csv")
    if streams.duplicated(keys + ["stream_index"]).any():
        raise ValueError("W2 tool-call metric requires one transfer per call/stream")
    joined = streams.merge(calls[keys + ["value"]], on=keys, how="inner",
                           validate="many_to_one")
    endpoints = pd.to_numeric(joined["last_byte_time_ns"], errors="coerce")
    last = endpoints.groupby([joined[k] for k in keys]).transform("max")
    joined["value"] = joined["value"] - (last - endpoints) / 1e6
    joined = joined[joined["status"] == "completed"].copy()
    if joined["value"].isna().any() or (joined["value"] <= 0).any():
        raise ValueError("W2 completed transfer has an invalid tool-call duration")
    joined["category"] = joined["scenario"] + "#" + joined["stream_index"].astype(int).astype(str)
    joined = joined.rename(columns={"profile": "condition"})
    return joined.assign(testbed="agent", cluster=joined["session_tag"])[
        ["testbed", "condition", "protocol", "category", "cluster", "value"]]


def plot_frames(workload: str) -> pd.DataFrame:
    """Figure metrics: native script latency and W1/W2 agent tool-call time."""
    units = frames(workload)
    if workload in ("w1", "w2"):
        tool_calls = w1_agent_tool_calls if workload == "w1" else w2_agent_tool_calls
        units = pd.concat([units[units["testbed"] != "agent"], tool_calls()],
                          ignore_index=True)
    return units


def background_frames() -> pd.DataFrame:
    script = testbeds.read("w4", "background.csv")
    script["cluster"] = script["trial_id"]
    native = agent.read("w4", "w4_background.csv").rename(columns={"profile": "condition"})
    native["testbed"] = "agent"
    native["cluster"] = native["session_tag"]
    parts = []
    for frame in (script, native):
        frame = frame[frame["status"] == "completed"].copy()
        frame["value"] = pd.to_numeric(frame["completion_latency_ms"], errors="coerce")
        frame["category"] = frame["scenario"] + "#" + \
            frame["stream_role"].str.replace("_0", "", regex=False)
        parts.append(_with_stratum(frame)[
            ["testbed", "condition", "protocol", "category", "cluster", "stratum", "value"]])
    return pd.concat(parts, ignore_index=True)


def mean_table(units: pd.DataFrame) -> pd.DataFrame:
    units = units.rename(columns={"category": "scenario"})
    table = data.summary_table(units, keys=("testbed", "condition", "protocol", "scenario"),
                               cluster="cluster")
    table = table[table["stat"] == "mean"].drop(columns="stat")
    order = {r.key: i for i, r in enumerate(ROWS)}
    cond = {c: i for i, c in enumerate(("low", "medium", "high", "real"))}
    proto = {p: i for i, p in enumerate(data.PROTOCOLS)}
    return (table.assign(_t=table["testbed"].map(order), _c=table["condition"].map(cond),
                         _p=table["protocol"].map(proto))
            .sort_values(["_t", "_c", "scenario", "_p"]).drop(columns=["_t", "_c", "_p"])
            .rename(columns={"scenario": "category", "value": "mean_ms"})
            .reset_index(drop=True))


def _group_axis(ax, groups, labels=True, show_ticks=True):
    """Vạch ngăn giữa các nhóm; dưới trục là ngoặc mảnh và tên nhóm."""
    for _, first, _ in groups[1:]:
        ax.axvline(first - 0.5, color="#b0b0b0", linewidth=0.6, zorder=1)
    if not show_ticks:
        ax.tick_params(axis="x", which="both", length=0, labelbottom=False)
    if not labels:
        return
    # Vị trí ngoặc tính theo cỡ chữ của nhãn cột để không cắt qua nhãn khi chữ to.
    label_h = style.TEXT_SIZE * 1.25 if show_ticks else 0.0
    under = 4 + label_h + 3
    base = blended_transform_factory(ax.transData, ax.transAxes)
    line = offset_copy(base, fig=ax.figure, y=-under, units="points")
    text = offset_copy(base, fig=ax.figure, y=-under - 3, units="points")
    tick = offset_copy(base, fig=ax.figure, y=-under + 2.5, units="points")
    for name, first, last in groups:
        left, right = first - 0.42, last + 0.42
        for x0, x1, transform in ((left, right, line), (left, left, None), (right, right, None)):
            if transform is None:
                ax.add_line(Line2D([x0, x1], [0, 0], transform=tick, color=style.INK_MUTED,
                                   linewidth=0.6, clip_on=False))
                ax.add_line(Line2D([x0, x1], [0, 0], transform=line, color=style.INK_MUTED,
                                   linewidth=0.6, clip_on=False))
                continue
            ax.add_line(Line2D([x0, x1], [0, 0], transform=transform, color=style.INK_MUTED,
                               linewidth=0.6, clip_on=False))
        ax.text((first + last) / 2, 0, name, transform=text, ha="center", va="top",
                fontsize=style.FONT_SIZE, color=style.INK)


def draw_rows(axes, table: pd.DataFrame, axis: Axis, ylabel: str, row: Row, marked=(),
              titles=True, ylabel_rows=None, headroom=1.45):
    """Vẽ các hàng điều kiện mạng của một cặp thiết bị lên `axes` có sẵn."""
    spec = axis.spec
    protocols = [p for p in data.PROTOCOLS if p in set(table["protocol"])]
    every = {(r.protocol, r.category): None for r in table.itertuples()}
    slot = charts.slot_width(spec.categories, protocols, every)
    lookups = []
    for ax, condition in zip(axes, row.conditions):
        part = table[(table["testbed"] == row.key) & (table["condition"] == condition)]
        lookups.append({(x.protocol, x.category): (x.mean_ms, x.ci_low, x.ci_high)
                        for x in part.itertuples()})
        if titles and condition != "real":
            ax.set_title(CONDITION_TITLES.get(condition, condition), pad=3)
    ticks = list(spec.category_labels)
    if row.key == "agent" and marked and not axis.show_ticks:
        axis = Axis(spec, tuple((name + TOOL_CALL_MARK if spec.categories[first] in marked else name,
                                 first, last) for name, first, last in axis.groups),
                    show_ticks=False)
    if row.key == "agent" and marked:
        ticks = [t + TOOL_CALL_MARK if spec.categories[i] in marked else t
                 for i, t in enumerate(ticks)]
    charts.draw_bar_panels(axes, lookups, spec.categories, ticks, protocols, slot, headroom,
                           ylabel)
    for index, ax in enumerate(axes):
        show = ylabel_rows is None or index in ylabel_rows
        ax.set_ylabel(ylabel if show else "")
        _group_axis(ax, axis.groups, show_ticks=axis.show_ticks)
        for inset in ax.child_axes:
            _group_axis(inset, axis.groups, labels=False, show_ticks=axis.show_ticks)
    if row.key == "agent" and marked:
        for ax, lookup in zip(axes, lookups):
            values = {charts._fmt(lookup[k][0]) for k in lookup if k[1] in marked}
            for target in [ax] + list(ax.child_axes):
                for text in target.texts:
                    if text.get_text() in values:
                        text.set_text(text.get_text() + TOOL_CALL_MARK)
                        text.set_fontstyle("italic")
    return protocols


def figure(table: pd.DataFrame, axis: Axis, ylabel: str, row: Row, marked=()):
    """Một cặp thiết bị: mỗi điều kiện mạng một hàng rộng hết trang, trục y chung."""
    rows = len(row.conditions)
    extra = (0.42 if axis.show_ticks else 0.16) if axis.groups else 0.0
    # Cùng bề rộng cho mọi workload: trong bài, mỗi panel (a)-(d) chiếm nửa trang.
    width = style.DOUBLE_COLUMN
    fig, axes = plt.subplots(rows, 1, figsize=(width,
                                               (1.95 + extra) * rows + 0.5), squeeze=False)
    protocols = draw_rows([a[0] for a in axes], table, axis, ylabel, row, marked)
    style.top_legend(fig, style.protocol_handles(protocols))
    fig.tight_layout(h_pad=0.8)
    return fig


def save(table: pd.DataFrame, fig, stem: Path) -> None:
    stem.parent.mkdir(parents=True, exist_ok=True)
    rounded = table.copy()
    for column in ("mean_ms", "ci_low", "ci_high"):
        rounded[column] = rounded[column].round(2)
    rounded.to_csv(f"{stem}.csv", index=False, float_format="%.2f")
    WRITTEN.append(f"{stem}.csv")
    if fig is not None:
        WRITTEN.extend(style.save(fig, stem))


FILE_KEYS = {"pi-pi": "pi_to_pi_lan", "pi-pc-lan": "pi_to_pc_lan", "pi-aws": "pi_to_cloud_internet",
             "agent": "agent_pc_to_pi_lan"}


def save_all(table, axis, ylabel, folder, name, marked=(), rows=ROWS):
    """Một CSV cho cả workload, một hình cho mỗi cặp thiết bị."""
    stem = OUT / folder / name
    save(table, None, stem)
    for row in rows:
        fig = figure(table, axis, ylabel, row, marked)
        WRITTEN.extend(style.save(fig, OUT / folder / f"{name}_{FILE_KEYS[row.key]}"))


def main() -> int:
    style.apply()
    for workload in ("w1", "w2", "w3"):
        units = frames(workload)
        rows = ROWS
        if workload == "w1":
            # W1-S1 của agent chạy client gốc, không có độ trễ lệnh: hàng agent dùng
            # thời gian tool call (bên dưới).
            units = units[units["testbed"] != "agent"]
            rows = tuple(r for r in ROWS if r.key != "agent")
        table = mean_table(units)
        table["metric"] = "native_latency_ms"
        save_all(table, multi_stream_axis(workload), YLABEL[workload], f"{workload}-fig",
                 f"{workload}_streams_mean", rows=rows)
    agent_row = next(r for r in ROWS if r.key == "agent")
    for workload, source in (("w1", w1_agent_tool_calls), ("w2", w2_agent_tool_calls)):
        tool = mean_table(source())
        tool["metric"] = "tool_call_per_stream_ms"
        save(tool, figure(tool, multi_stream_axis(workload), "Tool-call time (ms)", agent_row),
             OUT / f"{workload}-fig" / f"{workload}_tool_call_mean_{FILE_KEYS['agent']}")
    w4 = mean_table(w4_frames())
    w4["metric"] = w4["category"].str.split("#").str[1].map(W4_METRIC)
    save_all(w4, W4_STREAMS, "Latency (ms)", "w4-fig", "w4_streams_mean")
    print(f"đã ghi {len(WRITTEN)} tệp")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
