"""Agent tự nối (W1–W4): prompt bám đúng nguồn gốc, tool chặn lệnh lạ, agent chạy trọn vòng."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from AI_Agent_terminal import sources  # noqa: E402
from AI_Agent_terminal.agent_self import prompts  # noqa: E402
from AI_Agent_terminal.agent_self.clock import mono_ns  # noqa: E402
from AI_Agent_terminal.agent_self.shell_tool import ShellTool  # noqa: E402

CFG = {"SERVER_USER": "trungnt", "SERVER_HOST": "192.168.2.100", "SSH3_PRIVKEY": "~/.ssh/id_ed25519",
       "SSH3_PORT": "443", "SSH3_PATH": "/ssh3-term", "SSH3_INSECURE": "1"}
AGENT = ROOT / "AI_Agent_terminal" / "agent_self" / "agent_proc.py"


def plan_json(plan):
    return {"workload": plan.workload, "scenario": plan.scenario, "protocol": plan.protocol,
            "streams": plan.streams, "editor": plan.editor, "total": plan.total,
            "steps": [s.__dict__ for s in plan.steps]}


class PromptTests(unittest.TestCase):
    def test_w1_commands_come_from_source_verbatim(self):
        source = tuple(sources.load("w1").constants.COMMANDS)
        for protocol in ("ssh", "ssh3", "mosh"):
            plan = prompts.build_plan(CFG, "W1", "W1-S1", protocol)
            prefix = prompts.s1_prefix(CFG, protocol)
            self.assertEqual([s.command for s in plan.steps], [f"{prefix} '{c}'" for c in source])
            self.assertEqual(plan.total, 100)
        for scenario, n in (("W1-S2", 2), ("W1-S4", 4)):
            plan = prompts.build_plan(CFG, "W1", scenario, "ssh3")
            # S2/S4: mỗi lệnh là một lần nối mới với N stream, chạy lệnh trên cả N, ngắt.
            self.assertEqual([s.command for s in plan.steps],
                             [f"mux w1 ssh3 --streams {n} '{c}'" for c in source])

    def test_w2_is_one_transfer_command_repeated_100_times(self):
        for scenario, n in (("W2-S1", 1), ("W2-S2", 2), ("W2-S4", 4)):
            plan = prompts.build_plan(CFG, "W2", scenario, "ssh")
            self.assertEqual([s.command for s in plan.steps], [f"mux w2 ssh --streams {n}"])
            self.assertEqual(plan.total, 100)

    def test_w3_w4_type_the_six_lines_of_the_original_probe(self):
        w3 = sources.load("w3")
        text = w3.probe.ProbeSource(w3.dir / "payloads" / "probe_text.c").text
        self.assertEqual("".join(prompts.probe_lines()), text)
        self.assertEqual(len(prompts.probe_lines()), 6)
        plan = prompts.build_plan(CFG, "W3", "W3-I4", "ssh3", "vim")
        self.assertEqual(plan.total, 6)
        self.assertEqual(plan.steps[2].command, "mux w3 ssh3 --streams 4 --editor vim --line 3")
        plan = prompts.build_plan(CFG, "W4", "W4-MIX", "ssh", "nano")
        self.assertEqual(plan.steps[0].command, "mux w4 ssh --scenario MIX --editor nano --line 1")
        # Probe W4 trùng probe W3 từng byte (điều kiện của W4 gốc).
        w4 = sources.load("w4")
        self.assertEqual(w4.probe.ProbeSource(w4.dir / "payloads" / "probe_text.c").text, text)

    def test_every_step_is_written_in_the_prompt(self):
        cases = [("W1", "W1-S1", "mosh", ""), ("W1", "W1-S4", "ssh", ""), ("W2", "W2-S2", "ssh3", ""),
                 ("W3", "W3-I1", "mosh", "nano"), ("W4", "W4-CMD", "ssh3", "vim")]
        for workload, scenario, protocol, editor in cases:
            plan = prompts.build_plan(CFG, workload, scenario, protocol, editor)
            text = prompts.build_task_prompt(plan, "tag")
            for step in plan.steps:
                self.assertIn(f'{step.number}. run_shell("{step.command}")', text)
            self.assertIn(f"progress=<done>/{plan.total} next: <the next command to run>", text)

    def test_w1_s1_prompt_is_unchanged(self):
        plan = prompts.build_plan(CFG, "W1", "W1-S1", "ssh")
        text = prompts.build_task_prompt(plan, "{session_tag}")
        self.assertTrue(text.startswith("# Task: W1-S1 over SSH\n\n## Steps\n"
                                        "Run these 5 commands in this order, then repeat"))
        self.assertIn("W|W1|S1|SSH|done=<number of commands you completed>", text)

    def test_answer_pattern(self):
        plan = prompts.build_plan(CFG, "W3", "W3-I2", "ssh3", "vim")
        self.assertTrue(prompts.answer_pattern(plan).match("W|W3|I2|SSH3|vim|done=6"))
        self.assertFalse(prompts.answer_pattern(plan).match("W|W3|I2|SSH3|nano|done=6"))

    def test_prompt_is_identical_across_sessions(self):
        # Mã phiên không được lọt vào prompt (nó đã làm đổi hành vi model ở final low).
        plan = prompts.build_plan(CFG, "W1", "W1-S2", "ssh3")
        a = prompts.build_task_prompt(plan, "o0002_ssh3_w1-s2_r01_self")
        b = prompts.build_task_prompt(plan, "o0017_ssh3_w1-s2_r03_self")
        self.assertEqual(a, b)
        self.assertNotIn("r01", a)

    def test_system_prompt_stays_small(self):
        self.assertLess(len(prompts.SYSTEM_PROMPT), 1200)


class ShellToolTests(unittest.TestCase):
    def setUp(self):
        self.plan = prompts.build_plan(CFG, "W1", "W1-S1", "local", total=10)
        self.steps = self.plan.steps
        self.tool = ShellTool(self.plan)

    def test_rejects_commands_not_in_list(self):
        text = self.tool.call("run_shell", {"command": "rm -rf /tmp/x"})
        self.assertTrue(text.startswith("rejected"))
        self.assertEqual(self.tool.calls[-1]["rejected"], 1)
        self.assertEqual(self.tool.done, 0)

    def test_progress_and_next_and_all_done(self):
        for i in range(10):
            text = self.tool.call("run_shell", {"command": self.tool.next_step().command})
            self.assertIn(f"progress={i + 1}/10", text)
        self.assertIn("ALL DONE", text)
        self.assertTrue(all(c["in_order"] for c in self.tool.calls))
        self.assertTrue(all(isinstance(c["rc"], int) for c in self.tool.calls))

    def test_out_of_order_is_run_but_marked(self):
        text = self.tool.call("run_shell", {"command": self.steps[2].command})
        self.assertRegex(text, r"^exit=\d+ ")
        self.assertEqual(self.tool.calls[-1]["in_order"], 0)
        self.assertIn(f'next: run_shell("{self.steps[3].command}")', text)

    def test_no_command_runs_after_all_done(self):
        for _ in range(10):
            self.tool.call("run_shell", {"command": self.tool.next_step().command})
        text = self.tool.call("run_shell", {"command": self.steps[0].command})
        self.assertTrue(text.startswith("rejected: all commands are already done"))
        self.assertEqual(self.tool.done, 10)

    def test_empty_command_is_rejected_with_the_right_call_form(self):
        text = self.tool.call("run_shell", {"cmd": "uptime"})
        self.assertIn("the command argument is empty", text)
        self.assertIn(self.steps[0].command, text)
        self.assertIn('"cmd"', self.tool.calls[-1]["raw_arguments"])

    def test_next_is_never_empty_before_all_done(self):
        # Gọi bước 2 trước (lệch thứ tự) để con trỏ chạy quá cuối chuỗi sớm.
        self.tool.call("run_shell", {"command": self.steps[1].command})
        for _ in range(30):
            if self.tool.all_done():
                break
            nxt = self.tool.next_step()
            self.assertIsNotNone(nxt)
            self.tool.call("run_shell", {"command": nxt.command})
        self.assertTrue(self.tool.all_done())

    def test_call_number_is_passed_to_the_command(self):
        plan = prompts.Plan("W1", "W1-S1", "local", 1, "",
                            (prompts.Step(1, "echo $W_CALL_NO"),), 2)
        tool = ShellTool(plan)
        tool.call("run_shell", {"command": "echo $W_CALL_NO"})
        tool.call("run_shell", {"command": "echo $W_CALL_NO"})
        self.assertEqual([c["bytes"] for c in tool.calls], [2, 2])   # "1\n", "2\n"


# Ollama giả: mỗi request trả trọn một lô tool call, rồi câu trả lời.
class FakeOllama(BaseHTTPRequestHandler):
    batches: list = []
    degenerate = False
    seen: list = []
    final = "W|W1|S1|LOCAL|done=10"

    def log_message(self, *args):
        pass

    def do_POST(self):
        length = int(self.headers.get("Content-Length", 0))
        FakeOllama.seen.append(json.loads(self.rfile.read(length)))
        if FakeOllama.degenerate:
            message = {"content": "", "tool_calls": [
                {"function": {"name": "run_shell", "arguments": {"command": ""}}}]}
        elif FakeOllama.batches and FakeOllama.batches[0] == "COUNT":
            FakeOllama.batches.pop(0)
            message = {"content": "W|W1|S1|LOCAL|done=1\nW|W1|S1|LOCAL|done=2"}
        elif FakeOllama.batches and FakeOllama.batches[0] == "TEXT":
            FakeOllama.batches.pop(0)
            message = {"content": FakeOllama.final}
        elif FakeOllama.batches and FakeOllama.batches[0] == "FAKE":
            FakeOllama.batches.pop(0)
            message = {"content": "<tool_response>\nexit=0 bytes=9 progress=6/10\n</tool_response>"}
        elif FakeOllama.batches:
            batch = FakeOllama.batches.pop(0)
            message = {"content": "", "tool_calls": [
                {"function": {"name": "run_shell", "arguments": {"command": c}}} for c in batch]}
        else:
            message = {"content": FakeOllama.final}
        body = json.dumps({"message": message, "done": True, "prompt_eval_count": 100,
                           "eval_count": 10}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)


class AgentProcessTests(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.llm = {"base_url": f"http://127.0.0.1:{self.server.server_address[1]}", "model": "fake"}
        self.plan = prompts.build_plan(CFG, "W1", "W1-S1", "local", total=10)
        FakeOllama.seen = []
        FakeOllama.degenerate = False

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()

    def run_agent(self, request):
        process = subprocess.run([sys.executable, str(AGENT)], input=json.dumps(request) + "\n",
                                 capture_output=True, text=True, timeout=60)
        return [json.loads(line) for line in process.stdout.splitlines() if line.strip()]

    def test_full_round_trip_and_two_timestamps(self):
        cycle = [s.command for s in self.plan.steps]
        FakeOllama.batches = [cycle, cycle]
        request = {"prompt": prompts.build_task_prompt(self.plan, "t"),
                   "plan": plan_json(self.plan), "llm": self.llm}
        process = subprocess.Popen([sys.executable, str(AGENT)], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, text=True)
        self.assertEqual(json.loads(process.stdout.readline())["ev"], "ready")
        sent = mono_ns()
        process.stdin.write(json.dumps(request) + "\n")
        process.stdin.flush()
        events = [json.loads(line) for line in process.stdout]
        process.wait(10)
        received = next(e for e in events if e["ev"] == "received")
        result = next(e for e in events if e["ev"] == "result")
        self.assertGreater(received["mono_ns"], sent)          # cùng đồng hồ monotonic
        self.assertGreater(result["mono_ns"], received["mono_ns"])
        self.assertEqual((result["status"], result["done"], result["sequence_exact"],
                          result["rejected"]), ("completed", 10, 1, 0))
        self.assertEqual(sum(1 for e in events if e["ev"] == "call"), 10)

    def test_fabricated_tool_result_is_answered_with_a_correction(self):
        cycle = [s.command for s in self.plan.steps]
        FakeOllama.batches = [cycle, "FAKE", cycle]
        events = self.run_agent({"prompt": "x", "plan": plan_json(self.plan), "llm": self.llm})
        result = next(e for e in events if e["ev"] == "result")
        self.assertEqual((result["status"], result["hallucinated_results"]), ("completed", 1))
        third = FakeOllama.seen[2]["messages"]
        self.assertEqual([m["role"] for m in third[-2:]], ["assistant", "user"])
        self.assertTrue(third[-1]["content"].startswith("That was not a real tool result"))

    def test_text_before_any_command_restarts_the_conversation(self):
        cycle = [s.command for s in self.plan.steps]
        FakeOllama.batches = ["COUNT", cycle, cycle]
        events = self.run_agent({"prompt": "x", "plan": plan_json(self.plan), "llm": self.llm})
        result = next(e for e in events if e["ev"] == "result")
        self.assertEqual((result["status"], result["restarts"], result["nudges"]), ("completed", 1, 0))
        second = FakeOllama.seen[1]["messages"]
        self.assertEqual(len(second), 2)          # gửi lại đúng [system, task]

    def test_stall_after_progress_resets_the_context(self):
        cycle = [s.command for s in self.plan.steps]
        FakeOllama.batches = [cycle, "TEXT", "TEXT", "TEXT", cycle]
        events = self.run_agent({"prompt": "x", "plan": plan_json(self.plan), "llm": self.llm})
        result = next(e for e in events if e["ev"] == "result")
        self.assertEqual((result["status"], result["done"], result["context_resets"]),
                         ("completed", 10, 1))
        self.assertEqual(len(FakeOllama.seen[4]["messages"]), 2)   # ngữ cảnh mới [system, task]

    def test_degenerate_model_stops_as_stuck(self):
        FakeOllama.degenerate = True
        events = self.run_agent({"prompt": "x", "plan": plan_json(self.plan), "llm": self.llm,
                                 "max_stall_requests": 5})
        result = next(e for e in events if e["ev"] == "result")
        self.assertEqual((result["status"], result["done"]), ("stuck", 0))
        self.assertLessEqual(result["api_req"], 6)


if __name__ == "__main__":
    unittest.main()
