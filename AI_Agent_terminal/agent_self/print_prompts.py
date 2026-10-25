#!/usr/bin/env python3
"""In prompt đã render.

    print_prompts.py config.env W3 W3-I2 ssh3 vim     một prompt
    print_prompts.py config.env --md > PROMPTS.md     toàn bộ, dạng Markdown (sinh PROMPTS.md)
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from AI_Agent_terminal.agent_self import prompts as P  # noqa: E402
from AI_Agent_terminal.agent_self.run import load_config  # noqa: E402

HEADER = """# Prompt — agent tự nối (AI_Agent_terminal/agent_self)

Tệp này được SINH từ `agent_self/prompts.py` bằng
`python3 agent_self/print_prompts.py config.env --md > agent_self/PROMPTS.md`, nên trùng từng
ký tự với prompt gửi cho model. Prompt KHÔNG chứa mã phiên: mọi trial của cùng
một ô nhận đúng một prompt (đo được: chỉ đổi mã phiên đã làm model đổi hành vi).

## Công cụ `run_shell`

Mô hình không tự chạy lệnh. Chương trình khai báo cho mô hình một công cụ `run_shell(command)`;
mô hình trả về lời gọi có cấu trúc, truyền chuỗi lệnh vào `command`. Chương trình đo kiểm chuỗi
lệnh có nguyên văn trong danh sách bước không (lệnh lạ, lệnh gọi sau khi đã đủ, đối số rỗng bị
từ chối, không chạy), chạy nó bằng `bash -c` như một tiến trình con (Mosh trong pseudo-terminal),
bấm giờ từ lúc khởi chạy tới lúc tiến trình thoát, rồi trả cho mô hình MỘT dòng:
`exit=<rc> bytes=<n> progress=<done>/<tổng> next: run_shell("<lệnh kế tiếp>")`, dòng cuối
`progress=<tổng>/<tổng> ALL DONE`.

MỖI tool call là một vòng hoàn chỉnh **nối → làm → ngắt**:
- W1-S1: client gốc `ssh` / `ssh3` / `mosh` chạy một lệnh W1 rồi thoát.
- W1-S2/S4, W2, W3, W4: `mux …` mở một connection MỚI với N stream, làm đúng một đơn vị công việc
  của workload gốc trên mọi stream cùng lúc (barrier), rồi đóng connection. `mux` gọi đúng mã gốc:
  W1 `DirectCoordinator.execute`, W2 `trial.run_trial` (1 mẫu 100 KiB mỗi stream), W3/W4
  `trial.run_trial` với probe = một dòng của probe gốc.

Nếu mô hình trả lời bằng văn bản khi chưa đủ số lệnh, runner giữ lượt trả lời đó rồi nối một câu
nhắc (nguyên văn):
`Not all done: <done> of <tổng> commands. Continue with run_shell("<lệnh kế tiếp>") and keep going in order.`
Nếu câu trả lời là kết quả tool tự bịa (có `<tool_response>` hoặc `progress=`):
`That was not a real tool result: nothing was run, still <done> of <tổng> commands. Only a run_shell call runs a command. Call run_shell("<lệnh kế tiếp>") now and keep going in order.`
Nếu CHƯA chạy lệnh nào mà mô hình đã trả văn bản (ví dụ tự in `done=1, 2…`), câu đó bị bỏ và
request đầu được gửi lại y nguyên, tối đa 3 lần (cột `restarts`).
12 request LLM liền không chạy thêm lệnh nào thì agent bị dừng (`status=stuck`).

Mô hình `qwen2.5:3b` trên Ollama tại PC, `temperature=0`, seed cố định, `num_ctx=24576`.
Mỗi phiên một ngữ cảnh `[system, task]`, lịch sử tích luỹ trong phiên.

## System prompt (mọi workload)

```
{system}
```
"""


def one(cfg, workload, scenario, protocol, editor):
    return P.build_task_prompt(P.build_plan(cfg, workload, scenario, protocol, editor),
                               "{session_tag}")


def markdown(cfg) -> str:
    out = [HEADER.replace("{system}", P.SYSTEM_PROMPT)]
    sections = [
        ("W1", "W1 — 5 lệnh `w1-mux-tt/src/constants.py::COMMANDS`, 100 lệnh mỗi phiên",
         [("W1-S1", p, "") for p in ("ssh", "ssh3", "mosh")]
         + [("W1-S2", "ssh", ""), ("W1-S4", "ssh3", "")]),
        ("W2", "W2 — một mẫu truyền 100 KiB gốc mỗi stream, 100 lần mỗi phiên",
         [("W2-S1", "mosh", ""), ("W2-S4", "ssh3", "")]),
        ("W3", "W3 — 6 dòng probe `w3-mux-tt/payloads/probe_text.c`, mỗi dòng một lần nối",
         [("W3-I1", "ssh", "vim"), ("W3-I4", "ssh3", "nano")]),
        ("W4", "W4 — 6 dòng probe khi có tải nền gốc, mỗi dòng một lần nối",
         [("W4-MIX", "ssh3", "vim")]),
    ]
    notes = {
        "W1": "S1 SSH3/Mosh chỉ khác tiền tố (`ssh3 -insecure -privkey … :443/ssh3-term`, "
              "`mosh … -- bash -c`); S2/S4 các giao thức khác chỉ khác tên giao thức.",
        "W2": "Các kịch bản/giao thức khác chỉ khác `--streams N` và tên giao thức.",
        "W3": "Các kịch bản khác chỉ khác `--streams N`, giao thức và editor.",
        "W4": "CMD/OUTPUT và nano chỉ khác `--scenario` và `--editor`.",
    }
    for workload, heading, cases in sections:
        out.append(f"\n## {heading}\n\n{notes[workload]}\n")
        for scenario, protocol, editor in cases:
            label = f"{scenario} {P.PROTOCOL_LABEL[protocol]}" + (f" {editor}" if editor else "")
            out.append(f"\n### {label}\n\n```\n{one(cfg, workload, scenario, protocol, editor)}```\n")
    return "".join(out)


def main(argv: list[str]) -> int:
    cfg = load_config(Path(argv[1]))
    if len(argv) > 2 and argv[2] == "--md":
        sys.stdout.write(markdown(cfg))
        return 0
    workload, scenario, protocol = argv[2], argv[3], argv[4]
    editor = argv[5] if len(argv) > 5 else ""
    print(P.SYSTEM_PROMPT, end="\n\n")
    print(one(cfg, workload, scenario, protocol, editor))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
