# Đồng hồ chung cho MỌI tiến trình trên cùng máy (runner, agent, mux daemon).

import time

if hasattr(time, "clock_gettime_ns") and hasattr(time, "CLOCK_MONOTONIC"):
    def mono_ns() -> int:
        return time.clock_gettime_ns(time.CLOCK_MONOTONIC)
else:
    mono_ns = time.monotonic_ns
