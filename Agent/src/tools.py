"""Ba công cụ mà agent được phép dùng.

Cố ý chỉ có ba, và mô tả của chúng cố ý ngắn. Mỗi định nghĩa tool đều nằm trong
system prompt gửi đi **mỗi lượt**, nên thêm một tool là thêm token phải xử lý
lại ở mọi lần gọi. Trên máy không có GPU, đó là chi phí thật.

Mọi đường dẫn bị ràng vào thư mục làm việc. Agent chạy không có người giám sát
nên nó không được phép đọc hay ghi ra ngoài thư mục của vai trò mình.
"""

from __future__ import annotations

import os
import pathlib
import subprocess

MAX_READ_BYTES = 64 * 1024
MAX_OUTPUT_CHARS = 4000


class ToolError(Exception):
    """Lỗi do agent dùng sai công cụ; trả về cho model để nó tự sửa."""


# Định nghĩa gửi cho model. Giữ mô tả ngắn nhất có thể mà vẫn rõ nghĩa.
SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file in the working directory.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a text file in the working directory.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command in the working directory and return its output.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]

TOOL_NAMES = tuple(item["function"]["name"] for item in SCHEMAS)


class Toolbox:
    """Thi hành công cụ, ràng mọi đường dẫn vào một thư mục gốc."""

    def __init__(self, root: str, command_timeout: float = 60.0):
        self.root = pathlib.Path(root).resolve()
        self.command_timeout = command_timeout

    # Giải đường dẫn và từ chối mọi thứ nằm ngoài thư mục gốc.
    def _resolve(self, path: str) -> pathlib.Path:
        if not path or not str(path).strip():
            raise ToolError("path trống")
        candidate = pathlib.Path(str(path).strip())
        if candidate.is_absolute():
            resolved = candidate.resolve()
        else:
            resolved = (self.root / candidate).resolve()
        try:
            resolved.relative_to(self.root)
        except ValueError:
            raise ToolError(
                f"đường dẫn nằm ngoài thư mục làm việc: {path}"
            ) from None
        return resolved

    # Liệt kê tệp trong thư mục làm việc. Model nhỏ không đoán được nó đang
    # đứng ở đâu; thiếu danh sách này nó bịa ra tên tệp rồi làm việc trên tệp
    # rỗng do chính nó tạo (đã quan sát: đọc log.txt, touch log.txt, báo DONE).
    def list_files(self) -> list[str]:
        try:
            return sorted(item.name for item in self.root.iterdir() if item.is_file())
        except OSError:
            return []

    def read_file(self, path: str) -> str:
        target = self._resolve(path)
        if not target.is_file():
            # Kèm danh sách tệp thật để model tự sửa ngay trong lượt này thay
            # vì đi tiếp với giả định sai.
            have = ", ".join(self.list_files()) or "(rỗng)"
            raise ToolError(f"không có tệp {path}; thư mục này có: {have}")
        data = target.read_bytes()[:MAX_READ_BYTES]
        return data.decode("utf-8", errors="replace")

    def write_file(self, path: str, content: str) -> str:
        target = self._resolve(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        text = content if isinstance(content, str) else str(content)
        target.write_text(text, encoding="utf-8")
        return f"đã ghi {target.name}, {len(text)} ký tự"

    def run_command(self, command: str) -> str:
        if not command or not str(command).strip():
            raise ToolError("command trống")
        try:
            done = subprocess.run(
                ["/bin/sh", "-c", str(command)], cwd=str(self.root),
                capture_output=True, text=True, timeout=self.command_timeout,
                env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
            )
        except subprocess.TimeoutExpired:
            raise ToolError(
                f"lệnh quá {self.command_timeout:g}s: {command}"
            ) from None
        except OSError as exc:
            raise ToolError(f"không chạy được lệnh: {exc}") from None
        out = (done.stdout + done.stderr).strip()
        return f"exit={done.returncode}\n{out[:MAX_OUTPUT_CHARS]}"

    # Gọi một công cụ theo tên; mọi lỗi được biến thành văn bản cho model đọc.
    def call(self, name: str, arguments: dict) -> tuple[bool, str]:
        arguments = arguments if isinstance(arguments, dict) else {}
        try:
            if name == "read_file":
                return True, self.read_file(arguments.get("path", ""))
            if name == "write_file":
                return True, self.write_file(arguments.get("path", ""),
                                             arguments.get("content", ""))
            if name == "run_command":
                return True, self.run_command(arguments.get("command", ""))
            return False, f"không có công cụ tên {name!r}; chỉ có: " + ", ".join(TOOL_NAMES)
        except ToolError as exc:
            return False, str(exc)
        except Exception as exc:
            return False, f"{type(exc).__name__}: {exc}"
