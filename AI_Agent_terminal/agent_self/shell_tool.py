"""Tool `run_shell(command)` của agent tự nối.

Mô hình không tự chạy lệnh: nó trả về lời gọi `run_shell(command)` có cấu trúc, và mã ở
đây mới là nơi THỰC THI. Mỗi lời gọi:
1. Kiểm chuỗi lệnh có NGUYÊN VĂN trong danh sách bước của prompt không; lệnh lạ, lệnh gọi
   sau khi đã đủ số lệnh, hay đối số rỗng đều bị từ chối, không chạy, ghi `rejected=1`.
2. Bấm giờ, chạy lệnh bằng `bash -c` như một tiến trình con (Mosh trong pseudo-terminal
   vì mosh-client bắt buộc có terminal), chờ tiến trình thoát, bấm giờ lần nữa.
3. Trả cho mô hình MỘT dòng: mã thoát, số byte, tiến độ, lệnh kế tiếp (nguyên văn).

Biến môi trường `W_CALL_NO` = số thứ tự lời gọi, để `mux` gắn số liệu chi tiết của nó
(độ trễ từng stream, từng phím…) vào đúng lời gọi.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from AI_Agent_terminal.agent_self.clock import mono_ns
from AI_Agent_terminal.agent_self.prompts import Plan, expected_sequence

BIN_DIR = Path(__file__).resolve().parent / "bin"


class ShellTool:
    def __init__(self, plan: Plan, env: dict | None = None, timeout: float = 600.0,
                 on_call=None):
        self.plan = plan
        self.by_command = {step.command: step for step in plan.steps}
        self.total = plan.total
        self.sequence = expected_sequence(plan)
        self.position = 0                   # vị trí trong chuỗi chuẩn
        self.done = 0                       # số lệnh đã chạy (không tính rejected)
        self.env = {**os.environ, **(env or {})}
        self.env["PATH"] = f"{BIN_DIR}{os.pathsep}{self.env.get('PATH', '')}"
        self.env.setdefault("TERM", "xterm-256color")
        self.timeout = timeout
        self.on_call = on_call
        self.calls: list[dict] = []
        self.prev_end_ns = 0

    def all_done(self) -> bool:
        return self.done >= self.total

    def next_step(self):
        if self.all_done():
            return None
        if self.position < len(self.sequence):
            return self.sequence[self.position]
        # Lệnh lệch thứ tự có thể đẩy con trỏ quá cuối chuỗi trước khi đủ số lệnh
        # (final low: W1-S2 dừng ở 99/100 vì `next` thành rỗng). Khi đó lặp tiếp vòng.
        return self.plan.steps[self.position % len(self.plan.steps)]

    # Đuôi mọi tool result: ghi NGUYÊN VĂN lệnh kế tiếp (smoke: model 3B không tự ghép
    # được số bước thành lệnh).
    def _tail(self) -> str:
        if self.all_done():
            return f"progress={self.done}/{self.total} ALL DONE"
        step = self.next_step()
        return (f"progress={self.done}/{self.total} "
                f'next: run_shell("{step.command if step else ""}")')

    def _run(self, command: str, call_no: int) -> tuple[int, int, str]:
        env = {**self.env, "W_CALL_NO": str(call_no)}
        if command.startswith("mosh "):
            import pexpect
            child = pexpect.spawn("/bin/bash", ["-c", command], env=env,
                                  encoding=None, timeout=self.timeout, dimensions=(40, 120))
            data = b""
            try:
                child.expect(pexpect.EOF)
                data = child.before or b""
            except pexpect.TIMEOUT:
                child.close(force=True)
                return 124, len(data), "timeout"
            child.close()
            rc = child.exitstatus if child.exitstatus is not None else (128 + (child.signalstatus or 0))
            return rc, len(data), ""
        try:
            done = subprocess.run(["/bin/bash", "-c", command], stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                  env=env, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            return 124, 0, "timeout"
        note = done.stderr.decode("utf-8", "replace").strip().splitlines()
        return done.returncode, len(done.stdout), (note[-1][:160] if note and done.returncode else "")

    def call(self, name: str, arguments: dict, think_from_ns: int = 0) -> str:
        arguments = arguments if isinstance(arguments, dict) else {}
        command = arguments.get("command", "")
        command = command if isinstance(command, str) else str(command)
        expected = self.next_step()
        record = {
            "call_no": len(self.calls) + 1, "tool": name, "command": command[:200],
            "expected_step": expected.number if expected else "",
            "matched_step": "", "in_order": 0, "rejected": 0,
            "start_ns": "", "end_ns": "", "t_tool_ms": "", "think_ms": "",
            "rc": "", "bytes": "", "done_after": "", "status": "", "note": "",
            "raw_arguments": "",
        }
        step = self.by_command.get(command) if name == "run_shell" else None
        reason = ""
        if step is None and not command.strip():
            reason = ('the command argument is empty; call run_shell with '
                      f'{{"command": "{expected.command if expected else ""}"}}')
        elif step is None:
            reason = "this command is not in the task's step list"
        elif self.all_done():
            reason = "all commands are already done"
        if reason:
            record.update({"rejected": 1, "status": "rejected", "note": reason[:120],
                           "done_after": self.done,
                           "raw_arguments": json.dumps(arguments, ensure_ascii=False)[:200]})
            self._finish(record)
            return f"rejected: {reason}; nothing was run. " + self._tail()
        start = mono_ns()
        if think_from_ns:
            record["think_ms"] = f"{(start - think_from_ns) / 1e6:.3f}"
        rc, size, note = self._run(command, record["call_no"])
        end = mono_ns()
        self.prev_end_ns = end
        in_order = expected is not None and step.command == expected.command
        record.update({"matched_step": step.number, "in_order": int(in_order),
                       "start_ns": start, "end_ns": end,
                       "t_tool_ms": f"{(end - start) / 1e6:.3f}", "rc": rc, "bytes": size,
                       "status": "completed" if rc == 0 else "failed", "note": note})
        self.done += 1
        if in_order or self.position >= len(self.sequence):
            self.position += 1
        else:
            # Lệch thứ tự: dời con trỏ tới sau lần xuất hiện kế tiếp của bước này.
            for index in range(self.position, len(self.sequence)):
                if self.sequence[index].command == step.command:
                    self.position = index + 1
                    break
        record["done_after"] = self.done
        self._finish(record)
        return f"exit={rc} bytes={size} " + self._tail()

    def _finish(self, record: dict) -> None:
        self.calls.append(record)
        if self.on_call:
            self.on_call(record)
