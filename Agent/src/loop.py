"""Vòng lặp agent: hỏi model, chạy công cụ, lặp lại tới khi có câu trả lời.

System prompt cố ý **rất ngắn**. Đây không phải chi tiết thẩm mỹ: nó được gửi
lại ở mỗi lượt gọi model, và trên CPU không có GPU thì khâu nạp prompt là phần
đắt nhất. Gemini CLI tốn khoảng 17 000 token cho việc này; bản dưới đây dưới
200 token, tức nhanh hơn khoảng hai bậc ở khâu đó.
"""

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

# Hạn mức thời gian mặc định cho một lượt, tính bằng giây. Phải NHỎ HƠN
# `W5_TURN_TIMEOUT_SECONDS` của wrapper, nếu không client sẽ bỏ cuộc trước và
# lượt đo mất sạch mốc thay vì kết thúc gọn với một trạng thái đọc được.
TURN_BUDGET_S = 240.0


# Nạp tệp ngữ cảnh của thư mục làm việc, cùng quy ước với Gemini CLI.
def load_context(toolbox: Toolbox, filename: str) -> str:
    try:
        return toolbox.read_file(filename).strip()
    except Exception:
        return ""


def run_turn(client: OllamaClient, toolbox: Toolbox, emitter: Emitter,
             prompt: str, context_file: str = "GEMINI.md",
             max_steps: int = MAX_STEPS,
             budget_s: float = TURN_BUDGET_S) -> str:
    """Chạy một lượt. Trả về: completed, max_steps, budget hoặc error."""
    started_at = time.monotonic()
    empty_steps = 0
    use_tools = True
    session_id = str(uuid.uuid4())
    emitter.init(session_id, client.model)

    # Đặc tả công việc phải nằm trong TIN NHẮN NGƯỜI DÙNG, không phải system
    # prompt. Model 3B đọc lướt system prompt: khi để đặc tả ở đó, nó bỏ qua
    # và tự bịa ra tên tệp (đã quan sát: đi đọc log.txt trong khi đặc tả bảo
    # tạo analyze_log.py). Chuyển sang user message thì nó bám đúng đề.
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

        # Bước rỗng: model không trả chữ nào mà cũng không gọi công cụ nào.
        # Thường là do chạm trần num_predict giữa một lời gọi công cụ, khi đó
        # Ollama vứt cả khối (đã đo: 80 giây sinh 768 token, content rỗng,
        # tool_calls rỗng). Coi đó là "xong" thì lượt kết thúc tay trắng, nên
        # nhắc lại một lần rồi mới bỏ cuộc.
        if not tool_calls and not text.strip():
            reason = stats.get("done_reason") or "không rõ"
            if empty_steps >= 2:
                emitter.error("model trả lời rỗng ba lần liên tiếp")
                return "empty"
            empty_steps += 1
            if empty_steps == 1:
                # Lần đầu: GIỮ tools. Vai trò nào phải ghi tệp thì tắt tools là
                # cầm chắc hỏng — đã đo: vai trò `data` tụt xuống 0/1 vì lần
                # thử lại không còn công cụ để ghi.
                hint = ("Your previous reply was empty "
                        f"(reason: {reason}). Make ONE short tool call now, "
                        "and keep its arguments as short as the task allows.")
            else:
                # Lần hai: bỏ tools. Bộ phân tích tool-call của template Ollama
                # nuốt luôn phần model sinh ra khi nó không dựng nổi một lời
                # gọi hợp lệ (đã đo: done_reason=stop, 82 token, content rỗng,
                # tool_calls null). Bỏ tools thì ít nhất chữ cũng ra được.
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

    # Hết số bước mà model vẫn gọi tool: dừng và nói rõ, không giả vờ xong.
    emitter.error(f"đã dùng hết {max_steps} bước mà chưa có câu trả lời cuối")
    return "max_steps"
