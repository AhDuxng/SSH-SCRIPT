#!/usr/bin/env python3
"""Ba đại lượng mà `analyze_qlog.py` chưa trích: pacing, chia lượt giữa các
stream, và chi phí phục hồi mất gói.

Tệp RIÊNG chứ không sửa `analyze_qlog.py`, vì tệp đó đang được `run_w2.sh` gọi
trong mọi lần đo và cột của nó đã đi vào kết quả cũ. Thêm cột vào đó là đổi
schema của dữ liệu đã thu.

Ba câu hỏi, và vì sao qlog trả lời được:

1. **Chia lượt gửi giữa các stream.** Mỗi `stream` frame mang `stream_id`, nên
   thứ tự frame chính là thứ tự bên gửi xếp lượt. Đo được: quic-go đổi stream
   ở gần như MỌI frame (2871 lần đổi trên 3056 frame, độ dài một lượt trung vị
   là 1 frame) — tức round-robin rất mịn, không gom lô theo stream.

2. **Pacing.** Khoảng cách thời gian giữa các gói liên tiếp. Ở qlog bên GỬI,
   đây là pacing thật. Ở qlog bên NHẬN, nó đã bị mạng làm méo, nên chỉ đọc
   được mức độ "tới theo cụm", không đọc được pacer đặt khoảng cách bao nhiêu.

3. **Phục hồi mất gói.** `recovery:packet_lost` kèm `trigger` phân biệt
   `reordering_threshold` với `time_threshold`; PTO đếm từ
   `recovery:loss_timer_updated`. Cả hai chỉ có ở qlog bên GỬI — bên nhận
   không tuyên bố mất gói.

Dùng:
    python3 tools/analyze_qlog_streams.py <thư-mục-qlog> [thư-mục-ra]
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter, defaultdict
from pathlib import Path

# Hai gói tới cách nhau dưới ngưỡng này coi như thuộc cùng một cụm phát.
BURST_GAP_MS = 0.2


def read_events(path: Path) -> list[dict]:
    """Đọc .sqlog (JSON-SEQ: mỗi dòng một bản ghi, có thể mở đầu bằng 0x1e)."""
    events = []
    with path.open(errors="replace") as handle:
        for line in handle:
            line = line.strip().lstrip("\x1e")
            if not line.startswith("{"):
                continue
            try:
                events.append(json.loads(line))
            except ValueError:
                continue
    return events


def stream_schedule(events: list[dict], direction: str) -> dict:
    """Thứ tự bên gửi xếp lượt giữa các stream."""
    name = f"transport:packet_{direction}"
    order: list[int] = []
    per_stream: dict[int, int] = defaultdict(int)
    for event in events:
        if event.get("name") != name:
            continue
        for frame in (event.get("data") or {}).get("frames", []) or []:
            if frame.get("frame_type") == "stream":
                order.append(frame["stream_id"])
                per_stream[frame["stream_id"]] += frame.get("length", 0)
    if not order:
        return {}

    # Gom các frame liên tiếp cùng stream thành một "lượt".
    runs = [[order[0], 1]]
    for sid in order[1:]:
        if sid == runs[-1][0]:
            runs[-1][1] += 1
        else:
            runs.append([sid, 1])
    lengths = [n for _, n in runs]

    # Chỉ tính cân bằng trên các stream CHỞ DỮ LIỆU. Stream điều khiển chỉ vài
    # chục byte sẽ kéo tỷ lệ xuống và làm con số vô nghĩa.
    payload = {k: v for k, v in per_stream.items() if v >= 1024}
    balance = (min(payload.values()) / max(payload.values())
               if len(payload) > 1 else "")
    return {
        "frames": len(order),
        "streams": len(per_stream),
        "payload_streams": len(payload),
        "bytes_per_stream": dict(sorted(per_stream.items())),
        "switches": len(runs) - 1,
        "switch_rate": round((len(runs) - 1) / len(order), 4),
        "run_median_frames": statistics.median(lengths),
        "run_mean_frames": round(statistics.mean(lengths), 2),
        "run_max_frames": max(lengths),
        "balance_min_over_max": round(balance, 4) if balance != "" else "",
        "head": " ".join(f"{s}x{n}" for s, n in runs[:16]),
    }


def pacing(events: list[dict], direction: str) -> dict:
    name = f"transport:packet_{direction}"
    times = [e["time"] for e in events
             if e.get("name") == name and isinstance(e.get("time"), (int, float))]
    gaps = [b - a for a, b in zip(times, times[1:]) if b > a]
    if not gaps:
        return {}
    ordered = sorted(gaps)
    in_burst = sum(1 for g in gaps if g < BURST_GAP_MS)
    return {
        "gaps": len(gaps),
        "gap_median_ms": round(statistics.median(ordered), 4),
        "gap_p90_ms": round(ordered[int(0.90 * len(ordered))], 4),
        "gap_p99_ms": round(ordered[int(0.99 * len(ordered))], 4),
        "gap_max_ms": round(max(ordered), 3),
        "in_burst_pct": round(100 * in_burst / len(gaps), 1),
    }


def recovery(events: list[dict]) -> dict:
    """Chi phí phục hồi mất gói. Chỉ có ý nghĩa ở qlog bên GỬI."""
    lost: Counter = Counter()
    lost_numbers: set = set()
    acked_numbers: set = set()
    pto_expired = 0
    cwnd: list[float] = []

    for event in events:
        name = event.get("name")
        data = event.get("data") or {}
        if name == "recovery:packet_lost":
            lost[data.get("trigger", "unknown")] += 1
            header = data.get("header") or {}
            if "packet_number" in header:
                lost_numbers.add(header["packet_number"])
        elif name == "recovery:loss_timer_updated":
            if data.get("timer_type") == "pto" and data.get("event_type") == "expired":
                pto_expired += 1
        elif name == "recovery:metrics_updated" and "congestion_window" in data:
            cwnd.append(data["congestion_window"])
        elif name == "transport:packet_received":
            # ACK frame cho biết bên kia đã nhận những packet number nào.
            for frame in data.get("frames", []) or []:
                if frame.get("frame_type") != "ack":
                    continue
                for span in frame.get("acked_ranges", []) or []:
                    if isinstance(span, list) and span:
                        low = span[0]
                        high = span[-1] if len(span) > 1 else span[0]
                        if high - low <= 10000:
                            acked_numbers.update(range(low, high + 1))

    # Phát lại GIẢ: gói bị tuyên bố mất nhưng sau đó vẫn được ACK. Đây là chi
    # phí thuần tuý lãng phí, và là con số `BURST_ANALYSIS.md` nói còn thiếu.
    spurious = len(lost_numbers & acked_numbers)
    return {
        "packets_lost": sum(lost.values()),
        "lost_reordering_threshold": lost.get("reordering_threshold", 0),
        "lost_time_threshold": lost.get("time_threshold", 0),
        "lost_other": sum(v for k, v in lost.items()
                          if k not in ("reordering_threshold", "time_threshold")),
        "spurious_retransmits": spurious,
        "spurious_pct_of_lost": (round(100 * spurious / len(lost_numbers), 1)
                                 if lost_numbers else ""),
        "pto_expired": pto_expired,
        "cwnd_min": int(min(cwnd)) if cwnd else "",
        "cwnd_median": int(statistics.median(cwnd)) if cwnd else "",
        "cwnd_max": int(max(cwnd)) if cwnd else "",
    }


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__.strip().splitlines()[-1], file=sys.stderr)
        return 2
    qlog_dir = Path(argv[1])
    files = sorted(qlog_dir.glob("*.sqlog")) + sorted(qlog_dir.glob("*.qlog"))
    if not files:
        print(f"không có tệp qlog trong {qlog_dir}", file=sys.stderr)
        return 1

    for path in files:
        events = read_events(path)
        role = "server" if "_server_" in path.name else "client"
        # Bên gửi payload phát `packet_sent`; bên nhận thấy `packet_received`.
        # Chọn chiều nào chở nhiều stream frame hơn thì đó là chiều dữ liệu.
        sent = stream_schedule(events, "sent")
        received = stream_schedule(events, "received")
        direction = ("sent" if sent.get("frames", 0) >= received.get("frames", 0)
                     else "received")
        sched = sent if direction == "sent" else received

        print(f"\n=== {path.name}  (vai {role}, chiều dữ liệu: packet_{direction}) ===")
        print(f"  {len(events)} sự kiện")

        if sched:
            print("\n  -- CHIA LƯỢT GIỮA CÁC STREAM --")
            print(f"     {sched['frames']} stream-frame trên {sched['streams']} stream "
                  f"({sched['payload_streams']} stream chở dữ liệu)")
            for sid, nbytes in sched["bytes_per_stream"].items():
                print(f"       stream {sid:<4} {nbytes:>12,} byte")
            print(f"     đổi stream {sched['switches']} lần "
                  f"({100*sched['switch_rate']:.0f}% số frame)")
            print(f"     một lượt liên tục: trung vị {sched['run_median_frames']:.0f} frame, "
                  f"trung bình {sched['run_mean_frames']}, tối đa {sched['run_max_frames']}")
            if sched["balance_min_over_max"] != "":
                print(f"     cân bằng giữa các stream (nhỏ nhất/lớn nhất): "
                      f"{sched['balance_min_over_max']}")
            print(f"     16 lượt đầu: {sched['head']}")

        pace = pacing(events, direction)
        if pace:
            note = ("pacing thật của bên gửi" if direction == "sent"
                    else "ĐÃ QUA MẠNG — chỉ đọc được mức độ tới theo cụm")
            print(f"\n  -- PACING ({note}) --")
            print(f"     {pace['gaps']} khoảng cách: trung vị {pace['gap_median_ms']} ms, "
                  f"p90 {pace['gap_p90_ms']}, p99 {pace['gap_p99_ms']}, "
                  f"max {pace['gap_max_ms']}")
            print(f"     tới sát nhau (<{BURST_GAP_MS} ms): {pace['in_burst_pct']}%")

        rec = recovery(events)
        print("\n  -- PHỤC HỒI MẤT GÓI --")
        if rec["packets_lost"] == 0:
            extra = "" if role == "server" else "  (bên NHẬN không tuyên bố mất gói)"
            print(f"     không có packet_lost nào{extra}")
        else:
            print(f"     mất {rec['packets_lost']} gói: "
                  f"reordering {rec['lost_reordering_threshold']}, "
                  f"time {rec['lost_time_threshold']}, khác {rec['lost_other']}")
            print(f"     phát lại GIẢ (tuyên bố mất rồi vẫn được ACK): "
                  f"{rec['spurious_retransmits']} = {rec['spurious_pct_of_lost']}%")
        print(f"     PTO hết hạn: {rec['pto_expired']}   "
              f"cwnd min/p50/max: {rec['cwnd_min']}/{rec['cwnd_median']}/{rec['cwnd_max']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
