#!/usr/bin/env python3
"""Danh sách "đơn vị" (thí nghiệm × profile × đường) và các ô dự kiến của mỗi đơn vị.

    python3 units_v2.py <path_label|agent> <file danh sách run_info.json đã có>  -> in thư mục các đơn vị ĐÃ ĐỦ

collect_v2.sh chỉ kéo về Mac những đơn vị đã đủ mọi ô, để không kéo dữ liệu dở dang.
"""
import sys

W2 = ["W2-S1", "W2-S2", "W2-S4"]
W13 = ["W1-S1", "W1-S2", "W1-S4", "W3-I1", "W3-I2", "W3-I4"]


def units(path: str) -> dict[str, list[str]]:
    u: dict[str, list[str]] = {}
    if path == "agent":
        for p in ("low", "medium", "high"):
            u[f"path2_second_agent/AI_agent/{p}"] = [f"path2_second_agent/AI_agent/{p}/{w}" for w in ("w1", "w2", "w3", "w4")]
        return u
    emulated = path != "path3_cloud"
    profiles = ["low", "medium", "high"] if emulated else ["none"]
    tag = (lambda p: p) if emulated else (lambda p: "real_internet")
    b = path
    for p in profiles:
        e4 = f"{b}/E4_timer_recovery_per_socket_{tag(p)}"
        u[e4] = [f"{e4}/{s}/{c}" for s in W13 for c in ("ssh", "ssh3_qlog")]
        u[f"{b}/Q_qlog_W2/*/{p}"] = [f"{b}/Q_qlog_W2/{s}/{p}" for s in W2]
        u[f"{b}/E2_ssh_tcp_info/{p}"] = [f"{b}/E2_ssh_tcp_info/{p}/{s}" for s in W2]
        u[f"{b}/W4_interactive_under_load/{p}"] = [f"{b}/W4_interactive_under_load/{p}/{c}" for c in ("ssh", "ssh3", "ssh3_qlog")]
    e3 = f"{b}/E3_cpu_per_core_{'low' if emulated else 'real_internet'}"
    u[e3] = [f"{e3}/{s}/{c}" for s in W2 for c in ("ssh", "ssh3")]
    if emulated:
        a = f"{b}/E1_loss_only_no_jitter/medium_jitter4ms_loss1.5_control"
        u[a] = [f"{a}/{s}/latency_ssh_vs_ssh3" for s in W2]
        n = f"{b}/E1_loss_only_no_jitter/nojitter_loss1.5"
        u[n] = [f"{n}/{s}/{c}" for s in W2 for c in ("latency_ssh_vs_ssh3", "qlog_ssh3")]
    return u


def main() -> int:
    path, listing = sys.argv[1], sys.argv[2]
    done = {line.strip().lstrip("./").removesuffix("/run_info.json") for line in open(listing) if line.strip()}
    for name, cells in units(path).items():
        if all(c in done for c in cells):
            for c in cells:          # in từng ô để rsync --files-from kéo đúng phần đã đủ
                print(c)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
