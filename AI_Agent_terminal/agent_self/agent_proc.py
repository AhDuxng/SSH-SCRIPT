#!/usr/bin/env python3
# Tiến trình agent tự nối (W1–W4): nhận một yêu cầu qua stdin, làm hết, trả kết quả.

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from AI_Agent_terminal.agent_self.llm_client import LLMClient
from AI_Agent_terminal.agent_self.clock import mono_ns
from AI_Agent_terminal.agent_self.prompts import (
    SYSTEM_PROMPT, TOOL_SCHEMA, Plan, Step,
)
from AI_Agent_terminal.agent_self.shell_tool import ShellTool


def emit(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run(request: dict, received_ns: int) -> dict:
    llm = request["llm"]
    client = LLMClient(llm["base_url"], llm["model"], api=llm.get("api", "ollama"),
                       temperature=float(llm.get("temperature", 0)),
                       seed=int(llm.get("seed", 20260928)),
                       num_ctx=int(llm.get("num_ctx", 16384)),
                       num_predict=int(llm.get("num_predict", 512)),
                       keep_alive=str(llm.get("keep_alive", "-1")),
                       timeout=float(llm.get("timeout", 300)))
    spec = request["plan"]
    plan = Plan(spec["workload"], spec["scenario"], spec["protocol"], int(spec["streams"]),
                spec.get("editor", ""), tuple(Step(**item) for item in spec["steps"]),
                int(spec["total"]))
    tool = ShellTool(plan, env=request.get("env", {}),
                     timeout=float(request.get("call_timeout", 600)),
                     on_call=lambda record: emit({"ev": "call", **record}))
    initial = [{"role": "system", "content": SYSTEM_PROMPT},
               {"role": "user", "content": request["prompt"]}]
    max_restarts = int(request.get("max_restarts", 3))
    restarts = 0
    messages = [{"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": request["prompt"]}]
    max_requests = int(request.get("max_requests", 300))
    max_nudges = int(request.get("max_nudges", 200))
    budget_s = float(request.get("budget_seconds", 7200))
    max_stall = int(request.get("max_stall_requests", 12))
    reset_after_stall = int(request.get("reset_after_stall", 3))
    max_context_resets = int(request.get("max_context_resets", 5))
    context_resets = 0
    base_temperature = client.temperature
    resample_temperature = float(request.get("resample_temperature", base_temperature))
    resample_next = False
    resampled = 0
    num_ctx = int(llm.get("num_ctx", 16384))
    truncated = 0
    stall = 0
    last_done = 0
    api_ms = 0.0
    api_req = nudges = batched = empty = hallucinated = 0
    prompt_tokens_max = output_tokens = 0
    final = ""
    status = "max_requests"
    last_end = received_ns
    for _ in range(max_requests):
        if (mono_ns() - received_ns) / 1e9 > budget_s:
            status = "budget"
            break
        if api_req:
            if tool.done > last_done:
                last_done, stall = tool.done, 0
            else:
                stall += 1
            if (stall >= reset_after_stall and tool.done and not tool.all_done()
                    and context_resets < max_context_resets):
                context_resets += 1
                stall = 0
                messages = [dict(m) for m in initial]
                emit({"ev": "context_reset", "context_reset": context_resets, "done": tool.done})
            if stall >= max_stall and not tool.all_done():
                status = "stuck"
                break
        try:
            client.temperature = resample_temperature if resample_next else base_temperature
            resampled += int(resample_next)
            resample_next = False
            text, calls, stats = client.chat(messages, TOOL_SCHEMA)
        except Exception as exc:
            status = "llm_error"
            final = repr(exc)[:200]
            break
        api_req += 1
        api_ms += float(stats.get("api_ms", 0.0))
        prompt_tokens_max = max(prompt_tokens_max, int(stats.get("prompt_tokens", 0)))
        if int(stats.get("prompt_tokens", 0)) >= num_ctx - int(llm.get("num_predict", 1024)):
            truncated = 1
        output_tokens += int(stats.get("output_tokens", 0))
        emit({"ev": "llm", "request": api_req, "api_ms": round(stats.get("api_ms", 0.0), 3),
              "prompt_tokens": stats.get("prompt_tokens", 0),
              "output_tokens": stats.get("output_tokens", 0),
              "tool_calls": len(calls), "done_reason": stats.get("done_reason", ""),
              "text": (text or "")[:300]})
        if not calls and not tool.calls and restarts < max_restarts:
            restarts += 1
            messages = [dict(m) for m in initial]
            emit({"ev": "restart", "restart": restarts, "text": (text or "")[:200]})
            continue
        if calls:
            batched += len(calls) - 1
            messages.append({"role": "assistant", "content": text or "",
                             "tool_calls": [{"function": {"name": c["name"],
                                                          "arguments": c["arguments"]}}
                                            for c in calls]})
            for call in calls:
                result = tool.call(call["name"], call["arguments"], think_from_ns=last_end)
                last_end = tool.prev_end_ns or mono_ns()
                messages.append({"role": "tool", "name": call["name"], "content": result})
            continue
        if not (text or "").strip():
            empty += 1
            if empty >= 3:
                status = "empty"
                break
            messages.append({"role": "user", "content":
                             "Your reply was empty. Continue with the next step."})
            continue
        if not tool.all_done() and nudges < max_nudges:
            nudges += 1
            messages.append({"role": "assistant", "content": text})
            resample_next = resample_temperature != base_temperature
            step = tool.next_step()
            command = step.command if step else ""
            if "<tool_response>" in text or "progress=" in text:
                hallucinated += 1
                nudge = (f"That was not a real tool result: nothing was run, still {tool.done} of "
                         f"{tool.total} commands. Only a run_shell call runs a command. Call "
                         f'run_shell("{command}") now and keep going in order.')
            else:
                nudge = (f"Not all done: {tool.done} of {tool.total} commands. Continue with "
                         f'run_shell("{command}") and keep going in order.')
            messages.append({"role": "user", "content": nudge})
            continue
        final = text.strip()
        status = "completed" if tool.all_done() else "stopped_early"
        break
    result_ns = mono_ns()
    tool_ms = sum(float(c["t_tool_ms"]) for c in tool.calls if c["t_tool_ms"] != "")
    return {"ev": "result", "mono_ns": result_ns, "status": status, "final": final[:300],
            "done": tool.done, "calls": len(tool.calls),
            "rejected": sum(c["rejected"] for c in tool.calls),
            "out_of_order": sum(1 for c in tool.calls if not c["rejected"] and not c["in_order"]),
            "failed": sum(1 for c in tool.calls if c["status"] == "failed"),
            "api_ms": round(api_ms, 3), "api_req": api_req, "tool_ms": round(tool_ms, 3),
            "nudges": nudges, "hallucinated_results": hallucinated, "restarts": restarts,
            "context_resets": context_resets, "resampled_requests": resampled, "context_truncated": truncated,
            "batched_extra_calls": batched,
            "prompt_tokens_max": prompt_tokens_max, "output_tokens_sum": output_tokens,
            "sequence_exact": int(
                [c["command"] for c in tool.calls if not c["rejected"]]
                == [s.command for s in tool.sequence])}


def main() -> int:
    emit({"ev": "ready", "mono_ns": mono_ns()})
    line = sys.stdin.readline()
    received_ns = mono_ns()
    if not line:
        return 1
    request = json.loads(line)
    emit({"ev": "received", "mono_ns": received_ns})
    try:
        emit(run(request, received_ns))
    except Exception as exc:
        emit({"ev": "result", "mono_ns": mono_ns(), "status": "crash",
              "final": repr(exc)[:300]})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
