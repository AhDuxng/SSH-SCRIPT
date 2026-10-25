"""Hợp đồng với wrapper của W5, kiểm bằng CHÍNH mã của wrapper.

Cả giá trị của agent này nằm ở chỗ `W5_AGENT_BIN` trỏ sang nó là W5 chạy được
ngay, không sửa dòng nào. Điều đó chỉ đúng nếu đầu ra và telemetry khớp từng
trường. Vì vậy test dưới đây import thẳng `w5_wrapper` và cho nó phân tích đúng
những gì agent phát ra, thay vì mô tả lại hợp đồng bằng lời.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Agent" / "src"))
sys.path.insert(0, str(ROOT / "old" / "w5-mux-tt" / "server"))

import w5_wrapper  # noqa: E402

from emit import Emitter  # noqa: E402


class OutputContractTests(unittest.TestCase):
    """Sự kiện của agent phải được `Wrapper.extract_text` hiểu đúng."""

    def capture(self, run) -> list[dict]:
        buffer = io.StringIO()
        original, sys.stdout = sys.stdout, buffer
        try:
            run()
        finally:
            sys.stdout = original
        return [json.loads(line) for line in buffer.getvalue().splitlines() if line]

    def test_assistant_chunk_is_extracted_as_content(self):
        events = self.capture(lambda: Emitter("stream-json").chunk("xin chao"))
        self.assertEqual(len(events), 1)
        self.assertEqual(w5_wrapper.Wrapper.extract_text(events[0]), "xin chao")

    def test_init_carries_a_session_id_the_wrapper_records(self):
        events = self.capture(lambda: Emitter("stream-json").init("abc", "m"))
        self.assertEqual(events[0]["type"], "init")
        self.assertEqual(events[0]["session_id"], "abc")

    def test_tool_events_are_not_mistaken_for_ai_content(self):
        # Wrapper chốt mốc "nội dung AI đầu tiên" bằng extract_text. Nếu khung
        # gọi tool bị tính là nội dung thì mốc c1 sẽ sớm hơn sự thật.
        def run():
            emitter = Emitter("stream-json")
            emitter.tool_use("read_file", {"path": "a"})
            emitter.tool_result("read_file", True, "noi dung", 12)
        for event in self.capture(run):
            self.assertEqual(w5_wrapper.Wrapper.extract_text(event), "")

    def test_result_event_is_not_content(self):
        events = self.capture(lambda: Emitter("stream-json").result("completed"))
        self.assertEqual(w5_wrapper.Wrapper.extract_text(events[0]), "")
        self.assertEqual(events[0]["type"], "result")

    def test_text_format_writes_plain_output(self):
        buffer = io.StringIO()
        original, sys.stdout = sys.stdout, buffer
        try:
            Emitter("text").chunk("abc")
        finally:
            sys.stdout = original
        self.assertEqual(buffer.getvalue(), "abc")


class TelemetryContractTests(unittest.TestCase):
    """Telemetry phải đếm và cộng được bằng chính hàm của wrapper."""

    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "otel.log"

    def test_wrapper_counts_requests_and_sums_durations(self):
        emitter = Emitter("text", str(self.path))
        emitter.api_response(1200, 500, 40)
        emitter.api_response(800, 100, 10)
        emitter.tool_result("read_file", True, "x", 30)
        emitter.tool_result("run_command", True, "y", 70)

        lines = self.path.read_text(encoding="utf-8").splitlines()
        # Khớp đúng cách wrapper khớp: theo hậu tố, nên nó nhận cả tên
        # `agent.*` của agent local lẫn `gemini_cli.*` của Gemini CLI.
        api = [line for line in lines if "api_response" in line]
        tool = [line for line in lines if "tool_call" in line]
        self.assertTrue(all("agent.api_response" in line for line in api))

        # Wrapper đếm số dòng api_response để ra api_requests.
        self.assertEqual(len(api), 2)
        self.assertEqual(sum(w5_wrapper._duration_ms(line) for line in api), 2000)
        self.assertEqual(sum(w5_wrapper._duration_ms(line) for line in tool), 100)

    def test_wrapper_still_accepts_gemini_cli_event_names(self):
        # Giữ khả năng chạy lại bằng Gemini CLI để đối chiếu, không phải sửa mã.
        for name in ("gemini_cli.api_response", "agent.api_response"):
            line = json.dumps({"name": name, "duration_ms": 77})
            self.assertIn("api_response", line)
            self.assertEqual(w5_wrapper._duration_ms(line), 77)

    def test_no_telemetry_file_means_no_writes_and_no_crash(self):
        emitter = Emitter("text", "")
        emitter.api_response(100)
        emitter.tool_result("read_file", True, "x", 1)
        self.assertEqual(emitter.api_requests, 1)


class FlagContractTests(unittest.TestCase):
    """Agent phải nhận đúng các cờ mà wrapper của W5 dựng ra."""

    def test_accepts_the_flags_the_wrapper_passes(self):
        sys.path.insert(0, str(ROOT / "Agent"))
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "w5_agent_cli", ROOT / "Agent" / "agent.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        args = module.build_parser().parse_args([
            "--model", "qwen2.5-coder:3b",
            "--approval-mode", "yolo",
            "--output-format", "stream-json",
            "--prompt", "Do the task in GEMINI.md.",
        ])
        self.assertEqual(args.model, "qwen2.5-coder:3b")
        self.assertEqual(args.approval_mode, "yolo")
        self.assertEqual(args.output_format, "stream-json")
        self.assertTrue(args.prompt)


if __name__ == "__main__":
    unittest.main()
