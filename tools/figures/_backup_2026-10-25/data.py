"""Đọc kết quả W1–W4 trong `pi_runs_LAN/{low,medium,high}` và tính thống kê.

Mọi hình đều lấy số từ đây, nên quy tắc chọn mẫu chỉ được viết một lần:

* độ trễ chỉ tính trên đơn vị có giá trị đo (lệnh, lần truyền, phím đã hiện);
  đơn vị timeout không có độ trễ và được báo ở hình độ hoàn thành;
* phân vị dùng nội suy tuyến tính, đúng như `harness/statistics.py::percentile`;
* khoảng tin cậy 95 % là bootstrap theo cụm trial: các phím hay lệnh trong
  cùng một trial không độc lập với nhau, nên lấy lại mẫu theo trial chứ không
  theo từng đơn vị.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[2]
PROFILES = ("low", "medium", "high")
PROTOCOLS = ("ssh3", "ssh", "mosh")
STATS = ("mean", "median", "p95")
BOOTSTRAP_ROUNDS = 1000
SEED = 20261002
STRATUM = "stratum"  # cột tầng (editor) cho bootstrap phân tầng ở W3/W4


@dataclass(frozen=True)
class Workload:
    key: str
    units_file: str
    value: str
    categories: tuple[str, ...]
    category_labels: tuple[str, ...]
    unit_name: str


WORKLOADS = {
    "w1": Workload("w1", "samples.csv", "latency_ms",
                   ("W1-S1", "W1-S2", "W1-S4"), ("1 stream", "2 streams", "4 streams"),
                   "command"),
    "w2": Workload("w2", "transfers.csv", "completion_latency_ms",
                   ("W2-S1", "W2-S2", "W2-S4"), ("1 stream", "2 streams", "4 streams"),
                   "transfer"),
    "w3": Workload("w3", "keystrokes.csv", "latency_ms",
                   ("W3-I1", "W3-I2", "W3-I4"), ("1 stream", "2 streams", "4 streams"),
                   "keystroke"),
    "w4": Workload("w4", "keystrokes.csv", "latency_ms",
                   ("W4-CMD", "W4-OUTPUT", "W4-MIX"), ("CMD", "OUTPUT", "MIX"),
                   "keystroke"),
}


def results_dir(workload: str, profile: str) -> Path:
    return REPO / f"{workload}-mux-tt" / "pi_runs_LAN" / profile / "results"


def read(workload: str, name: str) -> pd.DataFrame:
    frames = []
    for profile in PROFILES:
        frame = pd.read_csv(results_dir(workload, profile) / name, low_memory=False)
        frame.insert(0, "profile", profile)
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def units(workload: str) -> pd.DataFrame:
    """Một dòng cho mỗi đơn vị đo, kèm cờ hoàn thành và đầy đủ đã chuẩn hoá."""
    spec = WORKLOADS[workload]
    frame = read(workload, spec.units_file)
    frame["value"] = pd.to_numeric(frame[spec.value], errors="coerce")
    if workload == "w2":
        # Lượt truyền thiếu nội dung (partial) không có thời gian hoàn tất thật;
        # harness cũng loại chúng khỏi completion_*_ms.
        frame.loc[frame["status"] != "completed", "value"] = np.nan
    if workload in ("w3", "w4"):
        # Phím bị kẹt (stall) vẫn hiện ra, chỉ chậm quá ngưỡng; cột `completed`
        # của harness tính nó là hoàn thành, đúng như keystroke_completion_rate.
        frame["is_completed"] = frame["completed"].astype(int) == 1
    else:
        frame["is_completed"] = frame["status"] == "completed"
    return frame


def setups(workload: str) -> pd.DataFrame:
    frame = read(workload, "trials.csv")
    frame["value"] = pd.to_numeric(frame["setup_ms"], errors="coerce")
    return frame


def percentile95(values: np.ndarray) -> float:
    return float(np.percentile(values, 95, method="linear"))


STAT_FUNCS = {"mean": np.mean, "median": np.median, "p95": percentile95}


def stat_with_ci(frame: pd.DataFrame, stat: str, cluster: str = "trial_id"):
    """(giá trị, cận dưới, cận trên, số mẫu) hoặc None khi không có mẫu."""
    frame = frame[np.isfinite(frame["value"])]
    if frame.empty:
        return None
    func = STAT_FUNCS[stat]
    values = frame["value"].to_numpy(float)
    point = float(func(values))
    # Lấy lại mẫu theo cụm (trial hoặc phiên). Nếu khung dữ liệu có cột `stratum`
    # (W3/W4: editor), lấy lại mẫu RIÊNG trong từng tầng, giữ đúng số trial của
    # mỗi editor (5 Vim + 5 Nano) thay vì gộp 10 trial lại. Với một tầng, kết quả
    # giống hệt cách cũ.
    if STRATUM in frame.columns and frame[STRATUM].nunique() > 1:
        strata = [[g.to_numpy(float) for _, g in part.groupby(cluster)["value"]]
                  for _, part in frame.groupby(STRATUM, sort=True)]
    else:
        strata = [[g.to_numpy(float) for _, g in frame.groupby(cluster)["value"]]]
    rng = np.random.default_rng(SEED)
    draws = np.empty(BOOTSTRAP_ROUNDS)
    for index in range(BOOTSTRAP_ROUNDS):
        picked = []
        for groups in strata:
            pick = rng.integers(0, len(groups), len(groups))
            picked.extend(groups[i] for i in pick)
        draws[index] = func(np.concatenate(picked))
    low, high = np.percentile(draws, [2.5, 97.5])
    return point, float(low), float(high), int(values.size)


def summary_table(frame: pd.DataFrame, keys=("profile", "protocol", "scenario"),
                  cluster: str = "trial_id") -> pd.DataFrame:
    rows = []
    for key, group in frame.groupby(list(keys)):
        for stat in STATS:
            result = stat_with_ci(group, stat, cluster)
            if result is None:
                continue
            point, low, high, n = result
            rows.append(dict(zip(keys, key), stat=stat, value=point,
                             ci_low=low, ci_high=high, n=n))
    return pd.DataFrame(rows)


def completion_table(workload: str) -> pd.DataFrame:
    """Tỉ lệ hoàn thành, phân rã trạng thái và độ đầy đủ theo cấu hình."""
    frame = units(workload)
    rows = []
    for (profile, protocol, scenario), group in frame.groupby(
            ["profile", "protocol", "scenario"]):
        n = len(group)
        row = dict(profile=profile, protocol=protocol, scenario=scenario, units=n,
                   completion_pct=100 * group["is_completed"].mean())
        status = group["status"]
        row["completed_pct"] = 100 * (status == "completed").mean()
        row["stalled_pct"] = 100 * (status == "stall").mean()
        row["partial_pct"] = 100 * (status == "partial").mean()
        row["timeout_pct"] = 100 * (status == "timeout").mean()
        # Trạng thái còn lại (nếu có); tính bằng đếm chứ không bằng phép trừ để
        # không sinh ra -0.00 do sai số dấu phẩy động.
        row["other_pct"] = 100 * (~status.isin(["completed", "stall", "partial",
                                                 "timeout"])).mean()
        row["completeness_pct"] = completeness(workload, group)
        rows.append(row)
    table = pd.DataFrame(rows)
    if workload == "w4":
        table = table.drop(columns="completeness_pct").merge(
            w4_completeness(), on=["profile", "protocol", "scenario"], how="left")
    return table


def completeness(workload: str, group: pd.DataFrame) -> float:
    """NaN nghĩa là workload hoặc giao thức đó không kiểm được nội dung."""
    if workload == "w1":
        verifiable = group[group["output_verifiable"].astype(int) == 1]
        if verifiable.empty:
            return float("nan")
        return 100 * (verifiable["output_complete"].astype(int) == 1).mean()
    if workload == "w2":
        return 100 * (group["output_complete"].astype(int) == 1).mean()
    return float("nan")


def w4_completeness() -> pd.DataFrame:
    """W4 kiểm tệp lưu ra mỗi trial, nằm ở stream tương tác của streams.csv."""
    streams = read("w4", "streams.csv")
    streams = streams[streams["stream_role"] == "interactive_0"]
    table = (streams.groupby(["profile", "protocol", "scenario"])["complete_outputs"]
             .apply(lambda s: 100 * (s.astype(int) == 1).mean())
             .rename("completeness_pct").reset_index())
    return table


# W4 không có kịch bản nhiều stream gõ phím; kết nối nhiều stream của nó là MIX:
# một stream gõ phím và hai stream tải nền. Ba stream này là "hàng W4" của các
# hình theo từng stream. Phím: mọi phím có độ trễ (kể cả kẹt); tải nền: thao tác
# hoàn tất, đúng như background_summary của harness.
W4_MIX_STREAMS = Workload("w4mix", "", "", ("interactive", "command", "output"),
                          ("Keystroke", "Command", "Output"), "unit")


def w4_mix_streams(keystrokes: pd.DataFrame, background: pd.DataFrame) -> pd.DataFrame:
    keys = keystrokes[keystrokes["scenario"] == "W4-MIX"].copy()
    keys["scenario"] = "interactive"
    bg = background[(background["scenario"] == "W4-MIX") &
                    (background["status"] == "completed")].copy()
    bg["value"] = pd.to_numeric(bg["completion_latency_ms"], errors="coerce")
    bg["scenario"] = bg["stream_role"].str.replace("_0", "", regex=False)
    return pd.concat([keys, bg], ignore_index=True)
