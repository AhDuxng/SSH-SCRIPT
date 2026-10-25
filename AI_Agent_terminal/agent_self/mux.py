#!/usr/bin/env python3
"""`mux`: công cụ dòng lệnh để agent tự mở MỘT connection MỚI với N stream, làm đúng MỘT
đơn vị công việc của workload gốc trên mọi stream cùng lúc, rồi đóng connection.

    mux w1 <ssh|ssh3> --streams N '<lệnh W1>'
    mux w2 <ssh|ssh3|mosh> --streams N
    mux w3 <ssh|ssh3|mosh> --streams N --editor <vim|nano> --line K
    mux w4 <ssh|ssh3> --scenario <CMD|OUTPUT|MIX> --editor <vim|nano> --line K

Mỗi lần gọi = một vòng "nối → làm → ngắt", như một lần `ssh host 'lệnh'` ở W1-S1. SSH3 không
có lệnh gốc nào mở nhiều stream trên một connection, và W2/W3/W4 cần phép đo gốc (đủ nội
dung, độ trễ từng phím, tải nền) nên phải qua cầu nối này. `mux` KHÔNG tự đo gì mới: nó gọi
đúng mã gốc (không sửa dòng nào):

- w1: `w1-mux-tt/src/stream_adapter.py::open_direct_w1_connection` + `DirectCoordinator.execute`
      (marker START/DONE, `latency_ms`), mọi stream thả cùng lúc qua một barrier.
- w2: `w2-mux-tt/src/trial.py::run_trial` với 1 mẫu mỗi stream (barrier mỗi mẫu, kiểm đủ
      byte/dòng/SHA-256; Mosh dựng lại màn hình 4096×128 như gốc).
- w3: `w3-mux-tt/src/trial.py::run_trial` với probe = dòng K của probe gốc (từng phím, nhịp
      0,2 s, echo từng phím, barrier giữa các stream).
- w4: `w4-mux-tt/src/trial.py::run_trial` với probe = dòng K (editor + tải nền gốc, lưu tệp
      và kiểm nội dung cuối).

Cấu hình = `$MUX_CONFIG` (transport, máy đích) + `params/wN.env` (tham số gốc của workload).
Số liệu chi tiết ghi JSON Lines vào `$MUX_LOG`, gắn `$W_CALL_NO` và `$MUX_TAG`.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_DIR = HERE.parent                  # AI_Agent_terminal (cạnh stream_mux)
REPO_DIR = PROJECT_DIR.parent
sys.path.insert(0, str(REPO_DIR))

from AI_Agent_terminal.agent_self.clock import mono_ns  # noqa: E402

STARTED_NS = mono_ns()


def parse_env(path: Path) -> dict:
    values: dict = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_cfg(workload: str) -> dict:
    cfg = parse_env(Path(os.environ["MUX_CONFIG"]))
    cfg.update(parse_env(HERE / "params" / f"{workload}.env"))   # tham số gốc thắng
    # W1/W2: mỗi lần gọi là một connection mới, không warm-up (như một lần `ssh host 'lệnh'`).
    # W3/W4 GIỮ warm-up gốc: editor phải vẽ xong và con trỏ về gốc trước phím đầu (đã đo:
    # warm-up 0 thì phím đầu W4 timeout vì con trỏ còn ở thanh trạng thái nano).
    if workload in ("w1", "w2"):
        cfg["WARMUP_SECONDS"] = cfg.get("AGENT_SELF_WARMUP_SECONDS", "0")
    cfg["LIVE_PROGRESS"] = "0"
    cfg["PROBE_TEXT_FILE"] = str(REPO_DIR / f"{workload}-mux-tt" / "payloads" / "probe_text.c")
    if workload == "w2":
        cfg["PAYLOAD_DIR"] = str(HERE / "payloads" / "w2")
        cfg["SAMPLES_PER_STREAM_PER_TRIAL"] = "1"
    if workload == "w4":
        cfg["PAYLOAD_DIR"] = str(HERE / "payloads" / "w4")
        # Giữ stream sau khi in nội dung cuối; chỉ cần > FINAL_OUTPUT_TIMEOUT (W4 không có Mosh).
        cfg.setdefault("FINAL_OUTPUT_HOLD_SECONDS", "5")
    return cfg


def trial_dict(scenario: str, protocol: str, streams: int, editor: str = "") -> dict:
    tag = os.environ.get("MUX_TAG", "mux")
    call = int(os.environ.get("W_CALL_NO", "0") or 0)
    trial_id = f"{tag}_c{call:03d}"
    row = {"run_id": os.environ.get("MUX_RUN_ID", "run"),
           "block_id": int(os.environ.get("MUX_BLOCK", "1") or 1),
           "trial_order": int(os.environ.get("MUX_ORDER", "1") or 1),
           "trial_id": trial_id, "trial_tag": trial_id, "protocol": protocol,
           "scenario": scenario, "stream_count": streams, "logical_workload_count": streams}
    if editor:
        row["editor"] = editor
    return row


class SubProbe:
    """Một dòng của probe gốc, giữ nguyên chỉ số từng ký tự (ProbeItem gốc)."""

    def __init__(self, source, line: int):
        self._items = [item for item in source.items() if item.line == line]
        if not self._items:
            raise SystemExit(f"mux: probe không có dòng {line}")
        self.text = "".join(item.character for item in self._items)
        self.data = self.text.encode("utf-8")

    def items(self):
        return iter(self._items)


class Log:
    def __init__(self):
        self.path = os.environ.get("MUX_LOG", "")
        self.base = {"session_tag": os.environ.get("MUX_TAG", ""),
                     "call_no": int(os.environ.get("W_CALL_NO", "0") or 0)}

    def write(self, kind: str, rows) -> None:
        if not self.path:
            return
        with open(self.path, "a", encoding="utf-8") as handle:
            for row in rows:
                handle.write(json.dumps({"kind": kind, **self.base, **row},
                                        ensure_ascii=False, default=str) + "\n")


def audit_fields(audit) -> dict:
    if audit is None:
        return {}
    if not isinstance(audit, dict):
        audit = audit.to_dict()
    return {"connection_valid": int(bool(audit.get("valid"))),
            "socket_count": audit.get("socket_count", ""),
            "opened_streams": audit.get("stream_count", ""),
            "unique_transport_streams": len({v for v in audit.get("stream_ids", {}).values() if v}),
            "conversation_count": len(audit.get("conversation_ids", [])),
            "audit_note": str(audit.get("note", ""))[:300]}


# ---------------------------------------------------------------- W1
def run_w1(args, log: Log) -> int:
    from AI_Agent_terminal import sources
    w1 = sources.load("w1")
    cfg = load_cfg("w1")
    os.chdir(PROJECT_DIR)              # SSH3_MUX_BIN tương đối "../stream_mux/bin/…"
    scenario = {1: "W1-S1", 2: "W1-S2", 4: "W1-S4"}.get(args.streams, f"W1-S{args.streams}")
    trial = trial_dict(scenario, args.protocol, args.streams)
    roles = [f"command_{index}" for index in range(args.streams)]
    timeout = float(cfg.get("COMMAND_TIMEOUT", "30"))
    t_open0 = mono_ns()
    connection = w1.stream_adapter.open_direct_w1_connection(cfg, args.protocol, roles,
                                                             trial["trial_tag"])
    rows, rc, note = [], 0, ""
    t_open1 = t_work1 = t_open0
    try:
        streams = connection.open(float(cfg.get("STREAM_READY_TIMEOUT", "20")))
        t_open1 = mono_ns()
        barrier = threading.Barrier(len(roles))
        results: dict = {}

        def one(index: int, role: str) -> None:
            barrier.wait(30)
            start = mono_ns()
            try:
                result = streams[role].execute(f"{trial['trial_id']}:{role}", args.command, timeout)
                results[role] = ("completed", result, start, mono_ns(), "")
            except Exception as exc:          # TimeoutError / RuntimeError của primitive gốc
                results[role] = ("timeout" if isinstance(exc, TimeoutError) else "failure",
                                 None, start, mono_ns(), repr(exc)[:200])

        threads = [threading.Thread(target=one, args=(i, r)) for i, r in enumerate(roles)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        t_work1 = mono_ns()
        spans = [(v[2], v[3]) for v in results.values()]
        for index, role in enumerate(roles):
            status, result, start, end, err = results[role]
            overlap = int(any(a < end and b > start for j, (a, b) in enumerate(spans)
                              if j != index))
            row = {**trial, "stream_role": role, "stream_index": index, "command": args.command,
                   "status": status, "note": err, "start_mono_ns": start, "end_mono_ns": end,
                   "overlaps_other_stream": overlap}
            if result is not None:
                row.update({"latency_ms": f"{result['latency_ms']:.3f}",
                            "exit_code": result["exit_code"], "bytes": len(result["stdout"]),
                            "output_complete": int(bool(result.get("output_complete"))),
                            "output_verifiable": int(bool(result.get("output_verifiable")))})
            else:
                rc = 1
            rows.append(row)
    except Exception as exc:
        rc, note = 2, repr(exc)[:300]
    finally:
        try:
            connection.close()
        except Exception:
            pass
    t_close1 = mono_ns()
    log.write("w1_streams", rows)
    log.write("connections", [{**trial, **audit_fields(connection.audit),
                               **timing(t_open0, t_open1, t_work1, t_close1), "rc": rc,
                               "note": note}])
    print(f"w1 {args.protocol} streams={args.streams} rc={rc} "
          + " ".join(f"{r['stream_role']}={r.get('latency_ms', r['status'])}" for r in rows))
    return rc


def timing(t_open0: int, t_open1: int, t_work1: int, t_close1: int) -> dict:
    return {"t_process_start_ns": STARTED_NS, "t_open_start_ns": t_open0,
            "t_open_end_ns": t_open1, "t_work_end_ns": t_work1, "t_close_end_ns": t_close1,
            "startup_ms": f"{(t_open0 - STARTED_NS) / 1e6:.3f}",
            "open_ms": f"{(t_open1 - t_open0) / 1e6:.3f}",
            "work_ms": f"{(t_work1 - t_open1) / 1e6:.3f}",
            "close_ms": f"{(t_close1 - t_work1) / 1e6:.3f}"}


# ---------------------------------------------------------------- W2
def run_w2(args, log: Log) -> int:
    from AI_Agent_terminal import sources
    w2 = sources.load("w2")
    cfg = load_cfg("w2")
    os.chdir(PROJECT_DIR)
    scenario = {1: "W2-S1", 2: "W2-S2", 4: "W2-S4"}.get(args.streams, f"W2-S{args.streams}")
    trial = trial_dict(scenario, args.protocol, args.streams)
    payloads = w2.run_w2.load_payloads(Path(cfg["PAYLOAD_DIR"]))
    t0 = mono_ns()
    transfers, stream_rows, trial_row, audit = w2.trial.run_trial(
        cfg, trial, payloads, w2.stream_adapter.open_direct_w2_connection)
    t1 = mono_ns()
    log.write("w2_transfers", transfers)
    log.write("w2_trials", [trial_row])
    log.write("connections", [{**trial, **audit_fields(audit), "t_process_start_ns": STARTED_NS,
                               "t_open_start_ns": t0, "t_close_end_ns": t1,
                               "setup_ms": trial_row.get("setup_ms", ""),
                               "work_ms": trial_row.get("workload_elapsed_ms", ""),
                               "rc": 0 if trial_row.get("status") != "trial_unavailable" else 2,
                               "note": str(trial_row.get("note", ""))[:300]}])
    ok = trial_row.get("status") != "trial_unavailable"
    print(f"w2 {args.protocol} streams={args.streams} status={trial_row.get('status')} "
          + " ".join(f"s{t['stream_index']}={t.get('completion_latency_ms') or t['status']}"
                     f"/{t.get('content_coverage_pct')}%" for t in transfers))
    return 0 if ok else 2


# ---------------------------------------------------------------- W3
def run_w3(args, log: Log) -> int:
    from AI_Agent_terminal import sources
    w3 = sources.load("w3")
    cfg = load_cfg("w3")
    os.chdir(PROJECT_DIR)
    scenario = {1: "W3-I1", 2: "W3-I2", 4: "W3-I4"}.get(args.streams, f"W3-I{args.streams}")
    trial = trial_dict(scenario, args.protocol, args.streams, args.editor)
    probe = SubProbe(w3.probe.ProbeSource(cfg["PROBE_TEXT_FILE"]), args.line)
    t0 = mono_ns()
    key_rows, stream_rows, trial_row, audit_rows = w3.trial.run_trial(cfg, trial, probe)
    t1 = mono_ns()
    log.write("w3_keystrokes", key_rows)
    log.write("w3_trials", [trial_row])
    log.write("connections", [{**trial, "connection_valid": trial_row.get("connection_valid"),
                               "socket_count": trial_row.get("socket_count"),
                               "opened_streams": trial_row.get("opened_transport_streams"),
                               "unique_transport_streams": trial_row.get("unique_transport_streams"),
                               "conversation_count": trial_row.get("conversation_count"),
                               "t_process_start_ns": STARTED_NS, "t_open_start_ns": t0,
                               "t_close_end_ns": t1, "setup_ms": trial_row.get("setup_ms"),
                               "work_ms": trial_row.get("workload_elapsed_ms"),
                               "rc": 0 if trial_row.get("ready_streams") else 2,
                               "note": str(trial_row.get("note", ""))[:300]}])
    done = trial_row.get("completed_keystrokes")
    print(f"w3 {args.protocol} {args.editor} streams={args.streams} line={args.line} "
          f"keys={done}/{trial_row.get('expected_keystrokes')} status={trial_row.get('status')}")
    return 0 if trial_row.get("ready_streams") else 2


# ---------------------------------------------------------------- W4
def run_w4(args, log: Log) -> int:
    from AI_Agent_terminal import sources
    w4 = sources.load("w4")
    cfg = load_cfg("w4")
    os.chdir(PROJECT_DIR)
    scenario = f"W4-{args.scenario}"
    roles = w4.trial.roles_for(scenario)
    trial = trial_dict(scenario, args.protocol, len(roles), args.editor)
    probe = SubProbe(w4.probe.ProbeSource(cfg["PROBE_TEXT_FILE"]), args.line)
    t0 = mono_ns()
    key_rows, background_rows, stream_rows, trial_row, audit_rows = w4.trial.run_trial(
        cfg, trial, probe)
    t1 = mono_ns()
    log.write("w4_keystrokes", key_rows)
    log.write("w4_background", background_rows)
    log.write("w4_trials", [trial_row])
    log.write("connections", [{**trial, "connection_valid": trial_row.get("connection_valid"),
                               "socket_count": trial_row.get("socket_count"),
                               "opened_streams": trial_row.get("opened_transport_streams"),
                               "unique_transport_streams": trial_row.get("unique_transport_streams"),
                               "conversation_count": trial_row.get("conversation_count"),
                               "t_process_start_ns": STARTED_NS, "t_open_start_ns": t0,
                               "t_close_end_ns": t1, "setup_ms": trial_row.get("setup_ms"),
                               "work_ms": trial_row.get("workload_elapsed_ms"),
                               "rc": 0 if trial_row.get("ready_workloads") else 2,
                               "note": str(trial_row.get("note", ""))[:300]}])
    print(f"w4 {args.protocol} {args.editor} {args.scenario} line={args.line} "
          f"keys={trial_row.get('completed_keystrokes')}/{trial_row.get('expected_keystrokes')} "
          f"background={trial_row.get('background_completed_samples')}/"
          f"{trial_row.get('background_samples')} status={trial_row.get('status')}")
    return 0 if trial_row.get("ready_workloads") else 2


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="mux")
    sub = parser.add_subparsers(dest="workload", required=True)
    p1 = sub.add_parser("w1")
    p1.add_argument("protocol", choices=("ssh", "ssh3"))
    p1.add_argument("--streams", type=int, required=True)
    p1.add_argument("command")
    p2 = sub.add_parser("w2")
    p2.add_argument("protocol", choices=("ssh", "ssh3", "mosh"))
    p2.add_argument("--streams", type=int, required=True)
    p3 = sub.add_parser("w3")
    p3.add_argument("protocol", choices=("ssh", "ssh3", "mosh"))
    p3.add_argument("--streams", type=int, required=True)
    p3.add_argument("--editor", choices=("vim", "nano"), required=True)
    p3.add_argument("--line", type=int, required=True)
    p4 = sub.add_parser("w4")
    p4.add_argument("protocol", choices=("ssh", "ssh3"))
    p4.add_argument("--scenario", choices=("CMD", "OUTPUT", "MIX"), required=True)
    p4.add_argument("--editor", choices=("vim", "nano"), required=True)
    p4.add_argument("--line", type=int, required=True)
    args = parser.parse_args(argv[1:])
    log = Log()
    return {"w1": run_w1, "w2": run_w2, "w3": run_w3, "w4": run_w4}[args.workload](args, log)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
