# Định dạng đầu ra và telemetry của agent.

from __future__ import annotations

import json
import os
import sys
import time


class Emitter:

    def __init__(self, output_format: str, telemetry_path: str = ""):
        self.format = output_format
        self.telemetry_path = telemetry_path
        self.text_parts: list[str] = []
        self.tool_calls = 0
        self.api_requests = 0
        self.api_ms = 0
        self.tool_ms = 0

    def _line(self, payload: dict) -> None:
        if self.format != "stream-json":
            return
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    def _telemetry(self, name: str, duration_ms: int, **fields) -> None:
        if not self.telemetry_path:
            return
        record = {"name": name, "duration_ms": int(duration_ms)}
        record.update(fields)
        try:
            with open(self.telemetry_path, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def init(self, session_id: str, model: str) -> None:
        self._line({"type": "init", "session_id": session_id, "model": model})

    def chunk(self, text: str) -> None:
        if not text:
            return
        self.text_parts.append(text)
        if self.format == "stream-json":
            self._line({"type": "message", "role": "assistant", "text": text})
        else:
            sys.stdout.write(text)
            sys.stdout.flush()

    def tool_use(self, name: str, args: dict) -> None:
        self.tool_calls += 1
        self._line({"type": "tool_use", "name": name, "args": args})

    def tool_result(self, name: str, ok: bool, detail: str, duration_ms: int) -> None:
        self.tool_ms += int(duration_ms)
        self._telemetry("agent.tool_call", duration_ms,
                        function_name=name, success=bool(ok))
        self._line({"type": "tool_result", "name": name, "success": bool(ok),
                    "duration_ms": int(duration_ms), "detail": detail[:400]})

    def api_response(self, duration_ms: int, prompt_tokens: int = 0,
                     output_tokens: int = 0) -> None:
        self.api_requests += 1
        self.api_ms += int(duration_ms)
        self._telemetry("agent.api_response", duration_ms,
                        input_token_count=prompt_tokens,
                        output_token_count=output_tokens)

    def error(self, message: str) -> None:
        self._line({"type": "error", "message": message})
        if self.format != "stream-json":
            sys.stderr.write(message + "\n")
            sys.stderr.flush()

    def result(self, status: str, note: str = "") -> dict:
        stats = {
            "api_requests": self.api_requests,
            "api_ms": self.api_ms,
            "tool_calls": self.tool_calls,
            "tool_ms": self.tool_ms,
            "output_chars": sum(len(part) for part in self.text_parts),
        }
        payload = {"type": "result", "status": status, "stats": stats}
        if note:
            payload["note"] = note
        if self.format == "stream-json":
            self._line(payload)
        elif self.format == "json":
            sys.stdout.write(json.dumps(
                {"response": "".join(self.text_parts), "stats": stats,
                 "status": status}, ensure_ascii=False) + "\n")
            sys.stdout.flush()
        else:
            sys.stdout.write("\n")
            sys.stdout.flush()
        return payload


def telemetry_path_from_env() -> str:
    for flag in ("AGENT_TELEMETRY_ENABLED", "GEMINI_TELEMETRY_ENABLED"):
        if os.environ.get(flag, "").lower() in {"0", "false"}:
            return ""
    for name in ("AGENT_TELEMETRY_OUTFILE", "GEMINI_TELEMETRY_OUTFILE"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return ""


def now_ms() -> int:
    return int(time.monotonic() * 1000)
