# Ghi kết quả thí nghiệm ra CSV theo schema cố định.

from __future__ import annotations

import csv
from pathlib import Path


def write_rows(path: Path, fieldnames, rows) -> None:
    fieldnames = list(fieldnames)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def write_summary(path: Path, rows) -> None:
    rows = list(rows)
    if not rows:
        raise ValueError(f"không có dòng tổng hợp cho {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def read_rows(path: Path, required=()) -> list[dict]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = set(required) - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"{path} thiếu cột: {sorted(missing)}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"không có dữ liệu trong {path}")
    return rows
