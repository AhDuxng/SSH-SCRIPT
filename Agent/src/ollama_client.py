# Client Ollama tối giản, chỉ dùng thư viện chuẩn.

from __future__ import annotations

import json
import urllib.error
import urllib.request


class OllamaError(Exception):
    pass


class OllamaClient:
    def __init__(self, host: str, model: str, timeout: float = 180.0,
                 temperature: float = 0.0, seed: int = 20260916,
                 num_ctx: int = 8192, num_predict: int = 768):
        self.host = host.rstrip("/")
        self.model = model
        self.timeout = timeout
        self.temperature = temperature
        self.seed = seed
        self.num_ctx = num_ctx
        self.num_predict = num_predict

    def _post(self, path: str, payload: dict):
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            f"{self.host}{path}", data=data,
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            return urllib.request.urlopen(request, timeout=self.timeout)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:300]
            raise OllamaError(f"HTTP {exc.code} từ Ollama: {body}") from None
        except urllib.error.URLError as exc:
            raise OllamaError(
                f"không nối được Ollama ở {self.host}: {exc.reason}"
            ) from None

    def check(self) -> tuple[bool, str]:
        try:
            with urllib.request.urlopen(f"{self.host}/api/tags",
                                        timeout=15) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            return False, f"không nối được {self.host}: {exc}"
        names = [item.get("name", "") for item in payload.get("models", [])]
        if any(name == self.model or name.startswith(self.model + ":")
               for name in names):
            return True, f"model {self.model} đã có"
        return False, (f"chưa kéo model {self.model}; đang có: "
                       + (", ".join(names) or "không có model nào"))

    def chat(self, messages: list[dict], tools: list[dict], on_text) -> tuple:
        payload = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "options": {
                "temperature": self.temperature,
                "seed": self.seed,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
                "top_p": 1.0,
            },
        }
        if tools:
            payload["tools"] = tools

        parts: list[str] = []
        tool_calls: list[dict] = []
        stats = {"prompt_tokens": 0, "output_tokens": 0, "done_reason": ""}
        response = self._post("/api/chat", payload)
        try:
            for raw in response:
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("error"):
                    raise OllamaError(str(event["error"])[:300])
                message = event.get("message") or {}
                text = message.get("content") or ""
                if text:
                    parts.append(text)
                    on_text(text)
                for call in message.get("tool_calls") or []:
                    function = call.get("function") or {}
                    arguments = function.get("arguments")
                    if isinstance(arguments, str):
                        try:
                            arguments = json.loads(arguments)
                        except json.JSONDecodeError:
                            arguments = {}
                    tool_calls.append({
                        "name": function.get("name", ""),
                        "arguments": arguments or {},
                    })
                if event.get("done"):
                    stats["prompt_tokens"] = int(event.get("prompt_eval_count") or 0)
                    stats["output_tokens"] = int(event.get("eval_count") or 0)
                    stats["done_reason"] = str(event.get("done_reason") or "")
        finally:
            response.close()
        return "".join(parts), tool_calls, stats
