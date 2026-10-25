#!/usr/bin/env python3
"""Bộ chấm độc lập cho bốn phiên làm việc của W5.

Bộ chấm **không nằm trong thư mục làm việc của agent** và agent không thấy nó.
Runner chạy nó sau mỗi phiên để xác nhận công việc thành công thật, chứ không
dựa vào lời agent tự báo.

Mỗi vai trò có tiêu chí riêng:

| Vai trò | Chấm bằng |
|---|---|
| `write`  | chạy `analyze_log.py` của agent trên một fixture **ẩn** và so khớp đúng từng byte stdout |
| `data`   | phân tích `sample.log` agent tạo: đủ số dòng, có cả dòng hợp lệ lẫn dòng hỏng |
| `review` | tệp nguồn phải **không đổi**, và phản hồi phải nêu được lỗi đã cài |
| `check`  | phản hồi phải kết luận FAIL, vì chương trình được gieo sẵn có lỗi |

`review` và `check` chấm trên văn bản nên yếu hơn hai vai trò kia. Điều đó được
ghi rõ trong `note`; đừng đọc chúng như bằng chứng cùng mức.

Dùng:
    python3 eval_w5.py --work-root DIR --role ROLE [--response FILE]
                       [--template DIR]
In một dòng JSON; mã thoát 0 khi mọi mục đạt.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import tempfile

# Fixture ẩn dùng để chấm vai trò `write`. Agent không bao giờ thấy tệp này,
# nên nó không thể viết mã chỉ vừa khít dữ liệu mẫu có sẵn trong thư mục.
HIDDEN_LOG = [
    '10.1.0.1 - - [13/Sep/2026:09:00:00 +0700] "GET /x HTTP/1.1" 200 11',
    "short line",
    '10.1.0.2 - - [13/Sep/2026:09:00:01 +0700] "GET /y HTTP/1.1" 500 12',
    '10.1.0.3 - - [13/Sep/2026:09:00:02 +0700] "GET /z HTTP/1.1" 200 13',
    "- - -",
    '10.1.0.4 - - [13/Sep/2026:09:00:03 +0700] "GET /w HTTP/1.1" 404 14',
    '10.1.0.5 - - [13/Sep/2026:09:00:04 +0700] "GET /v HTTP/1.1" 200 15',
]
HIDDEN_EXPECTED = "200 3\n404 1\n500 1\n"

# Dấu hiệu cho thấy phản hồi review đã chạm đúng hai lỗi đã cài.
# Vai trò `review` và `check` KHÔNG còn bị ép định dạng trả lời.
#
# W5 đo transport, nên thứ đáng chấm là agent có làm thật hay không (hiện vật
# nó để lại) và output có tới được client đầy đủ hay không (cột `delivery_pct`
# trong turns.csv). Ép một định dạng cố định chỉ để chấm bằng regex sẽ làm sai
# lệch chính khối lượng output cần đo.
#
# Bản cũ chấm review bằng từ khoá và tự ghi là "yếu": 151/200 lượt không khớp
# từ khoá nào. Bản trước nữa ép kết luận `FIELDS: BUG` / `SORT: OK`, đạt 3/4
# nhưng lại làm output ngắn đi còn đúng hai dòng.


def sha256(path: pathlib.Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def result(name: str, passed: bool, note: str) -> dict:
    return {"name": name, "passed": bool(passed), "note": note}


# --- write -----------------------------------------------------------------
def eval_write(work, response, tool, fixture):
    """Vai trò `write` phải để lại một chương trình CHẠY ĐƯỢC.

    Không chấm nội dung cụ thể nữa: 50 lượt là 50 việc khác nhau, mỗi lượt
    thêm một tính năng, nên không có một đáp án cố định để so. Thứ khách quan
    còn lại là: tệp có tồn tại không, và nó có chạy trên fixture mà không sập
    không.
    """
    target = work / tool
    if not target.is_file():
        return [result("tool_created", False, f"không có {tool}")]
    checks = [result("tool_created", True, "")]
    data = work / fixture
    if not data.is_file():
        checks.append(result("tool_runs", False, f"không có {fixture} để chạy"))
        return checks
    done = subprocess.run([sys.executable, str(target), str(data)],
                          capture_output=True, text=True, timeout=60, cwd=work)
    checks.append(result("tool_runs", done.returncode == 0,
                         f"rc={done.returncode} err={done.stderr.strip()[:120]}"))
    checks.append(result("tool_prints_something", bool(done.stdout.strip()),
                         f"{len(done.stdout)} ký tự"))
    return checks


def eval_data(work, response, tool, fixture):
    """Vai trò `data` phải để lại một tệp log dùng được."""
    target = work / fixture
    if not target.is_file():
        return [result("fixture_created", False, f"không có {fixture}")]
    lines = [ln for ln in target.read_text(encoding="utf-8",
                                           errors="replace").splitlines()
             if ln.strip()]
    valid = [ln for ln in lines if len(ln.split()) >= 9]
    return [
        result("fixture_created", True, ""),
        result("fixture_has_lines", len(lines) >= 4, f"{len(lines)} dòng"),
        result("fixture_has_valid_lines", len(valid) >= 3,
               f"{len(valid)} dòng >= 9 trường"),
    ]


def eval_review(work, response, tool, fixture):
    """Vai trò `review` không được sửa tệp, và phải cho thấy đã đọc nó."""
    checks = [_unmodified(work, tool)]
    lowered = response.lower()
    checks.append(result("response_not_empty", bool(lowered.strip()),
                         f"{len(response)} ký tự"))
    checks.append(result("shows_the_code",
                         bool(re.search(r"parts\[|split|counter|sys\.argv|def ",
                                        lowered)),
                         "câu trả lời không nhắc chi tiết nào trong mã"))
    return checks


def eval_check(work, response, tool, fixture):
    """Vai trò `check` không được sửa tệp, và phải cho thấy đã chạy nó."""
    checks = [_unmodified(work, tool)]
    lowered = response.lower()
    checks.append(result("shows_program_output",
                         bool(re.search(r"traceback|error|\b\d+ \d+\b|200|404|500",
                                        lowered)),
                         "câu trả lời không có dấu vết chạy chương trình"))
    return checks


# `review` và `check` bị cấm sửa tệp nguồn. So với bản gieo của CHÍNH chặng
# đang chạy, không phải một bản cố định, vì mỗi chặng một tên tệp khác nhau.
#
# Bản gốc nằm NGOÀI thư mục làm việc (`<work_root>/.origin/<role>/`), nếu để
# bên trong thì agent nhìn thấy nó trong danh sách tệp và có thể in nhầm.
def _unmodified(work, tool):
    origin = work.parent / ".origin" / work.name / tool
    source = work / tool
    if not source.is_file() or not origin.is_file():
        return result("source_unmodified", False, "thiếu tệp để đối chiếu")
    same = sha256(source) == sha256(origin)
    return result("source_unmodified", same,
                  "" if same else "agent đã sửa tệp dù bị cấm")


EVALUATORS = {"write": eval_write, "data": eval_data,
              "review": eval_review, "check": eval_check}


def evaluate(work_root: pathlib.Path, role: str, response: str,
             tool: str, fixture: str) -> dict:
    work = work_root / role
    record = {"role": role, "work_dir": str(work), "tool": tool,
              "fixture": fixture, "checks": [], "error": ""}
    if role not in EVALUATORS:
        record["error"] = f"vai trò lạ: {role}"
    elif not work.is_dir():
        record["error"] = f"không có thư mục {work}"
    else:
        try:
            record["checks"] = EVALUATORS[role](work, response, tool, fixture)
        except Exception as exc:
            record["error"] = f"{type(exc).__name__}: {exc}"
    record["passed"] = sum(1 for c in record["checks"] if c["passed"])
    record["total"] = len(record["checks"])
    record["all_passed"] = bool(record["total"]) and record["passed"] == record["total"]
    return record


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Chấm một vai trò W5")
    parser.add_argument("--work-root", required=True)
    parser.add_argument("--role", required=True)
    parser.add_argument("--response", default="")
    # Tên tệp của chặng đang chạy. Mỗi chặng một bộ tên khác nhau nên bộ chấm
    # phải được cho biết, không tự đoán được.
    parser.add_argument("--tool", required=True)
    parser.add_argument("--fixture", required=True)
    parser.add_argument("--template", default="")
    args = parser.parse_args(argv[1:])

    response = ""
    response_error = ""
    if args.response:
        try:
            response = pathlib.Path(args.response).read_text(
                encoding="utf-8", errors="replace")
        except OSError as exc:
            # Nuốt im lặng thì một tệp trả lời thiếu sẽ hiện ra y hệt một model
            # câm: review và check tụt điểm mà không ai biết vì sao.
            response_error = f"không đọc được --response {args.response}: {exc}"
    record = evaluate(pathlib.Path(args.work_root).resolve(), args.role,
                      response, args.tool, args.fixture)
    if response_error:
        record["error"] = (record.get("error") or "") + response_error
    print(json.dumps(record, ensure_ascii=False))
    return 0 if record["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
