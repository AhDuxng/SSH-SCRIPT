# Thống kê dùng chung cho mọi workload.

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass

DECIMALS = 3


def fmt(value) -> str:
    if value is None or value == "":
        return ""
    return f"{float(value):.{DECIMALS}f}"


def percentile(values, probability: float):
    ordered = sorted(values)
    if not ordered:
        return ""
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


@dataclass(frozen=True)
class LatencySummary:

    count: int
    mean_ms: str
    median_ms: str
    p95_ms: str
    p99_ms: str

    def as_columns(self, prefix: str = "") -> dict[str, str]:
        return {
            f"{prefix}n": self.count,
            f"{prefix}mean_ms": self.mean_ms,
            f"{prefix}median_ms": self.median_ms,
            f"{prefix}p95_ms": self.p95_ms,
            f"{prefix}p99_ms": self.p99_ms,
        }


def summarize_latency(values) -> LatencySummary:
    values = [float(item) for item in values]
    return LatencySummary(
        count=len(values),
        mean_ms=fmt(statistics.mean(values)) if values else "",
        median_ms=fmt(statistics.median(values)) if values else "",
        p95_ms=fmt(percentile(values, 0.95)),
        p99_ms=fmt(percentile(values, 0.99)),
    )


def latency_stats(values) -> dict[str, str]:
    summary = summarize_latency(values)
    return {
        "mean_ms": summary.mean_ms,
        "median_ms": summary.median_ms,
        "p95_ms": summary.p95_ms,
        "p99_ms": summary.p99_ms,
    }


def rate_pct(numerator, denominator) -> str:
    if not denominator:
        return ""
    return fmt(100.0 * numerator / denominator)


def mean_pct(values) -> str:
    numbers = [float(item) for item in values if item not in (None, "")]
    return fmt(statistics.mean(numbers)) if numbers else ""


def column(rows, name: str, predicate=None) -> list[float]:
    output = []
    for row in rows:
        if predicate is not None and not predicate(row):
            continue
        value = row.get(name, "")
        if value in (None, ""):
            continue
        output.append(float(value))
    return output
