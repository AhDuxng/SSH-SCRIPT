# Vòng lặp agent, kiểm bằng một Ollama giả chạy trên HTTP thật.

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from emit import Emitter
from loop import run_turn
from ollama_client import OllamaClient
from tools import Toolbox

SCRIPT: list[list[dict]] = []
SEEN: list[dict] = []


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_GET(self):
        body = json.dumps({"models": [{"name": "fake:latest"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        SEEN.append(json.loads(self.rfile.read(length).decode()))
        turn = SCRIPT.pop(0) if SCRIPT else [{"done": True}]
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        for event in turn:
            self.wfile.write(json.dumps(event).encode() + b"\n")
            self.wfile.flush()


def text_event(text, done=False):
    event = {"message": {"content": text}, "done": done}
    if done:
        event.update({"prompt_eval_count": 120, "eval_count": 8})
    return event


def tool_event(name, arguments):
    return {"message": {"content": "",
                        "tool_calls": [{"function": {"name": name,
                                                     "arguments": arguments}}]},
            "done": True, "prompt_eval_count": 100, "eval_count": 5}


class LoopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeOllama)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.host = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        SCRIPT.clear()
        SEEN.clear()
        self.tmp = Path(tempfile.mkdtemp())
        self.box = Toolbox(str(self.tmp))
        self.client = OllamaClient(self.host, "fake:latest", timeout=20)

    def run_turn(self, prompt="lam viec di", **kwargs):
        self.emitter = Emitter("text")
        return run_turn(self.client, self.box, self.emitter, prompt, **kwargs)

    def test_plain_answer_finishes_in_one_call(self):
        SCRIPT.append([text_event("xong"), text_event("", done=True)])
        self.assertEqual(self.run_turn(), "completed")
        self.assertEqual(self.emitter.api_requests, 1)
        self.assertEqual(self.emitter.tool_calls, 0)

    def test_tool_call_then_answer_writes_the_file(self):
        SCRIPT.append([tool_event("write_file",
                                  {"path": "out.txt", "content": "noi dung"})])
        SCRIPT.append([text_event("DONE"), text_event("", done=True)])
        self.assertEqual(self.run_turn(), "completed")
        self.assertEqual((self.tmp / "out.txt").read_text(encoding="utf-8"),
                         "noi dung")
        self.assertEqual(self.emitter.tool_calls, 1)
        self.assertEqual(self.emitter.api_requests, 2)

    def test_context_file_goes_into_the_user_message(self):
        (self.tmp / "GEMINI.md").write_text("DAC TA RIENG", encoding="utf-8")
        SCRIPT.append([text_event("ok"), text_event("", done=True)])
        self.run_turn()
        system = SEEN[0]["messages"][0]["content"]
        user = SEEN[0]["messages"][1]["content"]
        self.assertIn("DAC TA RIENG", user)
        self.assertIn("GEMINI.md", user)
        self.assertNotIn("DAC TA RIENG", system)

    def test_user_message_lists_files_already_present(self):
        (self.tmp / "GEMINI.md").write_text("x", encoding="utf-8")
        (self.tmp / "sample.log").write_text("y", encoding="utf-8")
        SCRIPT.append([text_event("ok"), text_event("", done=True)])
        self.run_turn()
        user = SEEN[0]["messages"][1]["content"]
        self.assertIn("sample.log", user)

    def test_system_prompt_stays_small(self):
        SCRIPT.append([text_event("ok"), text_event("", done=True)])
        self.run_turn()
        system = SEEN[0]["messages"][0]["content"]
        self.assertLess(len(system), 1200, "system prompt đã phình to")

    def test_determinism_settings_are_sent(self):
        SCRIPT.append([text_event("ok"), text_event("", done=True)])
        self.run_turn()
        options = SEEN[0]["options"]
        self.assertEqual(options["temperature"], 0.0)
        self.assertEqual(options["seed"], 20260916)

    def test_tool_error_is_fed_back_instead_of_crashing(self):
        SCRIPT.append([tool_event("read_file", {"path": "../ngoai.txt"})])
        SCRIPT.append([text_event("khong doc duoc"), text_event("", done=True)])
        self.assertEqual(self.run_turn(), "completed")
        tool_message = SEEN[1]["messages"][-1]
        self.assertEqual(tool_message["role"], "tool")
        self.assertIn("ngoài thư mục làm việc", tool_message["content"])

    def test_gives_up_after_max_steps(self):
        for _ in range(4):
            SCRIPT.append([tool_event("read_file", {"path": "GEMINI.md"})])
        self.assertEqual(self.run_turn(max_steps=3), "max_steps")

    def test_unreachable_ollama_is_an_error_not_a_crash(self):
        client = OllamaClient("http://127.0.0.1:1", "fake", timeout=3)
        emitter = Emitter("text")
        self.assertEqual(run_turn(client, self.box, emitter, "x"), "error")


class TurnBudgetTest(unittest.TestCase):

    def test_budget_zero_time_stops_before_first_call(self):
        import loop as loop_module

        class KhongDuocGoi:
            model = "fake"

            def chat(self, *args, **kwargs):
                raise AssertionError("đã hết hạn mức thì không được gọi model")

        emitter = Emitter("stream-json", None)
        with tempfile.TemporaryDirectory() as folder:
            toolbox = Toolbox(folder)
            status = loop_module.run_turn(
                KhongDuocGoi(), toolbox, emitter, "làm gì đó", budget_s=0.000001)
        self.assertEqual(status, "budget")


class EmptyStepTest(unittest.TestCase):

    def test_empty_step_is_retried_once_then_reported(self):
        import loop as loop_module

        class RongLuon:
            model = "fake"

            def __init__(self):
                self.calls = 0
                self.tools_seen = []

            def __init_extra__(self):
                pass

            def chat(self, messages, tools, on_text):
                self.calls += 1
                self.tools_seen.append(list(tools))
                return "", [], {"prompt_tokens": 1, "output_tokens": 768,
                                "done_reason": "length"}

        client = RongLuon()
        emitter = Emitter("stream-json", None)
        with tempfile.TemporaryDirectory() as folder:
            status = loop_module.run_turn(
                client, Toolbox(folder), emitter, "làm gì đó")
        self.assertEqual(status, "empty")
        self.assertEqual(client.calls, 3, "phải nhắc lại đúng hai lần")
        self.assertTrue(client.tools_seen[0], "lần đầu phải có tools")
        self.assertTrue(client.tools_seen[1], "lần thử thứ nhất vẫn phải có tools")
        self.assertFalse(client.tools_seen[2], "lần thử thứ hai mới bỏ tools")


if __name__ == "__main__":
    unittest.main()
