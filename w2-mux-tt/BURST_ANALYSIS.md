# W2 — Ảnh hưởng của `tbf burst` tới độ trễ SSH3 (QUIC) và SSHv2 (TCP), theo Reno và CUBIC

Phạm vi: các lần chạy `pi_runs_reno/{4,8,16,32}kb/high` và
`pi_runs_cubic/{8,16,32,64,128}kb/high` của `w2-mux-tt`.
Metric: `content_complete_latency_ms` (từ lúc gửi lệnh đến khi client quan sát
đủ 102.400 byte payload hợp lệ), lấy từ `results/scenario_summary.csv` và
`results/stream_summary.csv`.

---

## 0. Cấu hình thí nghiệm (Fact)

Nguồn: `../set_network.sh`, `config.env`, `results/metadata.json`.

| Tham số | Giá trị |
|---|---|
| Shaper | `tbf rate 40mbit burst $BURST latency 400ms` (root, handle 1:) |
| Emulator | `netem limit 1000 delay 20ms 16ms distribution normal loss 3%` (parent 1:1) |
| Profile | `high` |
| Áp dụng | trên **cả** client và server |
| RTT nền | 2 × 20 ms = 40 ms; jitter ±16 ms mỗi chiều |
| Payload | 102.400 byte, 25 dòng × 4.096 byte |
| Bên gửi payload | **server** (lệnh `sed` chạy trên Pi2) |
| Trial | 5 trial × 100 sample × mỗi stream |
| `SSH3_CC` | `reno` hoặc `cubic`, cùng `ssh3_commit=5b4b242d`, cùng `quic_go_version=v0.40.1-0.20240102075208` |

Biến duy nhất thay đổi giữa các thư mục `4kb/8kb/16kb/32kb/64kb/128kb` là
`BURST` trong `set_network.sh`. `rate`, `latency 400ms`, `netem limit 1000`,
`delay`, `jitter`, `loss` **không đổi**.

Kích thước truyền so với dung lượng đường truyền:
102.400 byte ở 40 Mbit/s = **20,5 ms serialization delay**. Mọi giá trị latency
đo được nằm trong khoảng 644–4.185 ms, tức **> 96 % độ trễ không phải do truyền
dữ liệu** mà do chờ RTT, loss recovery và tăng trưởng cwnd.

---

## 1. Kết quả đo (Fact)

### 1.1 `content_complete_latency` median, ms

| CC | burst | proto | W2-S1 | W2-S2 | W2-S4 |
|---|---|---|---:|---:|---:|
| Reno | 4kb | ssh | 917,1 | 1490,3 | 2674,6 |
| Reno | 4kb | **ssh3** | **1087,1** | **2114,1** | **4184,8** |
| Reno | 8kb | ssh | 897,8 | 1353,1 | 2413,2 |
| Reno | 8kb | **ssh3** | **787,9** | **1520,1** | **3009,9** |
| Reno | 16kb | ssh | 869,3 | 1376,5 | 2405,4 |
| Reno | 16kb | **ssh3** | **644,0** | **1065,2** | **2047,9** |
| Reno | 32kb | ssh | 880,0 | 1372,3 | 2479,5 |
| Reno | 32kb | **ssh3** | **646,2** | **1058,4** | **2102,4** |
| CUBIC | 8kb | ssh | 880,8 | 1364,9 | 2503,5 |
| CUBIC | 8kb | **ssh3** | **883,4** | **1635,6** | **3307,7** |
| CUBIC | 16kb | ssh | 877,7 | 1393,4 | 2350,3 |
| CUBIC | 16kb | **ssh3** | **792,6** | **1236,1** | **2395,2** |
| CUBIC | 32kb | ssh | 879,1 | 1391,2 | 2416,9 |
| CUBIC | 32kb | **ssh3** | **803,0** | **1219,2** | **2362,4** |
| CUBIC | 64kb | ssh | 897,6 | 1423,7 | 2427,9 |
| CUBIC | 64kb | **ssh3** | **780,0** | **1218,5** | **2368,3** |
| CUBIC | 128kb | ssh | 880,6 | 1374,9 | 2337,2 |
| CUBIC | 128kb | **ssh3** | **793,4** | **1230,0** | **2428,2** |

Hai quan sát định lượng:

1. **SSH (TCP) gần như không phụ thuộc burst.** W2-S1 median dao động
   869,3–917,1 ms trên toàn bộ 9 lần chạy (biên độ 5,5 %), không có xu hướng
   đơn điệu theo burst.
2. **SSH3 (QUIC) phụ thuộc mạnh vào burst và bão hòa tại burst ≈ 16 kb.**
   - Reno W2-S1: 1087,1 → 787,9 → 644,0 → 646,2 ms (4→8→16→32 kb), giảm 40,6 %.
   - CUBIC W2-S1: 883,4 → 792,6 → 803,0 → 780,0 → 793,4 ms (8→128 kb).
     Từ 16 kb trở lên biến động ≤ 3 %.

### 1.2 Tỷ số SSH3/SSH (`ssh3_vs_ssh.csv`, median latency)

| CC | burst | W2-S1 | W2-S2 | W2-S4 |
|---|---|---:|---:|---:|
| Reno | 4kb | 1,185 | 1,419 | 1,565 |
| Reno | 8kb | 0,878 | 1,123 | 1,247 |
| Reno | 16kb | **0,741** | **0,774** | **0,851** |
| Reno | 32kb | **0,734** | **0,771** | **0,848** |
| CUBIC | 8kb | 1,003 | 1,198 | 1,321 |
| CUBIC | 16kb | 0,903 | 0,887 | 1,019 |
| CUBIC | 32kb | 0,913 | 0,876 | 0,977 |
| CUBIC | 64kb | 0,869 | 0,856 | 0,975 |
| CUBIC | 128kb | 0,901 | 0,895 | 1,039 |

**Kết luận trực tiếp:** kết luận "SSH3 chậm hơn SSHv2 dưới loss cao" chỉ đúng
với `burst ≤ 8kb`. Với `burst ≥ 16kb` và Reno, SSH3 nhanh hơn SSHv2 ở cả ba
kịch bản (0,73–0,85×). Chiều của kết luận bị đảo bởi **một tham số của
shaper trên bàn thí nghiệm**, không phải bởi transport.

### 1.3 Bộ đếm mạng, phía server (bên gửi payload), W2-S1

Nguồn: `results/network_summary.csv`, cột lấy từ `tc -s qdisc` (hiệu số trước/sau trial).

| CC | burst | proto | gói (segments) | drop events | drop% | byte dây / byte payload |
|---|---|---|---:|---:|---:|---:|
| Reno | 4kb | ssh | 41.519 | 1.141 | 2,675 | 1,162 |
| Reno | 4kb | ssh3 | 52.646 | 1.383 | 2,560 | **1,383** |
| Reno | 8kb | ssh | 40.930 | 1.024 | 2,441 | 1,144 |
| Reno | 8kb | ssh3 | 48.757 | 849 | 1,711 | 1,286 |
| Reno | 16kb | ssh | 40.943 | 968 | 2,310 | 1,145 |
| Reno | 16kb | ssh3 | 47.063 | 561 | 1,178 | 1,240 |
| Reno | 32kb | ssh | 41.020 | 964 | 2,296 | 1,146 |
| Reno | 32kb | ssh3 | 46.969 | 522 | 1,099 | **1,239** |
| CUBIC | 8kb | ssh3 | 45.120 | 685 | 1,495 | 1,189 |
| CUBIC | 16kb | ssh3 | 44.886 | 519 | 1,143 | 1,171 |
| CUBIC | 32kb | ssh3 | 44.465 | 524 | 1,165 | 1,171 |

Chuẩn hoá theo hàng `ssh` của **cùng lần chạy** (loại nhiễu giữa các ngày đo):

| burst | drop%(ssh3) / drop%(ssh) |
|---|---:|
| 4kb (reno) | 0,96 |
| 8kb (reno) | 0,70 |
| 16kb (reno) | 0,51 |
| 32kb (reno) | 0,48 |
| 8kb (cubic) | 0,61 |
| 16kb (cubic) | 0,52 |
| 32kb (cubic) | 0,50 |

### 1.4 Số gói chiều client (chủ yếu là ACK), W2-S1

| CC | burst | ssh3 client packets | ssh client packets |
|---|---|---:|---:|
| Reno | 4kb | **36.592** | 38.094 |
| Reno | 8kb | 23.429 | 35.761 |
| Reno | 16kb | **16.158** | 35.415 |
| Reno | 32kb | 16.423 | 35.480 |
| CUBIC | 8kb | 19.118 | 35.837 |
| CUBIC | 16kb | 15.551 | 35.612 |
| CUBIC | 32kb | 15.659 | 35.184 |

Cùng khối lượng dữ liệu nhận (500 transfer × ~82 gói QUIC ≈ 41.000 gói), số gói
client giảm **55 %** khi burst tăng từ 4 kb lên 32 kb, trong khi số gói của
client SSH gần như không đổi.

---

## 2. Cơ chế

### 2.1 Hằng số liên quan trong quic-go (Fact — đọc trực tiếp từ cây nguồn đã build)

Cây nguồn: `stream_mux/.build/quic-go-cubic-1083d1fb8f98-*`.

| Hằng số | Giá trị | Vị trí |
|---|---|---|
| `MaxLargePacketBufferSize` (buffer GSO) | **20 × 1024 = 20.480 B** | `internal/protocol/protocol.go:114` |
| `MaxPacketBufferSize` | 1.452 B | `internal/protocol/protocol.go:111` |
| `InitialPacketSizeIPv4` | 1.252 B | `internal/protocol/params.go:12` |
| `maxBurstSizePackets` (pacer) | 10 | `internal/congestion/pacer.go:9` |
| `initialCongestionWindow` | 32 gói | `internal/congestion/cubic_sender.go:19` |
| `renoBeta` | 0,7 | `internal/congestion/cubic_sender.go:17` |
| CUBIC `beta` | 0,7 | `internal/congestion/cubic.go:30` |
| `packetThreshold` | 3 | `internal/ackhandler/sent_packet_handler.go:21` |
| `timeThreshold` | 9/8 | `internal/ackhandler/sent_packet_handler.go:19` |
| `packetsBeforeAck` | 2 | `internal/ackhandler/received_packet_tracker.go:13` |
| `MaxAckDelay` | 25 ms | `internal/protocol/params.go:164` |
| Cờ tắt GSO | `QUIC_GO_DISABLE_GSO` | `sys_conn_helper_linux.go:61` |

Vòng gửi GSO (`connection.go:1916` `sendPacketsWithGSO`) nhồi packet vào một
buffer lớn chừng nào
`buf.Len() + maxSize <= buf.Cap()` (`connection.go:1948`), rồi gửi cả buffer
bằng **một** `sendmsg` với `UDP_SEGMENT` (`sys_conn_oob.go:240–246`).
Với `maxSize ≈ 1.252–1.392 B` và `Cap = 20.480 B`, một batch chứa tối đa
14–16 datagram; pacer giới hạn thực tế thường ở `10 × 1.252 = 12.520 B`.

### 2.2 Chuỗi nhân quả (Suy luận mạnh — dựa trên mã nguồn Linux, chưa đo trực tiếp trên Pi)

Đường đi của một batch GSO từ socket tới dây:

```
quic-go sendmsg(UDP_SEGMENT, ~12.5 kB)
        ↓  một skb duy nhất, gso_segs ≈ 10
tbf_enqueue()              [root qdisc]
        ↓  if qdisc_pkt_len(skb) > q->max_size  → tbf_segment()
netem_enqueue()            [child qdisc]
        ↓  MỘT lần rút loss_event()  +  MỘT lần rút delay ~ N(20 ms, 16 ms)
tfifo (xếp theo time_to_send) → tbf_dequeue() ở 40 Mbit/s → NIC
```

Hai tính chất của Linux quyết định toàn bộ hiệu ứng:

1. `net/sched/sch_tbf.c :: tbf_enqueue()` — nếu `qdisc_pkt_len(skb) > q->max_size`
   và skb là GSO thì gọi `tbf_segment()`, tách thành từng skb 1.252 B rồi
   enqueue **riêng lẻ** xuống qdisc con. `q->max_size` được suy ra từ tham số
   `burst`, tức `max_size ≈ burst`.
2. `net/sched/sch_netem.c :: netem_enqueue()` — mô hình `loss` và `delay/jitter`
   được rút **một lần cho mỗi skb**, không phải cho mỗi segment (netem chỉ tách
   GSO khi bật `corrupt`).

Hệ quả trực tiếp:

| burst | max_size ≈ | batch GSO 12,5 kB | Hệ quả |
|---|---|---|---|
| 4 kb | 4.096 B | bị `tbf_segment()` | 10 lần rút loss độc lập, **10 delay độc lập** |
| 8 kb | 8.192 B | phần lớn bị tách | phần lớn vẫn độc lập |
| 16 kb | 16.384 B | **đi nguyên** | 1 lần rút loss, **1 delay chung** |
| 32–128 kb | ≥ 32.768 B | đi nguyên | như trên, không cải thiện thêm |

Điểm bão hoà dự đoán từ hằng số nguồn (`MaxLargePacketBufferSize = 20 kB`,
pacer 12,5 kB) là **burst ≈ 12–20 kb**. Điểm bão hoà đo được là **16 kb**, và
64 kb/128 kb không cải thiện thêm (§1.1). Đây là một **dự đoán định lượng được
xác nhận**, không phải giải thích hậu nghiệm.

### 2.3 Hai cơ chế hệ quả, tách bạch

#### (a) Reordering — cơ chế chi phối

Khi `tbf_segment()` tách batch, mỗi datagram nhận một delay độc lập từ
N(20 ms, 16 ms). Chênh lệch delay giữa hai gói liền kề trong cùng batch có độ
lệch chuẩn ≈ 16·√2 ≈ 22,6 ms, trong khi khoảng cách phát của chúng chỉ
≈ 1.252 B / 40 Mbit/s ≈ 0,25 ms. **Xác suất đảo thứ tự xấp xỉ 50 % cho mỗi cặp
gói liền kề.** netem xếp hàng theo `time_to_send` nên thứ tự phát ra chính là
thứ tự thời gian đã đảo.

Khi batch đi nguyên, toàn bộ 10 datagram trong batch dùng chung một delay và
rời netem liền nhau, đúng thứ tự. Chỉ còn đảo thứ tự **giữa các batch**, mà các
batch cách nhau theo nhịp pacing.

Bằng chứng đo được: số gói chiều client (§1.4).
`receivedPacketTracker.maybeQueueACK` (`received_packet_tracker.go:104–147`)
xếp hàng ACK ngay lập tức khi `wasMissing` hoặc `hasNewMissingPackets()`, ngược
lại chỉ ACK mỗi 2 gói ack-eliciting (`packetsBeforeAck = 2`).

- Trạng thái không đảo thứ tự → kỳ vọng ≈ 41.000/2 ≈ 20.500 ACK.
  Đo được ở 32 kb: **16.423** (thấp hơn vì ACK còn được gộp trong vòng gửi).
- Ở 4 kb: **36.592** ACK / ~41.000 gói dữ liệu ≈ **0,89 ACK mỗi gói** → gần như
  mọi gói đều kích hoạt nhánh "có gói thiếu" → đảo thứ tự gần như liên tục.

Hệ quả tiếp theo, ở phía sender: `detectLostPackets()`
(`sent_packet_handler.go:606–648`) tuyên bố mất gói khi
`largestAcked >= packetNumber + 3` (packet threshold, RFC 9002 §6.1.1).
Với đảo thứ tự ~50 % mỗi cặp, ngưỡng 3 gói bị vượt thường xuyên **dù gói không
hề mất** → phát lại giả **và** gọi `OnCongestionEvent()` → `cwnd × 0,7`.
Bằng chứng: `wire_bytes_per_payload_byte` của ssh3 là 1,383 ở 4 kb so với
1,239 ở 32 kb — chi phí byte trên dây giảm 10,4 điểm phần trăm.

#### (b) Cấu trúc chùm của mất gói

Tỷ lệ mất gói **trung bình** không đổi: mỗi gói vẫn nằm trong một skb có xác
suất mất 3 %, nên phần trăm gói bị mất vẫn ≈ 3 % ở mọi burst. Cột
`netem_drop_pct` giảm (§1.3) vì bộ đếm `dropped` của qdisc tăng **1 cho mỗi skb
bị bỏ**, còn bộ đếm `packets` tăng theo `gso_segs`
(`include/net/sch_generic.h :: bstats_update`). Vì vậy con số ở §1.3 đo
**số sự kiện mất gói**, không đo tỷ lệ byte mất.

Điều thay đổi là **số sự kiện**: giảm khoảng 2× so với TCP cùng run (§1.3, cột
chuẩn hoá 0,96 → 0,48). Với 100 KiB ≈ 82 gói QUIC và loss 3 %, kỳ vọng ~2,5 gói
mất mỗi transfer:

- burst nhỏ: ~2,5 sự kiện độc lập, rải trên nhiều round → nhiều lần
  `OnCongestionEvent()` riêng biệt → nhiều lần `cwnd × 0,7`.
  (`cubic_sender.go:191–194` chỉ gộp các mất gói có
  `packetNumber <= largestSentAtLastCutback` thành một sự kiện, tức gộp
  **trong cùng một round**, không gộp giữa các round.)
- burst lớn: ~1 sự kiện chứa cả chùm → một lần cắt cwnd.

Cả hai cơ chế (a) và (b) cùng chiều và **chưa được tách rời bằng dữ liệu hiện
có**. Xem §5 để biết thí nghiệm tách.

### 2.4 Vì sao SSHv2/TCP không bị ảnh hưởng

TSO của Linux TCP gộp tới 64 KiB mỗi skb — lớn hơn `max_size` ở **mọi** giá trị
burst đã thử (4–128 kb). Do đó `tbf_segment()` tách skb TCP trong mọi cấu hình,
và TCP luôn chịu cùng một quá trình loss/reorder theo từng gói. Bằng chứng:
`drop%` của ssh nằm trong 2,20–2,68 % ở cả 9 lần chạy, và latency phẳng (§1.1).

Điều này cũng có nghĩa **TCP chịu đảo thứ tự nặng trong mọi cấu hình** — nhưng
nó chịu được, vì Linux TCP có:

- DSACK (RFC 2883) + `tcp_try_undo_dsack()` để **hoàn tác** việc giảm cwnd sau
  phát lại giả. Bằng chứng đo được: `tcp_dsack_recv` = 2.036–2.311 mỗi lần chạy
  W2-S1 phía server (≈ 4 DSACK mỗi transfer);
- RACK-TLP (RFC 8985) với cửa sổ reordering học động, thay cho ngưỡng cố định
  3 gói;
- `tcp_retrans_pct` ≈ 11–13 % (cao hơn hẳn 3 % loss thực) trong khi
  `wire_bytes_per_payload_byte` chỉ 1,14 → TCP phát lại giả rất nhiều nhưng
  không bị phạt về cwnd.

**quic-go v0.40 không có cơ chế tương đương**: không DSACK, không undo, ngưỡng
reordering cố định `packetThreshold = 3`. Đây là khác biệt thật giữa hai
implementation (không phải giữa TCP và QUIC như hai giao thức — RFC 9002 §6.1.2
cho phép, nhưng không bắt buộc, điều chỉnh ngưỡng theo reordering quan sát được).

---

## 3. Reno so với CUBIC

### 3.1 Số liệu

`content_complete` median (ms), chênh lệch CUBIC − Reno:

| burst | W2-S1 Reno | W2-S1 CUBIC | Δ | W2-S4 Reno | W2-S4 CUBIC | Δ |
|---|---:|---:|---:|---:|---:|---:|
| 8kb | 787,9 | 883,4 | +95,5 (+12,1 %) | 3009,9 | 3307,7 | +297,8 (+9,9 %) |
| 16kb | 644,0 | 792,6 | +148,6 (+23,1 %) | 2047,9 | 2395,2 | +347,3 (+17,0 %) |
| 32kb | 646,2 | 803,0 | +156,8 (+24,3 %) | 2102,4 | 2362,4 | +260,0 (+12,4 %) |

Reno nhanh hơn CUBIC ở **mọi** cấu hình đã đo, và khoảng cách **tăng** khi burst
tăng.

### 3.2 Cơ chế (Fact — đọc từ mã nguồn)

Multiplicative decrease của hai thuật toán trong quic-go **giống hệt nhau**:
`renoBeta = 0.7` (`cubic_sender.go:17`) và CUBIC `beta = 0.7` (`cubic.go:30`),
cùng đường mã `OnCongestionEvent` (`cubic_sender.go:190–212`). Vậy khác biệt
nằm hoàn toàn ở **luật tăng**.

**Reno** (`cubic_sender.go:242–248`): `+1 MSS` mỗi khi số gói được ACK đạt
`cwnd/MSS`, tức **+1 MSS mỗi RTT**.

**CUBIC** (`cubic.go :: CongestionWindowAfterAck`) trả về
`max(W_cubic, W_est)` (`cubic.go:203–207`).

*Thành phần cubic*: `delta = 410 · offset³ · MSS >> 40`, với `offset` tính theo
đơn vị 2^10 giây⁻¹. Với `delayMin ≈ 40 ms`:

| t từ epoch | elapsedTime (đơn vị) | delta (byte) |
|---|---:|---:|
| 40 ms (1 RTT) | 81 | **0** (0,26 trước khi làm tròn số nguyên) |
| 200 ms (5 RTT) | 245 | **6** |
| 540 ms | 593 | **97** |

Với MSS = 1.252 B, thành phần cubic đóng góp **dưới 1 MSS trong suốt cả một
transfer 100 KiB** (0,6–3 s). Nó thực tế bằng 0 ở thang thời gian này.

*Thành phần TCP-friendly*:
`estimatedTCPcwnd += ackedBytes · α · MSS / estimatedTCPcwnd` với
`α = 3·(1−β)/(1+β) = 3·0,3/1,7 = 0,529` (`cubic.go:89–95`).
Trong một RTT, `ackedBytes ≈ cwnd`, nên mức tăng là **≈ 0,53 MSS mỗi RTT**.

→ **Trong vùng vận hành này, CUBIC của quic-go tăng cwnd với tốc độ
≈ 0,53 MSS/RTT, bằng khoảng 53 % tốc độ của Reno (1,0 MSS/RTT), trong khi hai
thuật toán cắt cwnd giống hệt nhau (×0,7).**

Một yếu tố củng cố: `Cubic.OnApplicationLimited()` (`cubic.go:113–125`) đặt lại
`c.epoch` mỗi khi `isCwndLimited()` sai. Workload W2 gửi 100 KiB rồi dừng ở
barrier trước sample kế tiếp, tức **thường xuyên application-limited**. Epoch bị
reset liên tục → `elapsedTime` luôn nhỏ → đường cong cubic vĩnh viễn nằm ở phần
phẳng gần gốc. Việc thành phần cubic bằng 0 vì vậy mang tính **cấu trúc của
workload**, không phải ngẫu nhiên.

Lưu ý về thuật ngữ: "Reno" của quic-go **không phải** RFC 5681 Reno — nó dùng
β = 0,7 thay vì 0,5. Nó là "MD 0,7 + AI 1 MSS/RTT", hung hăng hơn cả Reno chuẩn
lẫn CUBIC của chính quic-go trong vùng này. Đây là lý do nó thắng ở đây, chứ
không phải vì "Reno tốt hơn CUBIC".

### 3.3 Vì sao khoảng cách Reno–CUBIC **tăng** theo burst

Ở `burst = 8kb`, mật độ sự kiện cắt cwnd rất cao (đảo thứ tự liên tục, §2.3a).
cwnd bị ghim gần sàn `minCongestionWindowPackets = 2` cho cả hai thuật toán, nên
luật tăng gần như không có cơ hội thể hiện: Δ = +12,1 %.

Ở `burst ≥ 16kb`, số sự kiện cắt giảm ~2× và cwnd có khoảng thời gian tự do
tăng giữa hai sự kiện. Khi đó chênh lệch 1,0 vs 0,53 MSS/RTT mới chuyển thành
chênh lệch số RTT hoàn thành: Δ = +23,1 %.

Nói cách khác: **burst quyết định tần suất sự kiện tắc nghẽn; tần suất đó quyết
định mức độ mà luật tăng của congestion control ảnh hưởng tới độ trễ.** Hai biến
này không cộng tuyến tính.

---

## 4. Figure 6 — độ trễ theo từng stream

Nguồn: `figures/figure_6_per_stream_content_complete_median.png`,
số liệu gốc `results/stream_summary.csv`.

W2-S4, median mỗi stream (ms):

| CC / burst | SSH s0 | s1 | s2 | s3 | biên độ | SSH3 s0 | s1 | s2 | s3 | biên độ |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Reno 8kb | 2343,6 | 2425,2 | 2425,2 | 2543,7 | **200,1** | 3011,4 | 3024,2 | 3014,5 | 2985,3 | **38,9** |
| Reno 16kb | 2428,4 | 2363,3 | 2399,1 | 2434,9 | **71,6** | 2040,6 | 2044,3 | 2051,9 | 2047,6 | **11,3** |
| Reno 32kb | 2393,4 | 2417,3 | 2532,5 | 2541,0 | **147,6** | 2111,7 | 2103,4 | 2095,6 | 2105,5 | **16,1** |
| CUBIC 8kb | 2460,7 | 2510,7 | 2483,0 | 2578,7 | **118,0** | 3320,3 | 3298,0 | 3306,8 | 3301,3 | **22,3** |
| CUBIC 32kb | 2396,1 | 2459,0 | 2433,3 | 2395,3 | **63,7** | 2364,3 | 2351,1 | 2377,0 | 2354,5 | **25,9** |

Hai kết quả độc lập với câu hỏi burst:

1. **Công bằng giữa các stream: SSH3 tốt hơn SSHv2 một cách nhất quán.** Biên độ
   giữa 4 stream của SSH3 là 11–39 ms; của SSH là 64–200 ms, tức lớn hơn 3–13
   lần. Điều này đúng ở mọi burst và cả hai thuật toán CC.
   Cơ chế: quic-go phục vụ các QUIC stream trong cùng một connection bằng
   scheduler round-robin trên một congestion controller duy nhất, trong khi
   OpenSSH ghép 4 session channel lên **một** byte stream TCP — thứ tự byte của
   TCP quyết định thứ tự hoàn thành, và channel nào được ghi trước sẽ chiếm chỗ
   trước. Bằng chứng bổ trợ: `first_byte_median` của SSH ở W2-S4 chênh nhau
   833,7–1034,3 ms (Reno 32kb) trong khi SSH3 chỉ 459,0–479,5 ms.
2. **Mosh chỉ đo ở W2-S1** (381,8 ms ở Reno 16kb) và **không so sánh trực tiếp
   được** với hai giao thức kia: Mosh đồng bộ trạng thái màn hình, không phải
   luồng byte lossless, nên nó được phép bỏ qua các trạng thái trung gian
   (`README.md`, `metadata.json :: skipped_configurations`).

---

## 5. Điều đã xác lập, điều còn suy luận, điều cần kiểm chứng

### Đã xác lập (Confirmed)

- `tbf burst` là biến duy nhất khác nhau giữa các thư mục; mọi tham số mạng khác
  không đổi.
- SSH (TCP) không phụ thuộc burst; SSH3 (QUIC) phụ thuộc mạnh và bão hoà ở
  ≈ 16 kb.
- Chiều của kết luận SSH3 vs SSHv2 bị đảo bởi burst.
- Reno của quic-go nhanh hơn CUBIC của quic-go ở mọi cấu hình đã đo.
- MD của Reno và CUBIC trong quic-go giống hệt nhau (β = 0,7); khác biệt nằm ở
  luật tăng: 1,0 vs ≈ 0,53 MSS/RTT ở thang thời gian của workload này.
- SSH3 công bằng hơn SSHv2 giữa các stream đồng thời (biên độ nhỏ hơn 3–13 lần).

### Suy luận mạnh, chưa đo trực tiếp (Strongly supported)

- Cơ chế `tbf_segment()` cắt batch GSO của quic-go khi `burst < ~12–20 kB`, làm
  mỗi datagram nhận một lần rút loss và một delay độc lập.
  Hậu thuẫn: điểm bão hoà đo được (16 kb) khớp hằng số nguồn
  `MaxLargePacketBufferSize = 20 kB` và pacer `10 × 1252 = 12,5 kB`; số ACK phía
  client giảm 55 %; `drop events` chuẩn hoá giảm từ 0,96 xuống 0,48.
- Đảo thứ tự (chứ không phải mất gói) là cơ chế chi phối: `netem_drop_pct` chỉ
  đếm **sự kiện**, không đếm tỷ lệ byte mất, nên tỷ lệ mất trung bình vẫn ≈ 3 %
  ở mọi burst; thứ thay đổi mạnh nhất là tín hiệu reordering (số ACK).

### Chưa xác định (Uncertain)

- Tỷ trọng giữa cơ chế (a) reordering và cơ chế (b) chùm mất gói.
- Đóng góp của PTO. `getScaledPTO` (`sent_packet_handler.go:492`) dùng
  `rttStats.PTO(includeMaxAckDelay)`; theo RFC 9002 §6.2.1,
  `PTO = srtt + max(4·rttvar, kGranularity) + max_ack_delay` với
  `max_ack_delay = 25 ms` (`params.go:164`), trong khi RTO của TCP không cộng
  thành phần này. Với jitter ±16 ms làm rttvar phồng lên, PTO ước tính
  ≈ 40 + 4·13 + 25 ≈ 117 ms mỗi lần. **Chưa có số đo** — cần qlog.
- Giá trị `max_size` thực tế của tbf trên kernel của Pi (phụ thuộc phiên bản
  kernel và bảng rate).

### Thí nghiệm kiểm chứng, theo thứ tự chi phí tăng dần

**T1 — Test quyết định, một biến môi trường.** Tắt GSO ở **server** (bên gửi
payload):

```bash
# [SERVER]
sudo systemctl edit ssh3-server
#   [Service]
#   Environment=QUIC_GO_DISABLE_GSO=1
sudo systemctl restart ssh3-server
# [CLIENT] chạy lại toàn bộ thang burst
for B in 4kb 8kb 16kb 32kb; do
  # sửa BURST trong set_network.sh trên CẢ HAI máy rồi:
  sudo ./set_network.sh eth0 high
  env TRIALS_PER_COMBINATION=5 SAMPLES_PER_STREAM_PER_TRIAL=100 \
      PROTOCOLS=ssh3,ssh SCENARIOS=W2-S1 \
      RESULT_DIR=artifacts/nogso-$B bash run_w2.sh config.env
done
```

Dự đoán nếu cơ chế §2.2 đúng: **toàn bộ phụ thuộc burst của SSH3 biến mất**, mọi
burst cho kết quả xấp xỉ giá trị 4 kb hiện nay (≈ 1.050–1.100 ms ở W2-S1 Reno).
Nếu SSH3 vẫn nhanh lên theo burst, giả thuyết GSO sai.

**T2 — Đo trực tiếp mức gộp skb.** Trên server, trong lúc chạy một trial:

```bash
# [SERVER]
sudo bpftrace -e '
  kprobe:netem_enqueue {
    $skb = (struct sk_buff *)arg0;
    @segs = hist(((struct skb_shared_info *)($skb->head + $skb->end))->gso_segs);
  }'
```

Dự đoán: histogram tập trung ở 1 khi `burst = 4kb`, và có mode ở ~10 khi
`burst = 32kb`.

**T3 — Tách reordering khỏi mất gói.** Chạy thang burst với hai profile nhân tạo:

- `delay 20ms 16ms distribution normal loss 0%` → chỉ có reordering;
- `delay 20ms 0ms loss 3%` → chỉ có mất gói, không reordering.

Nếu phụ thuộc burst chỉ xuất hiện ở profile thứ nhất, cơ chế (a) chi phối.

**T4 — qlog phía server** (theo `ABLATION.md`, phần qlog). Ba đại lượng cần đọc
từ `qlog_summary.csv`:

- `lost_reordering_threshold` so với `lost_time_threshold` — dự đoán: tỷ trọng
  `reordering_threshold` rất cao ở burst nhỏ;
- số packet bị tuyên bố mất nhưng **sau đó được ACK** (phát lại giả) — không có
  sẵn trong công cụ hiện tại, cần bổ sung vào `tools/analyze_qlog.py`;
- `cwnd_median_bytes` theo burst, và `pto_count_max`.

**T5 — Bàn thí nghiệm công bằng.** Để so sánh transport thay vì so sánh mức gộp
skb, vô hiệu hoá offload ở cả hai đầu và cả hai giao thức:

```bash
# [CLIENT] và [SERVER]
sudo ethtool -K eth0 tso off gso off gro off
# [SERVER]
Environment=QUIC_GO_DISABLE_GSO=1
```

Khi đó cả TCP lẫn QUIC đều phát từng gói riêng, netem áp loss và jitter theo
từng gói cho cả hai. Kết hợp thêm `mss_clamp 1215` (V1 trong `ABLATION.md`) để
cân bằng số gói trên cùng khối lượng payload.

---

## 6. Lỗ hổng trong ma trận dữ liệu hiện tại

| Thiếu | Ảnh hưởng |
|---|---|
| CUBIC × 4kb | không xác nhận được CUBIC cũng suy giảm ở burst nhỏ như Reno |
| Reno × 64kb, 128kb | không xác nhận được Reno cũng bão hoà và phẳng như CUBIC |
| profile `low`/`medium` × thang burst | không biết hiệu ứng có phụ thuộc mức loss/jitter không; theo cơ chế §2.3a, hiệu ứng phải **biến mất** khi jitter = 0 |
| Lặp lại | 5 trial mỗi cấu hình, các lần chạy trải từ 31/08 đến 02/09, chưa có khoảng tin cậy |

Khuyến nghị tối thiểu trước khi đưa vào báo cáo: bổ sung `cubic/4kb`,
`reno/64kb`, và toàn bộ thang burst cho profile `low` (jitter 0 ms, loss 0 %) —
ô `low` là control quan trọng nhất vì cơ chế dự đoán **không** có hiệu ứng burst
ở đó.

---

## 7. Câu trả lời ngắn cho câu hỏi ban đầu

Burst của `tbf` không làm thay đổi băng thông, RTT nền, hay tỷ lệ mất gói trung
bình. Nó thay đổi **kích thước đơn vị mà netem áp mô hình loss và jitter lên**.

- Burst nhỏ → batch GSO của quic-go bị `tbf_segment()` cắt nhỏ → mỗi datagram
  QUIC nhận một delay ngẫu nhiên độc lập → đảo thứ tự gần như liên tục → ngưỡng
  reordering cố định 3 gói của quic-go tuyên bố mất gói giả → phát lại thừa và
  cwnd bị cắt ×0,7 nhiều lần → SSH3 chậm hơn SSHv2 (1,19–1,57×).
- Burst lớn → batch đi nguyên qua netem → 10 datagram dùng chung một delay, giữ
  đúng thứ tự → tín hiệu reordering biến mất (số ACK giảm 55 %) → SSH3 nhanh hơn
  SSHv2 (0,73–0,85× với Reno).
- TCP không đổi ở mọi burst vì skb TSO 64 KiB luôn vượt `max_size`, và vì Linux
  TCP hoàn tác được việc giảm cwnd do phát lại giả bằng DSACK — cơ chế mà
  quic-go v0.40 không có.
- CUBIC thua Reno **trong quic-go** vì hai thuật toán cắt cwnd giống hệt nhau
  (β = 0,7) nhưng CUBIC chỉ tăng ≈ 0,53 MSS/RTT ở thang thời gian dưới 1 giây
  (thành phần cubic đóng góp < 1 MSS, và epoch bị reset liên tục do workload
  application-limited), trong khi Reno tăng 1,0 MSS/RTT.
- Khoảng cách Reno–CUBIC nới rộng khi burst tăng vì burst quyết định tần suất
  sự kiện cắt cwnd, và tần suất đó quyết định mức độ luật tăng có ý nghĩa.

Kết luận về phương pháp: **không được báo cáo "SSH3 chậm hơn/nhanh hơn SSHv2
dưới loss cao" trước khi cố định mức gộp skb ở cả hai giao thức.** Ở cấu hình
hiện tại, `tbf burst` là một biến gây nhiễu (confounding variable) chi phối
chiều của kết luận.
