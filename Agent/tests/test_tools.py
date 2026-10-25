"""Công cụ phải làm đúng việc và không được ra khỏi thư mục làm việc.

Agent chạy không có người giám sát, mỗi vai trò của W5 có thư mục riêng, nên
một công cụ đọc hay ghi ra ngoài thư mục ấy sẽ làm hỏng vai trò khác đang chạy
song song và làm hỏng luôn phép đo.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from tools import TOOL_NAMES, Toolbox, ToolError  # noqa: E402


class SandboxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "work").mkdir()
        (self.tmp / "secret.txt").write_text("không được đọc", encoding="utf-8")
        self.box = Toolbox(str(self.tmp / "work"))

    def test_reads_a_file_inside(self):
        (self.tmp / "work" / "a.txt").write_text("xin chao", encoding="utf-8")
        self.assertEqual(self.box.read_file("a.txt"), "xin chao")

    def test_writes_a_file_inside(self):
        self.box.write_file("b/c.txt", "noi dung")
        self.assertEqual((self.tmp / "work" / "b" / "c.txt").read_text(), "noi dung")

    def test_rejects_parent_traversal(self):
        with self.assertRaises(ToolError):
            self.box.read_file("../secret.txt")

    def test_rejects_absolute_path_outside(self):
        with self.assertRaises(ToolError):
            self.box.read_file(str(self.tmp / "secret.txt"))

    def test_rejects_write_outside(self):
        with self.assertRaises(ToolError):
            self.box.write_file("../escaped.txt", "x")
        self.assertFalse((self.tmp / "escaped.txt").exists())

    def test_rejects_empty_path(self):
        with self.assertRaises(ToolError):
            self.box.read_file("   ")

    def test_missing_file_is_a_tool_error_not_a_crash(self):
        with self.assertRaises(ToolError):
            self.box.read_file("khong-co.txt")


class CommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.box = Toolbox(str(self.tmp), command_timeout=5.0)

    def test_runs_in_the_working_directory(self):
        (self.tmp / "x.txt").write_text("", encoding="utf-8")
        out = self.box.run_command("ls")
        self.assertIn("x.txt", out)
        self.assertIn("exit=0", out)

    def test_reports_a_failing_exit_code(self):
        out = self.box.run_command("exit 3")
        self.assertIn("exit=3", out)

    def test_timeout_becomes_a_tool_error(self):
        with self.assertRaises(ToolError):
            self.box.run_command("sleep 30")


class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.box = Toolbox(str(self.tmp))

    def test_unknown_tool_is_reported_not_raised(self):
        ok, detail = self.box.call("khong_co", {})
        self.assertFalse(ok)
        for name in TOOL_NAMES:
            self.assertIn(name, detail)

    def test_errors_come_back_as_text_for_the_model(self):
        ok, detail = self.box.call("read_file", {"path": "../x"})
        self.assertFalse(ok)
        self.assertIn("ngoài thư mục làm việc", detail)

    def test_non_dict_arguments_do_not_crash(self):
        ok, _ = self.box.call("read_file", None)
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
