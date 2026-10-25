# W5 — Điều khiển AI agent từ xa, đo end-to-end trên mạng thật

Client điều khiển một **AI agent** chạy trên server qua SSH, SSH3 và Mosh. W5 đo thời
gian từ lúc client gửi yêu cầu tới lúc kết quả hiển thị trên terminal của client.

**Mạng là mạng thật.** W5 không dùng `tc`/`netem` và không tạo tải nền nhân tạo.
Nhãn mạng (`lan`, `wifi`, `cellular`, `internet`) chỉ mô tả bố trí vật lý của
client. Đây là khác biệt căn bản so với W1–W4, vốn dùng netem để cố định điều
kiện.

## Bốn phiên làm việc

Mỗi vai trò giao cho agent **một loại việc khác nhau**, và mỗi vai trò có thư
mục làm việc riêng đã gieo sẵn đúng thứ nó cần. Nhờ vậy bốn vai trò chạy song
song thật, và cái được đo là transport chứ không phải thứ tự công việc.

| # | Vai trò | Nhiệm vụ | Thư mục được gieo sẵn |
|---|---|---|---|
| 1 | `write` | Xây chương trình báo cáo của chặng, mỗi lượt thêm một tính năng | tệp log của chặng |
| 2 | `data` | Tạo và mở rộng tệp log của chặng | (trống, agent tự tạo) |
| 3 | `review` | Đọc mã, nhận xét, **không sửa tệp** | chương trình có lỗi cài sẵn + log |
| 4 | `check` | Chạy chương trình và đối chiếu kết quả | chương trình có lỗi, log, `expected.txt` |

Mỗi chặng có **tên tệp riêng** (`status_report.py`/`access.log`,
`client_report.py`/`clients.log`, …) nên 50 lượt là 50 việc khác nhau thật.

## Kịch bản và đa stream

Theo đúng quy ước của W1–W3:

| Kịch bản | Stream | Vai trò |
|---|---|---|
| `W5-S1` | 1 | `write` |
| `W5-S2` | 2 | `write`, `data` |
| `W5-S4` | 4 | cả bốn |

Đa stream dùng **đúng cơ chế chung** của repo: một danh sách `StreamSpec` đưa
cho `stream_mux.open_multiplex_connection`, giống hệt W1–W4. W5 không tự mở
connection và **không nơi nào kiểm tên giao thức**. Việc Mosh chỉ chạy được
`W5-S1` do `stream_mux/capability.py` quyết định khi harness sinh ma trận, y như
Mosh chỉ chạy `W1-S1`, `W2-S1`, `W3-I1`.

Mọi vai trò gửi prompt **cùng một lúc** qua một barrier. Đây là điểm mấu chốt:
nếu chúng gửi lệch nhau thì các stream không thật sự cạnh tranh và `S2`/`S4`
không nói lên điều gì về ghép kênh.

## Kịch bản 50 lượt: năm chặng, mỗi chặng mười bước

Một kết nối mang **50 lượt** rồi ngắt và dựng lại, nên cột `turn_index` tách
được chi phí dựng phiên khỏi chi phí từng lượt. Năm mươi lượt chia thành **5
chặng × 10 bước xây tiếp lên nhau**, giống cách một dự án thật tiến lên; hết
chặng mới gieo lại thư mục, nên một lượt hỏng chỉ kéo theo tối đa chín lượt và
ta có năm chuỗi độc lập để làm đơn vị bootstrap.

**Khối lượng output là biến có kiểm soát.** Mỗi bước mang lớp `small`,
`medium` hoặc `large` (25/10/15 trên 50 lượt), ghi ở cột `output_class`. Nhờ
vậy mới kiểm được giả thuyết có cơ chế: SSH và SSH3 là luồng byte nên độ đầy
đủ phải giữ 100 % ở mọi mức, còn Mosh đồng bộ trạng thái màn hình nên được
phép mất mát. Đo thật: `ssh` và `ssh3` **100,00 %**, `mosh` **82,35 %** và bắt
client vẽ gấp **13 lần** số ký tự server in ra.

Prompt đi **thẳng qua đường truyền**, không còn nấp trong `GEMINI.md`. Đề bài
phải nêu **định dạng đầu ra cụ thể**: bản chỉ mô tả bằng lời làm model 3B lạc
đề và hỏng 3 trên 6 lượt.

## Agent nào chạy

Mặc định là **agent local** trong `../Agent/`, gọi model qua Ollama. Không còn
dùng Gemini CLI.

Hai lý do đổi. Thứ nhất, API key free tier chỉ cho **20 request mỗi ngày mỗi
model** (con số 1 000 là của tài khoản OAuth), nên một block W5 đã vượt ngân
sách. Thứ hai và quan trọng hơn: model local đặt `temperature=0` và seed cố
định cho **đầu ra giống hệt nhau từng byte qua mọi trial**, nên `output_bytes`
không còn dao động và chênh lệch `T_overhead` gần như thuần transport. Đó là
biến gây nhiễu lớn nhất của W5 bị xoá đi.

Đổi backend là đổi cấu hình, không phải sửa mã:

```
W5_MODEL_BACKEND=local
W5_AGENT_BIN=python3 ~/SSH-SCRIPT/Agent/agent.py
W5_AGENT_MODEL=qwen2.5:3b
W5_OLLAMA_HOST=http://127.0.0.1:11434
```

Agent local nói cùng hợp đồng cờ, sự kiện `stream-json` và telemetry với Gemini
CLI, nên wrapper, `repo_template/` và evaluator dùng lại nguyên vẹn. Wrapper
khớp tên sự kiện telemetry theo hậu tố nên nhận cả `agent.*` lẫn `gemini_cli.*`;
muốn chạy lại bằng CLI đám mây để đối chiếu thì chỉ cần đặt
`W5_MODEL_BACKEND=cloud` và trỏ `W5_AGENT_BIN` sang CLI đó.

**Cảnh báo kiến trúc.** Suy luận không nên chạy trên CPU của chính server đang
đo. Đã quan sát: bốn tiến trình Node song song trên máy 2 vCPU đẩy `T_turn` từ
2,4 lên 7,8 giây. Bốn phiên suy luận LLM song song còn nặng hơn nhiều. Đặt
`W5_OLLAMA_HOST` trỏ sang máy khác nếu có; nếu buộc phải chạy cùng máy thì
`T_server` sẽ hấp thụ phần nghẽn đó và báo cáo phải nói rõ ở kịch bản S4.

## Ngân sách khi vẫn dùng backend đám mây

Phần dưới đây chỉ áp dụng khi `W5_MODEL_BACKEND=cloud`. Với model local không
có hạn mức theo ngày; các con số vẫn hữu ích để dự đoán thời gian chạy.

### Giá một block theo ma trận

| Ma trận | Request mỗi block | Trả lời được câu hỏi nào |
|---|---:|---|
| `S1` | 9 | chỉ độ trễ cơ bản, **không có dữ liệu ghép kênh** |
| `S1,S2` | 19 | có ghép kênh nhưng chỉ hai điểm 1→2, thấy chênh lệch chứ không thấy xu hướng |
| `S1,S4` | 31 | tương phản mạnh nhất 1 so với 4, **rẻ nhất mà vẫn trả lời được câu hỏi chính** |
| `S1,S2,S4` | 41 | ba điểm 1→2→4, thấy được xu hướng theo số stream |

### Bao nhiêu block thì đủ thống kê

Đơn vị phân tích là **phiên**, và giao thức được so **trong cùng một block**
(`paired_by_block.csv`) nên nhiễu theo thời gian bị triệt tiêu. Mỗi block cho
đúng một quan sát ghép đôi cho mỗi cặp giao thức, mỗi kịch bản.

| Số block | Dùng được cho | Không dùng được cho |
|---:|---|---|
| 5 | pilot: hiệu chỉnh `ROLE_REQUEST_ESTIMATE`, chọn timeout, kiểm cấu trúc | mọi kết luận |
| 10 | median và hướng chênh lệch khi hiệu ứng lớn | P95, hiệu ứng nhỏ |
| 20 | median kèm khoảng tin cậy bootstrap dùng được | P95 vẫn chỉ thăm dò |
| 30 | như trên, khoảng tin cậy hẹp hơn | P95 vẫn thăm dò với 30 mẫu |

**Khuyến nghị: 20 block.** Dưới 10 thì khoảng tin cậy rộng tới mức không kết
luận được; trên 30 thì chi phí tăng tuyến tính mà khoảng tin cậy chỉ hẹp theo
căn bậc hai.

### Ghép hai bảng lại

| Hạn mức mỗi ngày | Ma trận đầy đủ, 20 block | Ma trận `S1,S4`, 20 block |
|---:|---|---|
| 20 (API key free tier) | 41 ngày — **không khả thi** | 31 ngày — không khả thi |
| 100 | 9 ngày | 7 ngày |
| 250 | 4 ngày | 3 ngày |
| 1 000 (OAuth) | **1 ngày** | 1 ngày |

Kết luận thẳng: với API key free tier thì W5 không chạy được ở quy mô nào có
ý nghĩa. Đó chính là lý do mặc định đã chuyển sang model local.

### Cơ chế giữ đúng ngân sách

Ba khoá làm việc cùng nhau:

- `W5_BLOCKS` là kích thước **toàn chiến dịch**, quyết định phép luân phiên và
  giữ nguyên qua mọi ngày.
- `W5_BLOCK_RANGE` chọn lát chạy hôm nay, ví dụ `1-4` hôm nay rồi `5-8` hôm
  sau. Luân phiên không đổi nên các lát ghép lại đúng bằng chiến dịch gốc;
  `tests/test_budget.py` khoá tính chất này.
- `W5_MAX_API_REQUESTS` là trần cứng. Runner đếm số request **thật** từ
  telemetry sau mỗi phiên và dừng sạch ở ranh giới phiên trước khi vượt, rồi
  ghi `run_summary.json` nói đã chạy tới đâu.

Gộp các lát khi phân tích:

```bash
python3 tools/analyze_w5.py artifacts/day1 artifacts/day2 artifacts/day3 --out artifacts/all
```

`ROLE_REQUEST_ESTIMATE` trong `src/constants.py` chỉ dùng để lập kế hoạch.
Sau pilot, thay nó bằng số thật lấy từ cột `api_requests` trong `turns.csv`.
Với model local, cột đó đếm số lượt gọi Ollama.

## Kiến trúc

```text
client                                     server
  run_w5.py
    ├─ 1 connection/phiên ────────────────▶ N × PTY 120×40
    │    ssh | ssh3 | mosh                    └─ w5_wrapper.py (mỗi vai trò một bản)
    │    N StreamSpec, cơ chế chung               ├─ nhận prompt      → s0
    ├─ N × AgentTerminal                          ├─ gọi Agent/agent.py → Ollama
    │                                             │    → s1 khi có
    │    parser VT100 của W3                      │      nội dung AI đầu tiên
    │    đọc mốc từ TRẠNG THÁI MÀN HÌNH           ├─ ghi phản hồi ra tệp
    │      c0 gửi Enter                           └─ ghi trạng thái   → s2
    │      c1 thấy nội dung AI đầu tiên
    │      c2 thấy trạng thái kết thúc
    ├─ barrier: mọi vai trò gửi cùng lúc
    ├─ NetworkProbe (RTT, RSSI/BSSID)
    └─ SystemProbe (CPU, RAM, nhiệt, throttle)

  ngoài kết nối đang đo, qua SSH điều khiển riêng:
    w5_restore.py   gieo <work_root>/<role> trước mỗi phiên
    eval_w5.py      chấm từng vai trò sau khi phiên đóng
```

## Vì sao có wrapper, và vì sao nó tự đặt termios

Đo thẳng TUI nguyên bản của một agent thì mốc đo nằm trong dòng output đang cuộn. Mosh đồng bộ
**trạng thái màn hình** và được phép bỏ qua trạng thái trung gian, nên mốc có
thể biến mất trước khi client kịp thấy. Wrapper giữ bốn dòng đầu **ngoài vùng
cuộn** (DECSTBM), nên mốc còn nguyên tới hết lượt với cả ba giao thức.

Wrapper còn **tự đặt termios** của PTY về một trạng thái xác định. Lý do đã đo
trực tiếp: `ssh -tt` với stdin là pipe làm PTY từ xa ở chế độ raw (không
`icanon`, không `icrnl`, không `echo`), còn SSH3 và Mosh cấp PTY canonical có
echo. Nếu không tự đặt, chương trình chờ `\n` sẽ treo vĩnh viễn dưới SSH, và số
byte trên dây khác nhau giữa các giao thức chỉ vì kernel echo — một biến gây
nhiễu nằm ngay giữa phép so sánh.

Client không bao giờ tìm chuỗi trong raw output. Nó đọc trạng thái màn hình sau
khi terminal emulator đã xử lý output.

## Chỉ số

| Mốc | Máy | Sự kiện |
|---|---|---|
| `c0` | client | runner gửi Enter |
| `s0` | server | wrapper nhận đủ prompt |
| `s1` | server | wrapper chuẩn bị ghi nội dung AI đầu tiên |
| `c1` | client | nội dung AI đầu tiên xuất hiện trong terminal emulator |
| `s2` | server | wrapper chuẩn bị ghi trạng thái kết thúc |
| `c2` | client | trạng thái kết thúc xuất hiện trong terminal emulator |

```text
T_first    = c1 − c0     chờ bao lâu để thấy nội dung AI đầu tiên
T_turn     = c2 − c0     chờ bao lâu để lượt hoàn thành
T_server   = s2 − s0     xử lý agent, gọi model, chạy tool
T_overhead = T_turn − T_server        truyền, buffering, cập nhật terminal
net_ms     = T_turn − api_ms − tool_ms   trừ cả thời gian API và thời gian tool
```

`T_overhead` **không** phải độ trễ mạng thuần tuý. `api_ms` và `tool_ms` lấy từ
telemetry do agent ghi (`agent.api_response` và `agent.tool_call`, mỗi cái kèm
`duration_ms`), nên `net_ms` là đại lượng sạch nhất để so
giao thức.

Mọi chỉ số là hiệu hai mốc **trên cùng một máy**, dùng đồng hồ monotonic. Không
trừ trực tiếp mốc giữa hai máy nên không cần đồng bộ clock; đổi lại phải kiểm
soát độ trôi. `tools/verify_w5.py` cảnh báo khi `T_overhead` âm.

Thời gian kết nối (`connect_ms`, `ready_ms`) đo riêng và **không** cộng vào độ
trễ từng lượt.

## Chấm điểm độc lập

`evaluator/eval_w5.py` nằm ngoài thư mục làm việc, agent không thấy:

| Vai trò | Chấm bằng |
|---|---|
| `write` | chạy mã của agent trên một fixture **ẩn**, so khớp stdout |
| `data` | phân tích tệp agent tạo: đủ dòng, có cả dòng hợp lệ lẫn dòng hỏng |
| `review` | tệp nguồn phải **không đổi**, phản hồi phải nêu được lỗi đã cài |
| `check` | phản hồi phải kết luận `FAIL`, vì mã gieo sẵn có lỗi |

`review` và `check` chấm trên văn bản nên yếu hơn hai vai trò kia; điều đó ghi
rõ trong `note` của từng mục và không được đọc như bằng chứng cùng mức.

## Dữ liệu đầu ra

```text
experiment_order.csv   thứ tự phiên đã lên lịch
turns.csv              một dòng cho mỗi VAI TRÒ: c0…c2, s0…s2, bốn chỉ số, kết quả chấm
sessions.csv           một dòng cho mỗi phiên: audit connection, số stream, tổng hợp chấm
network_probe.csv      RTT, mất gói probe, RSSI/BSSID theo thời gian
system_probe.csv       CPU, RAM, nhiệt độ, throttling của cả hai máy
events/<tag>.jsonl     event log thô của wrapper, gộp mọi vai trò
metadata.json          ma trận, prompt, ngân sách API, provenance transport
```

Sau khi chạy:

```bash
python3 tools/verify_w5.py artifacts/results     # kiểm cấu trúc trước khi tin
python3 tools/analyze_w5.py artifacts/results
python3 tools/plot_w5.py artifacts/results artifacts/figures
```

`analyze_w5.py` báo riêng theo kịch bản và vai trò, so giao thức **trong cùng
block**, và lấy **phiên** làm đơn vị khi tính khoảng tin cậy.

## Ranh giới với phần còn lại của repo

W5 **chỉ** thêm thư mục này. Nó không sửa `harness/`, `stream_mux/`,
`set_network.sh` hay `w1..w4-mux-tt/`; hai package dùng chung chỉ được import:

- `harness.experiment.build_matrix` và `render_matrix`, `harness.settings`,
  `harness.results`, `harness.statistics`, `harness.plotting`,
  `harness.provenance`
- `stream_mux.open_multiplex_connection`, `stream_mux.StreamSpec`,
  `stream_mux.capability`
- `w3-mux-tt/src/terminal_screen.py` — parser VT100, import qua `sys.path`
  đúng như W4 đang làm
- `stream_mux/scripts/preflight.py` — `tools/preflight_w5.py` import các hàm
  của nó thay vì thêm khoá `w5` vào tệp gốc

Xem `run.md` để biết quy trình chạy.
