#!/usr/bin/env python3
"""Agent CLI chạy trên model local qua Ollama.

**Tương thích cờ với Gemini CLI.** Đó là chủ đích: wrapper của W5
(`w5-mux-tt/server/w5_wrapper.py`) gọi agent bằng `-p`, `--model`,
`--approval-mode` và `--output-format`, đọc đầu ra `stream-json`, và đọc
telemetry qua `GEMINI_TELEMETRY_OUTFILE`. Agent này nói đúng những thứ đó, nên
chuyển W5 từ đám mây sang model local chỉ là đổi `W5_AGENT_BIN` trong
`config.env`, không phải sửa mã.

Nó cũng đọc `GEMINI.md` của thư mục làm việc làm ngữ cảnh, nên toàn bộ
`w5-mux-tt/repo_template/` dùng lại nguyên vẹn.

Dùng:
    agent.py -p "Do the task in GEMINI.md." --output-format stream-json
    agent.py --check            kiểm Ollama và model đã sẵn sàng chưa
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from emit import Emitter, telemetry_path_from_env  # noqa: E402
from loop import MAX_STEPS, run_turn  # noqa: E402
from ollama_client import OllamaClient  # noqa: E402
from tools import Toolbox  # noqa: E402

VERSION = "0.1.0"
DEFAULT_HOST = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen2.5:3b"


def env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Agent local cho W5, tương thích cờ với Gemini CLI")
    parser.add_argument("-p", "--prompt", default="")
    parser.add_argument("-m", "--model", default=env("AGENT_MODEL", DEFAULT_MODEL))
    parser.add_argument("--output-format", default="text",
                        choices=("text", "json", "stream-json"))
    # Nhận và bỏ qua: agent này không có bước hỏi duyệt nào, mọi công cụ đã bị
    # ràng vào thư mục làm việc. Giữ cờ để wrapper không phải phân biệt.
    parser.add_argument("--approval-mode", default="yolo",
                        choices=("default", "auto_edit", "yolo", "plan"))
    parser.add_argument("--yolo", action="store_true")
    parser.add_argument("--host", default=env("OLLAMA_HOST", DEFAULT_HOST))
    parser.add_argument("--work-dir", default=env("AGENT_WORK_DIR", "."))
    parser.add_argument("--context-file", default=env("AGENT_CONTEXT_FILE",
                                                      "GEMINI.md"))
    parser.add_argument("--max-steps", type=int,
                        default=int(env("AGENT_MAX_STEPS", str(MAX_STEPS))))
    parser.add_argument("--timeout", type=float,
                        default=float(env("AGENT_TIMEOUT_SECONDS", "180")))
    parser.add_argument("--command-timeout", type=float,
                        default=float(env("AGENT_COMMAND_TIMEOUT", "60")))
    parser.add_argument("--temperature", type=float,
                        default=float(env("AGENT_TEMPERATURE", "0")))
    parser.add_argument("--seed", type=int, default=int(env("AGENT_SEED", "20260916")))
    parser.add_argument("--num-ctx", type=int, default=int(env("AGENT_NUM_CTX", "8192")))
    # Trần token đầu ra mỗi bước và hạn mức thời gian cả lượt. Hai cái này
    # chặn cùng một bệnh: model sinh liên tục không dừng (đã đo 5522 token /
    # 10 phút), làm client bỏ cuộc và mất trắng lượt đo.
    parser.add_argument("--num-predict", type=int,
                        default=int(env("AGENT_NUM_PREDICT", "768")))
    parser.add_argument("--turn-budget", type=float,
                        default=float(env("AGENT_TURN_BUDGET", "240")))
    parser.add_argument("--check", action="store_true",
                        help="kiểm Ollama và model rồi thoát")
    parser.add_argument("--version", action="store_true")
    return parser


def main(argv: list[str]) -> int:
    args = build_parser().parse_args(argv[1:])
    if args.version:
        print(VERSION)
        return 0

    client = OllamaClient(args.host, args.model, timeout=args.timeout,
                          temperature=args.temperature, seed=args.seed,
                          num_ctx=args.num_ctx, num_predict=args.num_predict)

    if args.check:
        ok, detail = client.check()
        print(("ok: " if ok else "chưa đạt: ") + detail)
        return 0 if ok else 1

    if not args.prompt.strip():
        print("thiếu -p/--prompt", file=sys.stderr)
        return 2

    work_dir = Path(args.work_dir).resolve()
    if not work_dir.is_dir():
        print(f"không có thư mục làm việc {work_dir}", file=sys.stderr)
        return 2

    toolbox = Toolbox(str(work_dir), command_timeout=args.command_timeout)
    emitter = Emitter(args.output_format, telemetry_path_from_env())
    status = run_turn(client, toolbox, emitter, args.prompt,
                      context_file=args.context_file, max_steps=args.max_steps,
                      budget_s=args.turn_budget)
    emitter.result(status)
    return 0 if status == "completed" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
