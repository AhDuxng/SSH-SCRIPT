"""Đồng hồ chung cho MỌI tiến trình trên cùng máy (runner, agent, mux daemon).

`time.monotonic_ns()` của CPython trên macOS có gốc riêng từng tiến trình nên
không trừ chéo được; CLOCK_MONOTONIC qua clock_gettime thì chung cả máy (Linux
lẫn macOS). t_receive_ms trừ mốc của runner với mốc của agent nên bắt buộc dùng
đồng hồ này.
"""

import time

if hasattr(time, "clock_gettime_ns") and hasattr(time, "CLOCK_MONOTONIC"):
    def mono_ns() -> int:
        return time.clock_gettime_ns(time.CLOCK_MONOTONIC)
else:  # pragma: no cover
    mono_ns = time.monotonic_ns
