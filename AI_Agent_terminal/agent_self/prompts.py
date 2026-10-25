# Prompt của bốn workload "agent tự nối" (W1–W4).

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from AI_Agent_terminal import sources

W1 = sources.load("w1")
W3 = sources.load("w3")
W1_COMMANDS = tuple(W1.constants.COMMANDS)
PROTOCOL_LABEL = {"ssh": "SSH", "ssh3": "SSH3", "mosh": "Mosh", "local": "LOCAL"}

SYSTEM_PROMPT = (
    "You are an agent operating a remote Linux server from a local shell.\n"
    "You have one tool: run_shell(command). It runs command on the local machine and "
    "returns one line with its exit status.\n"
    "Rules:\n"
    "1. Run exactly the commands listed in the task, character for character, one tool "
    "call per command, in the given order.\n"
    "2. Do not add, remove, change, or merge commands. Do not ask questions.\n"
    "3. Do not stop before a tool result says ALL DONE.\n"
    "4. Your final message must contain only the line required by the task's Output section."
)

TOOL_SCHEMA = [{
    "type": "function",
    "function": {
        "name": "run_shell",
        "description": "Run one shell command on the local machine; returns its exit status.",
        "parameters": {"type": "object",
                       "properties": {"command": {"type": "string"}},
                       "required": ["command"]},
    },
}]


@dataclass(frozen=True)
class Step:
    number: int
    command: str
    kind: str = "work"


@dataclass(frozen=True)
class Plan:
    workload: str
    scenario: str
    protocol: str
    streams: int
    editor: str
    steps: tuple
    total: int

    @property
    def rounds(self) -> int:
        return self.total // len(self.steps)


def target(cfg: dict) -> str:
    return f"{cfg['SERVER_USER']}@{cfg['SERVER_HOST']}"


def s1_prefix(cfg: dict, protocol: str) -> str:
    if protocol == "ssh":
        return f"ssh -o BatchMode=yes {target(cfg)}"
    if protocol == "ssh3":
        key = cfg.get("SSH3_PRIVKEY", "~/.ssh/id_ed25519") or "~/.ssh/id_ed25519"
        port = cfg.get("SSH3_PORT", "443") or "443"
        path = cfg.get("SSH3_PATH", "/ssh3-term") or "/ssh3-term"
        insecure = "-insecure " if cfg.get("SSH3_INSECURE", "1") == "1" else ""
        return f"ssh3 {insecure}-privkey {key} {target(cfg)}:{port}{path}"
    if protocol == "mosh":
        return f"mosh {target(cfg)} -- bash -c"
    if protocol == "local":
        return "bash -c"
    raise ValueError(f"giao thức không hỗ trợ: {protocol}")


def probe_lines() -> list[str]:
    text = W3.probe.ProbeSource(W3.dir / "payloads" / "probe_text.c").text
    return text.splitlines(keepends=True)


def scenario_streams(workload: str, scenario: str) -> int:
    if workload == "W1":
        return dict(W1.constants.SCENARIOS)[scenario]
    if workload == "W2":
        return dict(sources.load("w2").constants.SCENARIOS)[scenario]
    if workload == "W3":
        return dict(W3.constants.SCENARIO_STREAMS)[scenario]
    return len(sources.load("w4").trial.roles_for(scenario))


def build_plan(cfg: dict, workload: str, scenario: str, protocol: str, editor: str = "",
               total: int | None = None) -> Plan:
    streams = scenario_streams(workload, scenario)
    if workload == "W1":
        if streams == 1:
            prefix = s1_prefix(cfg, protocol)
            steps = [Step(i, f"{prefix} '{c}'") for i, c in enumerate(W1_COMMANDS, start=1)]
        else:
            steps = [Step(i, f"mux w1 {protocol} --streams {streams} '{c}'")
                     for i, c in enumerate(W1_COMMANDS, start=1)]
        total = total or 100
    elif workload == "W2":
        steps = [Step(1, f"mux w2 {protocol} --streams {streams}")]
        total = total or 100
    elif workload == "W3":
        steps = [Step(i, f"mux w3 {protocol} --streams {streams} --editor {editor} --line {i}")
                 for i in range(1, len(probe_lines()) + 1)]
        total = total or len(steps)
    elif workload == "W4":
        name = scenario.split("-", 1)[1]
        steps = [Step(i, f"mux w4 {protocol} --scenario {name} --editor {editor} --line {i}")
                 for i in range(1, len(probe_lines()) + 1)]
        total = total or len(steps)
    else:
        raise ValueError(workload)
    if total % len(steps):
        raise ValueError(f"tổng số tool call {total} phải là bội số của {len(steps)}")
    return Plan(workload, scenario, protocol, streams, editor, tuple(steps), total)


def expected_sequence(plan: Plan) -> list[Step]:
    return [plan.steps[i % len(plan.steps)] for i in range(plan.total)]


def _call(step: Step) -> str:
    return f'{step.number}. run_shell("{step.command}")'


def _stream_words(n: int) -> str:
    return "1 stream" if n == 1 else f"{n} streams"


def _repeat_sentence(plan: Plan) -> list[str]:
    n = len(plan.steps)
    if plan.rounds == 1:
        return [f"Run these {n} commands once each, in this order ({plan.total} tool calls in total):"]
    if n == 1:
        return [f"Run this command {plan.total} times ({plan.total} tool calls in total):"]
    return [f"Run these {n} commands in this order, then repeat the same {n} commands until you have",
            f"made {plan.total} tool calls in total ({plan.rounds} rounds):"]


def title(plan: Plan) -> str:
    label = PROTOCOL_LABEL[plan.protocol]
    parts = [f"{plan.scenario} over {label}"]
    if plan.editor:
        parts.append(plan.editor)
    if plan.workload != "W4" and not (plan.workload == "W1" and plan.streams == 1):
        parts.append(_stream_words(plan.streams))
    return ", ".join(parts)


def description(plan: Plan) -> list[str]:
    s = _stream_words(plan.streams)
    if plan.workload == "W1":
        if plan.streams == 1:
            return []
        return [f"Each command below opens a new connection with {s}, runs the command at the "
                f"same time on all {s}, and disconnects."]
    if plan.workload == "W2":
        return [f"The command below opens a new connection with {s}, transfers the 100 KiB W2 "
                f"output on every stream at the same time, and disconnects."]
    if plan.workload == "W3":
        return [f"Each command below opens a new connection with {s}, starts {plan.editor} on "
                f"every stream, types one line of the W3 test text on all {s} at the same "
                f"time, and disconnects."]
    name = plan.scenario.split("-", 1)[1]
    return [f"Each command below opens a new connection, starts {plan.editor} together with the "
            f"{name} background workload, types one line of the W4 test text while the "
            f"background workload runs, and disconnects."]


def output_line(plan: Plan) -> str:
    label = PROTOCOL_LABEL[plan.protocol]
    short = plan.scenario.split("-", 1)[1]
    parts = ["W", plan.workload, short, label] + ([plan.editor] if plan.editor else [])
    return "|".join(parts) + "|done=<number of commands you completed>"


def build_task_prompt(plan: Plan, session_tag: str = "") -> str:
    lines = [f"# Task: {title(plan)}", "", "## Steps"]
    lines += description(plan)
    lines += _repeat_sentence(plan)
    lines += [_call(step) for step in plan.steps]
    lines += [f"Every tool result ends with: progress=<done>/{plan.total} "
              "next: <the next command to run>.", "", "## Output",
              "Exactly one line, nothing else:", output_line(plan)]
    return "\n".join(lines) + "\n"


def answer_pattern(plan: Plan) -> re.Pattern:
    fixed = re.escape(output_line(plan).split("|done=")[0])
    return re.compile(rf"^{fixed}\|done=(\d+)$")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_template(text: str) -> str:
    return sha256_text(re.sub(r"\(session [^)]*\)", "(session -)", text))
