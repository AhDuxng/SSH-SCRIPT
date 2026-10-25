"""Định dạng đầu ra và telemetry của agent.

Hai thứ ở đây cố ý **bắt chước Gemini CLI từng trường một**, để wrapper của W5
(`w5-mux-tt/server/w5_wrapper.py`) không phải sửa dòng nào khi đổi sang agent
local:

- `stream-json` phát các sự kiện `init | message | tool_use | tool_result |
  error | result`, và sự kiện `message` mang `role="assistant"` cùng khoá
  `text`. Đó đúng là hình dạng mà `Wrapper.extract_text` đang dò.
- Telemetry ghi JSON Lines có `agent.api_response` kèm `duration_ms` và
  `agent.tool_call` kèm `duration_ms`. Wrapper khớp theo hậu tố `api_response`
  và `tool_call`, nên nó nhận cả tên này lẫn `gemini_cli.*` của Gemini CLI;
  nó đếm số dòng thứ nhất để ra `api_requests` và cộng `duration_ms` để ra
  `api_ms` và `tool_ms`.

Nhờ vậy `W5_AGENT_BIN` chỉ cần trỏ sang agent này là xong.
"""

from __future__ import annotations

import json
import os
import sys
import time


class Emitter:
    """Ghi sự kiện ra stdout theo định dạng đã chọn, và ghi telemetry ra tệp."""

    def __init__(self, output_format: str, telemetry_path: str = ""):
        self.format = output_format
        self.telemetry_path = telemetry_path
        self.text_parts: list[str] = []
        self.tool_calls = 0
        self.api_requests = 0
        self.api_ms = 0
        self.tool_ms = 0

    # Một dòng JSON ra stdout, đẩy đi ngay vì mọi mốc đo phụ thuộc điều này.
    def _line(self, payload: dict) -> None:
        if self.format != "stream-json":
            return
        sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stdout.flush()

    # Telemetry dùng đúng tên sự kiện của Gemini CLI.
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

    # Một mẩu văn bản của trợ lý. Đây là thứ client dùng để chốt mốc "nội dung
    # AI đầu tiên", nên nó phải đi ra ngay khi có, không gom lại cuối lượt.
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

    # Một lượt gọi model đã xong. Wrapper đếm chính dòng telemetry này để biết
    # đã tiêu bao nhiêu request.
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

    # Sự kiện cuối cùng, mang thống kê của cả lượt.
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


# Đường dẫn telemetry lấy từ môi trường. Ưu tiên tên của agent, nhưng vẫn nhận
# tên của Gemini CLI để chạy lại bằng CLI đám mây mà không phải đổi cấu hình.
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
