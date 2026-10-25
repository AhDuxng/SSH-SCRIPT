#!/usr/bin/env python3
"""Chiến dịch "agent tự nối": `python3 agent_self/run.py <w1|w2|w3|w4> config.env`.

Ma trận = `harness.experiment.build_matrix` với đúng kịch bản của workload gốc; Mosh tự bị
loại khỏi kịch bản nhiều stream bởi `stream_mux/capability.py` (W4 không có Mosh, như gốc).
Lịch = `build_schedule` (randomized complete blocks), 5 trial mặc định.

Mỗi phiên (một agent, một prompt):
1. Khởi động tiến trình agent, chờ nó báo `ready`.
2. Giải phóng rồi nạp lại model (ngoài phép đo).
3. Gửi yêu cầu, ghi `c_request` ngay trước khi ghi stdin của agent.
4. Chờ `result`. Mỗi tool call của agent là một vòng "nối → làm → ngắt".

Kết quả (nối thêm, chạy rải ngày bằng TRIAL_RANGE):
  agents.csv       mỗi phiên: t_receive_ms, t_complete_ms, api/tool/other, độ tin cậy agent
  calls.csv        mỗi tool call: lệnh, t_tool_ms (nối + làm + ngắt), think_ms, rc
  llm.csv          mỗi request tới model
  connections.csv  mỗi lần `mux` (W1-S2/S4, W2, W3, W4): open/work/close, bằng chứng multiplex
  <wN>_*.csv       dòng số liệu theo schema GỐC của workload (độ trễ stream, transfer, phím, tải nền)
  sessions.csv     tổng kết phiên
"""

from __future__ import annotations

import csv
import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT_DIR = HERE.parent
REPO_DIR = PROJECT_DIR.parent
sys.path.insert(0, str(REPO_DIR))

from harness import provenance, telemetry  # noqa: E402
from harness.experiment import (  # noqa: E402
    DEFAULT_TRIALS_PER_CONFIGURATION, Scenario, build_matrix, build_schedule, render_matrix,
)
from AI_Agent_terminal import sources  # noqa: E402
from AI_Agent_terminal.agent_self.clock import mono_ns  # noqa: E402
from AI_Agent_terminal.agent_self.prompts import (  # noqa: E402
    SYSTEM_PROMPT, answer_pattern, build_plan, build_task_prompt, sha256_template, sha256_text,
)

IDENTITY = ("run_id", "block_id", "trial_order", "session_tag", "workload", "protocol",
            "scenario", "editor", "stream_count")
AGENT_FIELDS = IDENTITY + (
    "commands_expected", "c_request_ns", "received_ns", "result_ns",
    "t_receive_ms", "t_complete_ms", "api_ms", "api_req", "tool_ms", "think_ms_sum",
    "other_ms", "calls", "done", "failed", "rejected", "out_of_order", "nudges", "restarts",
    "context_resets",
    "hallucinated_results", "context_truncated", "batched_extra_calls", "prompt_tokens_max",
    "output_tokens_sum", "sequence_exact", "final_answer", "answer_ok", "done_field_ok",
    "status", "prompt_sha256", "prompt_template_sha256", "model",
)
CALL_FIELDS = IDENTITY + (
    "call_no", "tool", "command", "expected_step", "matched_step", "in_order", "rejected",
    "start_ns", "end_ns", "t_tool_ms", "think_ms", "rc", "bytes", "done_after", "status",
    "note", "raw_arguments",
)
LLM_FIELDS = IDENTITY + ("request", "api_ms", "prompt_tokens", "output_tokens", "tool_calls",
                          "done_reason", "text")
CONNECTION_FIELDS = ("session_tag", "call_no", "trial_id", "protocol", "scenario", "editor",
                     "stream_count", "connection_valid", "socket_count", "opened_streams",
                     "unique_transport_streams", "conversation_count", "t_process_start_ns",
                     "t_open_start_ns", "t_open_end_ns", "t_work_end_ns", "t_close_end_ns",
                     "startup_ms", "open_ms", "work_ms", "close_ms", "setup_ms", "rc",
                     "audit_note", "note")
W1_STREAM_FIELDS = ("session_tag", "call_no", "trial_id", "protocol", "scenario",
                    "stream_count", "stream_role", "stream_index", "command", "latency_ms",
                    "exit_code", "bytes", "output_complete", "output_verifiable",
                    "start_mono_ns", "end_mono_ns", "overlaps_other_stream", "status", "note")
SESSION_FIELDS = IDENTITY + (
    "t_session_ms", "mux_calls", "mux_calls_valid", "socket_count_values",
    "unique_streams_values", "overlap_pct", "status", "note",
)

# Tên workload → (thư mục nguồn, seed gốc, kịch bản, có editor không)
WORKLOADS = {
    "w1": ("W1", 20260811), "w2": ("W2", 20260814), "w3": ("W3", 20260817),
    "w4": ("W4", 20260819),
}


def native_fields() -> dict:
    """Schema GỐC của từng loại dòng số liệu, kèm khoá gắn với phiên/tool call."""
    head = ("session_tag", "call_no")
    w2, w3, w4 = sources.load("w2"), sources.load("w3"), sources.load("w4")
    return {
        "w1_streams": W1_STREAM_FIELDS,
        "w2_transfers": head + tuple(w2.constants.TRANSFER_FIELDS),
        "w2_trials": head + tuple(w2.constants.TRIAL_FIELDS),
        "w3_keystrokes": head + tuple(w3.constants.KEYSTROKE_FIELDS),
        "w3_trials": head + tuple(w3.constants.TRIAL_FIELDS),
        "w4_keystrokes": head + tuple(w4.constants.KEYSTROKE_FIELDS),
        "w4_background": head + tuple(w4.constants.BACKGROUND_FIELDS),
        "w4_trials": head + tuple(w4.constants.TRIAL_FIELDS),
        "connections": CONNECTION_FIELDS,
    }


def scenarios_for(workload: str) -> tuple[list, tuple, tuple]:
    """(Scenario gốc, giao thức hợp lệ, editor) của workload."""
    if workload == "w1":
        w1 = sources.load("w1")
        return ([Scenario(n, c) for n, c in w1.constants.SCENARIOS.items()],
                tuple(w1.constants.PROTOCOLS), ())
    if workload == "w2":
        w2 = sources.load("w2")
        return ([Scenario(n, c) for n, c in w2.constants.SCENARIOS.items()],
                tuple(w2.constants.PROTOCOLS), ())
    if workload == "w3":
        w3 = sources.load("w3")
        return ([Scenario(n, c) for n, c in w3.constants.SCENARIO_STREAMS.items()],
                tuple(w3.constants.PROTOCOLS), tuple(w3.constants.EDITORS))
    w4 = sources.load("w4")
    return ([Scenario(n, len(w4.trial.roles_for(n)), measures_multiplexing=False)
             for n in w4.constants.SCENARIOS],
            tuple(w4.constants.PROTOCOLS), tuple(w4.constants.EDITORS))


def load_config(path: Path) -> dict:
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
    for key in list(values) + ["TRIAL_RANGE", "TRIALS", "RUN_ID", "AGENT_SELF_SCENARIOS",
                               "AGENT_SELF_EDITORS", "AGENT_SELF_TOTAL", "AGENT_SELF_RESULT_DIR",
                               "PROTOCOLS"]:
        if key in os.environ:
            values[key] = os.environ[key]
    return values


def append_rows(path: Path, fields, rows) -> None:
    rows = list(rows)
    if not rows:
        return
    new = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(fields), extrasaction="ignore")
        if new:
            writer.writeheader()
        writer.writerows(rows)


def trial_range(text: str, trials: int) -> list[int]:
    text = (text or "").strip()
    if not text:
        return list(range(1, trials + 1))
    out: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if "-" in part:
            low, high = part.split("-", 1)
            out.update(range(int(low), int(high) + 1))
        elif part:
            out.add(int(part))
    return sorted(item for item in out if 1 <= item <= trials)


def llm_settings(cfg: dict) -> dict:
    return {"base_url": cfg.get("OPENAI_BASE_URL", "http://127.0.0.1:11434"),
            "model": cfg.get("LLM_MODEL", "qwen2.5:3b"), "api": cfg.get("LLM_API", "ollama"),
            "temperature": cfg.get("LLM_TEMPERATURE", "0"), "seed": cfg.get("LLM_SEED", "20260928"),
            "num_ctx": cfg.get("AGENT_SELF_NUM_CTX", "24576"),
            "num_predict": cfg.get("AGENT_SELF_NUM_PREDICT", "1024"),
            "keep_alive": cfg.get("LLM_KEEP_ALIVE", "-1"),
            "timeout": cfg.get("AGENT_SELF_LLM_TIMEOUT_SECONDS", "1200")}


def unload(llm: dict) -> None:
    """Giải phóng model + prompt cache của Ollama trước mỗi phiên (ngoài phép đo).

    Chiến dịch W1 low 2026-09-29: llama-server phình tới 11 GB (prompt cache giữ lại giữa
    các phiên) và bị OOM killer giết hai lần. `keep_alive: 0` trả bộ nhớ, không cần sudo.
    """
    payload = {"model": llm["model"], "keep_alive": 0}
    request = urllib.request.Request(f"{llm['base_url'].rstrip('/')}/api/generate",
                                     data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=60).read()
    except Exception as exc:
        print(f"[WARN] unload Ollama lỗi: {exc!r}", flush=True)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{llm['base_url'].rstrip('/')}/api/ps", timeout=5) as r:
                if not json.loads(r.read().decode()).get("models"):
                    return
        except Exception:
            return
        time.sleep(0.5)


def warm_up(llm: dict) -> None:
    """Nạp model và prefix cache của system prompt; ngoài phép đo."""
    payload = {"model": llm["model"], "stream": False, "keep_alive": -1,
               "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": "Reply with OK."}],
               "options": {"temperature": 0, "num_ctx": int(llm["num_ctx"]), "num_predict": 4}}
    request = urllib.request.Request(f"{llm['base_url'].rstrip('/')}/api/chat",
                                     data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(request, timeout=300).read()
    except Exception as exc:
        print(f"[WARN] warm-up Ollama lỗi: {exc!r}", flush=True)


class AgentHandle:
    """Tiến trình agent và luồng đọc sự kiện của nó."""

    def __init__(self, env: dict, python_bin: str):
        self.events: list[dict] = []
        self.calls: list[dict] = []
        self.ready = threading.Event()
        self.finished = threading.Event()
        self.result: dict = {}
        self.c_request_ns = 0
        self.stderr_tail: list[str] = []
        self.process = subprocess.Popen(
            [python_bin, str(HERE / "agent_proc.py")], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(PROJECT_DIR),
            text=True, bufsize=1)
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._read_err, daemon=True).start()

    def _read(self) -> None:
        for line in self.process.stdout:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            kind = event.get("ev")
            if kind == "ready":
                self.ready.set()
            elif kind == "call":
                self.calls.append(event)
            elif kind == "result":
                self.result = event
                self.finished.set()
            else:
                self.events.append(event)
        self.finished.set()

    def _read_err(self) -> None:
        for line in self.process.stderr:
            self.stderr_tail = (self.stderr_tail + [line.rstrip()])[-20:]

    def send(self, request: dict) -> None:
        line = json.dumps(request, ensure_ascii=False) + "\n"
        self.c_request_ns = mono_ns()
        self.process.stdin.write(line)
        self.process.stdin.flush()

    def received_ns(self) -> int:
        for event in self.events:
            if event.get("ev") == "received":
                return int(event["mono_ns"])
        return 0

    def kill(self) -> None:
        if self.process.poll() is None:
            self.process.kill()


def run_session(cfg: dict, config_path: Path, row: dict, result_dir: Path,
                total_override: int | None, live: bool, fields: dict) -> None:
    workload = row["workload"]
    plan = build_plan(cfg, workload, row["scenario"], row["protocol"], row.get("editor", ""),
                      total_override)
    tag = row["session_tag"]
    llm = llm_settings(cfg)
    python_bin = cfg.get("PYTHON_BIN", sys.executable) or sys.executable
    mux_log = result_dir / "mux_logs" / f"{tag}.jsonl"
    mux_log.parent.mkdir(parents=True, exist_ok=True)
    mux_env = {"MUX_CONFIG": str(config_path.resolve()), "MUX_LOG": str(mux_log),
               "MUX_TAG": tag, "MUX_RUN_ID": str(row["run_id"]),
               "MUX_BLOCK": str(row["block_id"]), "MUX_ORDER": str(row["trial_order"]),
               "PYTHON_BIN": python_bin}
    env = {**os.environ, **mux_env, "PYTHONDONTWRITEBYTECODE": "1",
           "TERM": cfg.get("TERMINAL_TYPE", "xterm-256color")}
    identity = {key: row.get(key, "") for key in IDENTITY}
    started = mono_ns()
    agent = AgentHandle(env, python_bin)
    agent.ready.wait(60)
    unload(llm)
    warm_up(llm)
    prompt = build_task_prompt(plan, tag)
    request = {"prompt": prompt, "llm": llm, "env": mux_env,
               "plan": {"workload": plan.workload, "scenario": plan.scenario,
                        "protocol": plan.protocol, "streams": plan.streams,
                        "editor": plan.editor, "total": plan.total,
                        "steps": [step.__dict__ for step in plan.steps]},
               "call_timeout": cfg.get("AGENT_SELF_CALL_TIMEOUT_SECONDS", "600"),
               "budget_seconds": cfg.get("AGENT_SELF_BUDGET_SECONDS", "21600"),
               "max_requests": cfg.get("AGENT_SELF_MAX_REQUESTS", "400"),
               "max_nudges": cfg.get("AGENT_SELF_MAX_NUDGES", "200"),
               "max_stall_requests": cfg.get("AGENT_SELF_MAX_STALL_REQUESTS", "12"),
               "max_restarts": cfg.get("AGENT_SELF_MAX_RESTARTS", "3"),
               "reset_after_stall": cfg.get("AGENT_SELF_RESET_AFTER_STALL", "3"),
               "max_context_resets": cfg.get("AGENT_SELF_MAX_CONTEXT_RESETS", "5")}
    agent.send(request)
    deadline = time.monotonic() + float(request["budget_seconds"]) + 120
    last_live = 0.0
    while not agent.finished.is_set() and time.monotonic() < deadline:
        time.sleep(1)
        if live and time.monotonic() - last_live > 60:
            last_live = time.monotonic()
            done = sum(1 for c in agent.calls if not c["rejected"])
            print(f"[LIVE] {tag} {done}/{plan.total}", flush=True)
    agent.kill()
    t_session = (mono_ns() - started) / 1e6

    # Dòng số liệu chi tiết do `mux` ghi, gom theo loại.
    native: dict[str, list] = {}
    if mux_log.exists():
        for line in mux_log.read_text(encoding="utf-8").splitlines():
            try:
                event = json.loads(line)
            except ValueError:
                continue
            native.setdefault(event.pop("kind", "other"), []).append(event)
    for kind, rows in native.items():
        if kind in fields:
            append_rows(result_dir / f"{kind}.csv", fields[kind], rows)

    result = agent.result
    received = agent.received_ns()
    result_ns = int(result.get("mono_ns", 0) or 0)
    final = result.get("final", "")
    match = answer_pattern(plan).match(final.strip())
    think = sum(float(c["think_ms"]) for c in agent.calls if c.get("think_ms") not in ("", None))
    t_complete = (result_ns - received) / 1e6 if received and result_ns else ""
    api_ms = float(result.get("api_ms", 0) or 0)
    tool_ms = float(result.get("tool_ms", 0) or 0)
    status = result.get("status", "no_result")
    agent_row = {
        **identity, "commands_expected": plan.total, "c_request_ns": agent.c_request_ns,
        "received_ns": received or "", "result_ns": result_ns or "",
        "t_receive_ms": f"{(received - agent.c_request_ns) / 1e6:.3f}" if received else "",
        "t_complete_ms": f"{t_complete:.3f}" if t_complete != "" else "",
        "api_ms": f"{api_ms:.3f}", "api_req": result.get("api_req", ""),
        "tool_ms": f"{tool_ms:.3f}", "think_ms_sum": f"{think:.3f}",
        "other_ms": f"{t_complete - api_ms - tool_ms:.3f}" if t_complete != "" else "",
        "calls": result.get("calls", len(agent.calls)), "done": result.get("done", ""),
        "failed": result.get("failed", ""), "rejected": result.get("rejected", ""),
        "out_of_order": result.get("out_of_order", ""), "nudges": result.get("nudges", ""),
        "restarts": result.get("restarts", ""),
        "context_resets": result.get("context_resets", ""),
        "hallucinated_results": result.get("hallucinated_results", ""),
        "context_truncated": result.get("context_truncated", ""),
        "batched_extra_calls": result.get("batched_extra_calls", ""),
        "prompt_tokens_max": result.get("prompt_tokens_max", ""),
        "output_tokens_sum": result.get("output_tokens_sum", ""),
        "sequence_exact": result.get("sequence_exact", ""),
        "final_answer": final[:200], "answer_ok": int(bool(match)),
        "done_field_ok": int(bool(match) and int(match.group(1)) == result.get("done")),
        "status": status if status != "crash" else f"crash: {final[:120]}",
        "prompt_sha256": sha256_text(prompt), "prompt_template_sha256": sha256_template(prompt),
        "model": llm["model"],
    }
    append_rows(result_dir / "agents.csv", AGENT_FIELDS, [agent_row])
    append_rows(result_dir / "calls.csv", CALL_FIELDS,
                [{**identity, **call} for call in agent.calls])
    append_rows(result_dir / "llm.csv", LLM_FIELDS,
                [{**identity, **e} for e in agent.events if e.get("ev") == "llm"])
    connections = native.get("connections", [])
    streams = native.get("w1_streams", [])
    overlap = (f"{100 * sum(int(r.get('overlaps_other_stream', 0)) for r in streams) / len(streams):.1f}"
               if streams and plan.streams > 1 else "")
    session_row = {
        **identity, "t_session_ms": f"{t_session:.3f}", "mux_calls": len(connections),
        "mux_calls_valid": sum(1 for c in connections if str(c.get("connection_valid")) == "1"),
        "socket_count_values": ",".join(sorted({str(c.get("socket_count")) for c in connections})),
        "unique_streams_values": ",".join(sorted({str(c.get("unique_transport_streams"))
                                                  for c in connections})),
        "overlap_pct": overlap,
        "status": "completed" if status == "completed" else "partial",
        "note": "" if status == "completed" else " | ".join(agent.stderr_tail[-2:])[:200],
    }
    append_rows(result_dir / "sessions.csv", SESSION_FIELDS, [session_row])
    if live:
        print(f"[DONE] {tag} status={status} done={agent_row['done']}/{plan.total} "
              f"t_complete_ms={agent_row['t_complete_ms']} api_req={agent_row['api_req']} "
              f"nudges={agent_row['nudges']} rejected={agent_row['rejected']} "
              f"mux_calls={len(connections)} sockets={session_row['socket_count_values']} "
              f"streams={session_row['unique_streams_values']} overlap_pct={overlap} "
              f"t_session_s={t_session / 1000:.0f}", flush=True)


def main(argv: list[str]) -> int:
    if len(argv) < 2 or argv[1] not in WORKLOADS:
        raise SystemExit("dùng: run.py <w1|w2|w3|w4> [config.env]")
    workload_key = argv[1]
    workload, default_seed = WORKLOADS[workload_key]
    config_path = Path(argv[2] if len(argv) > 2 else "config.env")
    cfg = load_config(config_path)
    scenarios, allowed, editors = scenarios_for(workload_key)
    wanted = [s.strip() for s in cfg.get("AGENT_SELF_SCENARIOS", "").split(",") if s.strip()]
    if wanted:
        scenarios = [s for s in scenarios if s.name in wanted]
    protocols = [p.strip() for p in cfg.get("PROTOCOLS", "ssh,ssh3,mosh").split(",")
                 if p.strip() in allowed]
    if editors and cfg.get("AGENT_SELF_EDITORS", "").strip():
        editors = tuple(e for e in cfg["AGENT_SELF_EDITORS"].split(",") if e in editors)
    trials = int(cfg.get("TRIALS", "") or DEFAULT_TRIALS_PER_CONFIGURATION)
    # Chỉ W1/W2 có số lệnh lặp (100); W3/W4 luôn đúng 6 dòng của probe gốc.
    total = (int(cfg["AGENT_SELF_TOTAL"])
             if cfg.get("AGENT_SELF_TOTAL", "").strip() and workload in ("W1", "W2") else None)
    run_id = cfg.get("RUN_ID") or time.strftime("%Y%m%dT%H%M%S")
    seed = default_seed
    matrix = build_matrix(protocols, scenarios, editors)
    schedule = build_schedule(matrix, trials, seed, run_id)
    chosen = set(trial_range(cfg.get("TRIAL_RANGE", ""), trials))
    schedule = [row for row in schedule if row["block_id"] in chosen]
    result_dir = Path(cfg.get("AGENT_SELF_RESULT_DIR", "") or f"artifacts/{workload_key}_self")
    result_dir.mkdir(parents=True, exist_ok=True)
    live = cfg.get("LIVE_PROGRESS", "1") == "1"
    fields = native_fields()
    print(render_matrix(matrix, scenarios, trials), flush=True)
    print(f"[PLAN] workload={workload} trials={sorted(chosen)} sessions={len(schedule)} "
          f"model={cfg.get('LLM_MODEL')} result_dir={result_dir}", flush=True)

    metadata_path = result_dir / "metadata.json"
    if not metadata_path.exists():
        templates = {}
        for item in matrix.configurations:
            plan = build_plan(cfg, workload, item.scenario.name, item.protocol, item.editor, total)
            templates[f"{item.scenario.name}/{item.protocol}/{item.editor or '-'}"] = \
                sha256_template(build_task_prompt(plan, "-"))
        metadata = {
            "run_id": run_id, "created_time_ns": time.time_ns(), "workload": workload,
            "topology": "agent_on_client_self_connect", "client_host": os.uname().nodename,
            "server": f"{cfg.get('SERVER_USER')}@{cfg.get('SERVER_HOST')}",
            "connection_rule": "every tool call is one connect -> work -> disconnect cycle; "
                               "W1-S1 uses the native ssh/ssh3/mosh client, everything else "
                               "goes through `mux`, which calls the original W1-W4 code",
            "params_file": f"agent_self/params/{workload_key}.env",
            "warmup_seconds_per_call": cfg.get("AGENT_SELF_WARMUP_SECONDS", "0"),
            "metrics": {
                "t_receive_ms": "runner writes the request to the agent process stdin -> agent "
                                "has read it (CLOCK_MONOTONIC, same PC)",
                "t_complete_ms": "agent has read the request -> agent's final answer",
                "t_tool_ms": "one run_shell call: start of the client process -> it exited",
            },
            "system_prompt_sha256": sha256_text(SYSTEM_PROMPT),
            "task_prompt_template_sha256": templates,
            "llm": llm_settings(cfg), "trials": trials, "random_seed": seed,
            "experiment_matrix": {p: list(matrix.scenarios_for(p)) for p in matrix.protocols()},
            "transport_provenance": provenance.collect(cfg, protocols, PROJECT_DIR),
        }
        metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False) + "\n",
                                 encoding="utf-8")
    counters = cfg.get("COLLECT_NETWORK_COUNTERS", "1") == "1"
    for index, row in enumerate(schedule, start=1):
        row = {**row, "workload": workload, "session_tag": f"{row['trial_tag']}_self"}
        print(f"[RUN] {index:03d}/{len(schedule):03d} {row['session_tag']} "
              f"streams={row['stream_count']}", flush=True)
        before_local = before_remote = {}
        if counters:
            before_local = telemetry.local_snapshot(cfg.get("NETEM_IFACE", ""), cfg["SERVER_HOST"])
            before_remote = telemetry.remote_snapshot(cfg, cfg.get("NETEM_IFACE", ""))
        run_session(cfg, config_path, row, result_dir, total, live, fields)
        if counters:
            trial = {"trial_id": row["session_tag"], "protocol": row["protocol"],
                     "scenario": row["scenario"], "stream_count": row["stream_count"]}
            rows = telemetry.rows(trial, "client", telemetry.delta(
                before_local, telemetry.local_snapshot(cfg.get("NETEM_IFACE", ""), cfg["SERVER_HOST"])))
            rows += telemetry.rows(trial, "server", telemetry.delta(
                before_remote, telemetry.remote_snapshot(cfg, cfg.get("NETEM_IFACE", ""))))
            append_rows(result_dir / "network_counters.csv", telemetry.COUNTER_FIELDS, rows)
        delay = float(cfg.get("INTER_TRIAL_DELAY_SECONDS", "3") or 0)
        if delay and index < len(schedule):
            time.sleep(delay)
    print(f"Hoàn tất {len(schedule)} phiên. Kết quả ở {result_dir}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
