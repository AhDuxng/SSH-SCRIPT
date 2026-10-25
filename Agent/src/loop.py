# Vòng lặp agent: hỏi model, chạy công cụ, lặp lại tới khi có câu trả lời.

from __future__ import annotations

import time
import uuid

from emit import Emitter, now_ms
from ollama_client import OllamaClient, OllamaError
from tools import SCHEMAS, Toolbox

SYSTEM_PROMPT = (
    "You are a coding agent working in one directory.\n"
    "Use the tools to read, write and run things. Do not guess file contents.\n"
    "Follow the task instructions exactly.\n"
    "Show the output you produce; do not summarise it away.\n"
    "When the task is done, reply with the final answer only. No preamble."
)

MAX_STEPS = 8

TURN_BUDGET_S = 240.0


def load_context(toolbox: Toolbox, filename: str) -> str:
    try:
        return toolbox.read_file(filename).strip()
    except Exception:
        return ""


def run_turn(client: OllamaClient, toolbox: Toolbox, emitter: Emitter,
             prompt: str, context_file: str = "GEMINI.md",
             max_steps: int = MAX_STEPS,
             budget_s: float = TURN_BUDGET_S) -> str:
    started_at = time.monotonic()
    empty_steps = 0
    use_tools = True
    session_id = str(uuid.uuid4())
    emitter.init(session_id, client.model)

    context = load_context(toolbox, context_file)
    blocks = []
    if context:
        blocks.append(f"Task instructions ({context_file}):\n{context}")
    files = toolbox.list_files()
    if files:
        blocks.append("Files already in the working directory: " + ", ".join(files))
    blocks.append(prompt)

    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": "\n\n".join(blocks)}]

    for _ in range(max_steps):
        if budget_s > 0 and time.monotonic() - started_at >= budget_s:
            emitter.error(f"hết hạn mức {budget_s:.0f}s của một lượt")
            return "budget"
        started = now_ms()
        try:
            text, tool_calls, stats = client.chat(
                messages, SCHEMAS if use_tools else [], emitter.chunk)
        except OllamaError as exc:
            emitter.error(str(exc))
            return "error"
        emitter.api_response(now_ms() - started, stats["prompt_tokens"],
                             stats["output_tokens"])

        if not tool_calls and not text.strip():
            reason = stats.get("done_reason") or "không rõ"
            if empty_steps >= 2:
                emitter.error("model trả lời rỗng ba lần liên tiếp")
                return "empty"
            empty_steps += 1
            if empty_steps == 1:
                hint = ("Your previous reply was empty "
                        f"(reason: {reason}). Make ONE short tool call now, "
                        "and keep its arguments as short as the task allows.")
            else:
                use_tools = False
                hint = ("Your reply was empty again. Answer in plain text, "
                        "in at most 5 lines.")
            messages.append({"role": "user", "content": hint})
            continue

        if not tool_calls:
            return "completed"

        messages.append({"role": "assistant", "content": text,
                         "tool_calls": [{"function": {"name": call["name"],
                                                      "arguments": call["arguments"]}}
                                        for call in tool_calls]})
        for call in tool_calls:
            emitter.tool_use(call["name"], call["arguments"])
            tool_started = now_ms()
            ok, detail = toolbox.call(call["name"], call["arguments"])
            emitter.tool_result(call["name"], ok, detail, now_ms() - tool_started)
            messages.append({"role": "tool", "name": call["name"],
                             "content": detail})

    emitter.error(f"đã dùng hết {max_steps} bước mà chưa có câu trả lời cuối")
    return "max_steps"
