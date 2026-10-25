"""Nạp mã nguồn W1–W4 gốc để IMPORT và GỌI LẠI, không sao chép, không sửa.

Bốn workload gốc dùng import phẳng (`from constants import COMMANDS`,
`from framing import ...`) và trùng tên module với nhau (`constants`, `trial`,
`framing`, `terminal_screen`). Chạy một workload mỗi tiến trình thì không sao,
nhưng test, bộ render prompt và bộ phân tích cần nhiều workload cùng lúc. Bộ
nạp này exec từng tệp nguồn dưới tên `<prefix>.<module>` và tạm thời đăng ký
cả tên trần trong `sys.modules` đúng lúc các import phẳng cần tới, rồi gỡ tên
trần đi. `from x import y` sao chép binding ngay khi import nên gỡ sau là an
toàn.

Mọi module trả về là chính module gốc, đọc từ `wN-mux-tt/src/`; không có dòng
nào của chúng được chép vào cây `AI_Agent_terminal/`.
"""

from __future__ import annotations

import importlib.util
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

REPO_DIR = Path(__file__).resolve().parents[1]

# Thứ tự nạp theo phụ thuộc nội bộ của từng workload. Tên trần trùng nhau giữa
# các workload là lý do tồn tại của bộ nạp này.
_LAYOUT = {
    "w1": ("w1-mux-tt", ("constants", "framing", "stream_adapter", "trial")),
    # run_w2 chỉ để dùng lại `load_payloads` (kiểm manifest payload).
    "w2": ("w2-mux-tt", ("constants", "framing", "terminal_screen",
                         "stream_adapter", "trial", "run_w2")),
    "w3": ("w3-mux-tt", ("constants", "terminal_screen", "interactive",
                         "probe", "trial")),
    # W4 mượn parser VT100 của W3 (run_w4.py thêm w3-mux-tt/src vào sys.path);
    # `terminal_io` của W4 import `terminal_screen` nên phải đặt alias trước.
    "w4": ("w4-mux-tt", ("constants", "probe", "background", "terminal_io",
                         "trial")),
}

_cache: dict[str, SimpleNamespace] = {}
_lock = threading.RLock()


def workload_dir(workload: str) -> Path:
    return REPO_DIR / _LAYOUT[workload][0]


def _exec_module(qualname: str, path: Path):
    spec = importlib.util.spec_from_file_location(qualname, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[qualname] = module
    spec.loader.exec_module(module)
    return module


def load(workload: str) -> SimpleNamespace:
    """Trả về namespace các module gốc của một workload: `load("w1").trial`."""
    workload = workload.lower()
    if workload not in _LAYOUT:
        raise ValueError(f"workload không hợp lệ: {workload!r}")
    with _lock:
        if workload in _cache:
            return _cache[workload]
        if str(REPO_DIR) not in sys.path:
            sys.path.insert(0, str(REPO_DIR))
        folder, order = _LAYOUT[workload]
        src = REPO_DIR / folder / "src"
        aliases: dict[str, object] = {}
        saved = {name: sys.modules.get(name) for name in order + ("terminal_screen",)}
        loaded: dict[str, object] = {}
        try:
            if workload == "w4":
                # Đúng như run_w4.py: parser màn hình lấy từ W3.
                sys.modules["terminal_screen"] = load("w3").terminal_screen
            for name in order:
                module = _exec_module(f"agent_terminal_src.{workload}.{name}",
                                      src / f"{name}.py")
                sys.modules[name] = module
                aliases[name] = module
                loaded[name] = module
        finally:
            # Gỡ tên trần: trả lại trạng thái trước khi nạp.
            for name, previous in saved.items():
                if previous is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = previous
        namespace = SimpleNamespace(workload=workload, dir=REPO_DIR / folder,
                                    src=src, **loaded)
        _cache[workload] = namespace
        return namespace


def all_workloads() -> tuple[str, ...]:
    return tuple(_LAYOUT)
