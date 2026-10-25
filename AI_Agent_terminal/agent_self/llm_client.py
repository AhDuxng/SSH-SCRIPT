"""Client LLM tối giản, thư viện chuẩn; đo `api_ms` cho từng request.

Hai giao thức dây:

- `ollama` (mặc định): `/api/chat` gốc của Ollama. Cần cho ba yêu cầu của mục
  4.4: `options.num_ctx`, `keep_alive` và `prompt_eval_count` (kiểm không
  request nào bị cắt ngữ cảnh). Trả thêm `load_duration` để phát hiện model bị
  nạp lại giữa hai lượt (nếu có, thời gian nạp lẫn vào think_ms).
- `openai`: `/v1/chat/completions` (OpenAI-compatible) cho backend khác; không
  đặt được num_ctx/keep_alive, `prompt_tokens` lấy từ `usage`.

`OPENAI_BASE_URL` là gốc, ví dụ `http://127.0.0.1:11434`. Ollama phục vụ trên
`lo` nên lưu lượng agent↔LLM không đi qua giao diện mang qdisc (mục 2.2).
"""

from __future__ import annotations

import json
import pathlib
import threading
import time
import urllib.error
import urllib.request


class LLMError(Exception):
    """Không gọi được model; thông điệp đủ để chẩn đoán."""


class LLMClient:
    def __init__(self, base_url: str, model: str, api: str = "ollama",
                 temperature: float = 0.0, seed: int = 20260928,
                 num_ctx: int = 8192, num_predict: int = 256,
                 keep_alive: str = "-1", timeout: float = 300.0,
                 debug_dir: str = ""):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api = api
        self.temperature = temperature
        self.seed = seed
        self.num_ctx = num_ctx
        self.num_predict = num_predict
        self.keep_alive = keep_alive
        self.timeout = timeout
        self.requests = 0
        # Ghi từng request/response JSON ra thư mục (audit prompt, tái tạo lỗi).
        self.debug_dir = debug_dir
        self._lock = threading.Lock()

    def _dump(self, payload: dict, response) -> None:
        if not self.debug_dir:
            return
        try:
            folder = pathlib.Path(self.debug_dir)
            folder.mkdir(parents=True, exist_ok=True)
            with self._lock:
                index = self.requests
            stamp = f"{time.time_ns()}_{index:05d}"
            (folder / f"{stamp}_request.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
            (folder / f"{stamp}_response.json").write_text(
                json.dumps(response, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def _post(self, path: str, payload: dict) -> dict:
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}{path}", data=data,
            headers={"Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                event = json.loads(response.read().decode("utf-8"))
                self._dump(payload, event)
                return event
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise LLMError(f"HTTP {exc.code} từ {self.base_url}: {body}") from None
        except urllib.error.URLError as exc:
            raise LLMError(f"không nối được {self.base_url}: {exc.reason}") from None
        except (TimeoutError, OSError) as exc:
            raise LLMError(f"lỗi khi gọi {self.base_url}: {exc!r}") from None

    # Kiểm Ollama sống và model đã có (preflight). Trả (ok, chi tiết, digest).
    def check(self) -> tuple:
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/tags", timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            return False, f"không nối được {self.base_url}: {exc}", ""
        for item in payload.get("models", []):
            name = item.get("name", "")
            if name == self.model or name.startswith(self.model + ":"):
                return True, f"model {name} đã có", item.get("digest", "")
        names = [item.get("name", "") for item in payload.get("models", [])]
        return False, f"chưa có model {self.model}; đang có: {', '.join(names)}", ""

    def version(self) -> str:
        try:
            with urllib.request.urlopen(f"{self.base_url}/api/version", timeout=10) as response:
                return json.loads(response.read().decode("utf-8")).get("version", "")
        except Exception:
            return ""

    # Một request; trả (text, tool_calls, stats). stats luôn có api_ms.
    def chat(self, messages: list, tools: list) -> tuple:
        self.requests += 1
        started = time.perf_counter_ns()
        if self.api == "openai":
            text, calls, stats = self._chat_openai(messages, tools)
        else:
            text, calls, stats = self._chat_ollama(messages, tools)
        stats["api_ms"] = (time.perf_counter_ns() - started) / 1e6
        return text, calls, stats

    def _chat_ollama(self, messages, tools):
        payload = {
            "model": self.model, "messages": messages, "stream": False,
            "keep_alive": _keep_alive_value(self.keep_alive),
            "options": {"temperature": self.temperature, "seed": self.seed,
                        "num_ctx": self.num_ctx, "num_predict": self.num_predict,
                        "top_p": 1.0},
        }
        if tools:
            payload["tools"] = tools
        event = self._post("/api/chat", payload)
        if event.get("error"):
            raise LLMError(str(event["error"])[:300])
        message = event.get("message") or {}
        text = message.get("content") or ""
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    arguments = {"_raw": arguments}
            calls.append({"name": function.get("name", ""),
                          "arguments": arguments if isinstance(arguments, dict) else {}})
        stats = {
            "prompt_tokens": int(event.get("prompt_eval_count") or 0),
            "output_tokens": int(event.get("eval_count") or 0),
            "done_reason": str(event.get("done_reason") or ""),
            "load_ms": (event.get("load_duration") or 0) / 1e6,
            "prompt_eval_ms": (event.get("prompt_eval_duration") or 0) / 1e6,
            "eval_ms": (event.get("eval_duration") or 0) / 1e6,
            "total_ms": (event.get("total_duration") or 0) / 1e6,
        }
        return text, calls, stats

    def _chat_openai(self, messages, tools):
        payload = {"model": self.model, "messages": messages,
                   "temperature": self.temperature, "seed": self.seed,
                   "max_tokens": self.num_predict, "top_p": 1.0}
        if tools:
            payload["tools"] = tools
        event = self._post("/v1/chat/completions", payload)
        choice = (event.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        text = message.get("content") or ""
        calls = []
        for call in message.get("tool_calls") or []:
            function = call.get("function") or {}
            arguments = function.get("arguments")
            if isinstance(arguments, str):
                try:
                    arguments = json.loads(arguments)
                except json.JSONDecodeError:
                    arguments = {"_raw": arguments}
            calls.append({"name": function.get("name", ""),
                          "arguments": arguments if isinstance(arguments, dict) else {}})
        usage = event.get("usage") or {}
        stats = {
            "prompt_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
            "done_reason": str(choice.get("finish_reason") or ""),
            "load_ms": 0.0, "prompt_eval_ms": 0.0, "eval_ms": 0.0, "total_ms": 0.0,
        }
        return text, calls, stats


def _keep_alive_value(raw: str):
    text = str(raw).strip()
    try:
        return int(text)
    except ValueError:
        return text
