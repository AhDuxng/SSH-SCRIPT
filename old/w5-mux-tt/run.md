# Quy trình chạy W5

Mọi lệnh ghi rõ chạy ở máy nào. `[dev]` là máy viết mã, `[Pi1]` là client,
`[Pi2]` là server.

## 1. Chuẩn bị server, làm một lần

W5 chạy **agent local** trong `Agent/`, gọi model qua Ollama. Không cần Node,
không cần Gemini CLI, không cần khoá API.

```bash
# [server] Ollama
curl -fsSL https://ollama.com/install.sh | sh
ollama pull qwen2.5:3b

# [server] kiểm agent thấy Ollama và model
python3 ~/SSH-SCRIPT/Agent/agent.py --check --model qwen2.5:3b
```

Nếu model chạy trên **máy khác** với máy đo, đặt `W5_OLLAMA_HOST` trỏ sang đó.
Nên làm vậy: suy luận chạy cùng CPU với server đang đo sẽ làm kịch bản S2 và S4
biến thành phép đo tranh chấp CPU.

## 2. Đẩy mã

```bash
# [dev] không --delete; không đẩy stream_mux/bin và stream_mux/.build.
# Hai --include PHẢI đứng trước --exclude '*.log': fixture của workload
# (repo_template/write/sample.log và repo_template/check/sample.log) trùng luật
# loại trừ chung của repo, thiếu chúng thì mọi phiên hỏng ngay từ lượt đầu và
# preflight báo TEMPLATESUM bad.
rsync -az --include 'sample.log' --include 'sample_access.log' \
  --exclude '.git' --exclude '__pycache__' --exclude '*.pyc' \
  --exclude 'artifacts/' --exclude 'pi_runs*/' --exclude 'runs_*/' --exclude '*.log' \
  --exclude 'config.env' --exclude 'experiment_envs/' --exclude '.venv/' \
  --exclude 'stream_mux/bin/' --exclude 'stream_mux/.build/' --exclude 'Pi/' \
  -e "ssh -o StrictHostKeyChecking=accept-new" ./ <user>@<client>:SSH-SCRIPT/

# đẩy tiếp sang server bằng cùng bộ loại trừ
```

`w5-mux-tt/` phải có mặt trên **cả hai** Pi: Pi 1 chạy runner, Pi 2 chạy wrapper,
bản gốc repository và bộ test đánh giá.

```bash
# [Pi1]
cd ~/SSH-SCRIPT/w5-mux-tt
cp config.example.env config.env      # rồi sửa SERVER_HOST, SERVER_USER, W5_NETWORK
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## 3. Preflight

```bash
# [Pi1]
cd ~/SSH-SCRIPT
python3 w5-mux-tt/tools/preflight_w5.py w5-mux-tt/config.env
```

Phải thấy "Mọi mục đã đạt". Preflight kiểm công cụ hai đầu, `Agent/agent.py`
và Ollama trên server (bằng chính `agent.py --check`), bản gốc repository khớp
checksum, và thuật toán chống tắc nghẽn thật trong binary SSH3 của cả hai đầu.

## 4. Thử tay một lần trước khi chạy pilot

```bash
# [client]
ssh <user>@<server>
# [server] gieo thư mục của cả bốn vai trò
# --chapter chọn bộ mẫu của chặng; mỗi chặng một bộ tên tệp riêng.
python3 <REPO>/w5-mux-tt/server/w5_restore.py \
  --template <REPO>/w5-mux-tt/repo_template \
  --work-root /tmp/w5_work --roles write,data,review,check --chapter status

# [server] chạy thử một lượt đúng như wrapper sẽ chạy. Prompt lấy từ kịch bản
# chứ không còn là một câu cố định: 50 lượt là 50 việc khác nhau.
cd /tmp/w5_work/write
P=$(python3 -c "import sys; sys.path.insert(0,'<REPO>/w5-mux-tt/src');
from prompts import task_for; print(task_for('write', 1).text)")
python3 <REPO>/Agent/agent.py -p "$P" \
  --model qwen2.5:3b --output-format stream-json
```

Năm điều cần biết, và mọi ngưỡng trong cấu hình phụ thuộc chúng:

1. Agent có thật sự tạo tệp, đọc tệp và chạy lệnh không. Model 3B gọi tool kém
   tin cậy hơn model đám mây; đây là rủi ro lớn nhất của phương án local.
2. **Nguội so với nóng**: bấm giờ một lượt lúc nguội rồi lặp lại đúng lượt đó
   lúc nóng. Hai lần gần bằng nhau nghĩa là cache tiền tố của Ollama không ăn,
   mỗi lượt sẽ cố định mất hàng phút, và kế hoạch phải tính lại.
3. Một vai trò tốn bao nhiêu lượt gọi model thật. Đếm bằng
   `grep -c api_response` trong telemetry outfile, rồi cập nhật
   `ROLE_REQUEST_ESTIMATE` trong `src/constants.py`.
4. Một vai trò mất bao lâu, để chọn `W5_TURN_TIMEOUT_SECONDS`.
5. Độ đầy đủ của output: cột `delivery_pct` phải là **100 %** với SSH và SSH3
   (chúng là luồng byte). Nếu không thì có lỗi đo, không phải lỗi mạng. Với
   Mosh thì dưới 100 % là bình thường — đo được 82 %.

```bash
# [server] chấm thử từng vai trò
for r in write data review check; do
  python3 <REPO>/w5-mux-tt/evaluator/eval_w5.py \
    --work-root /tmp/w5_work --role $r \
    --template <REPO>/w5-mux-tt/repo_template
done
```

## 5. Pilot

```bash
# [client]
cd ~/SSH-SCRIPT/w5-mux-tt
W5_BLOCKS=3 RESULT_DIR=artifacts/pilot bash run_w5.sh config.env
python3 tools/verify_w5.py artifacts/pilot
python3 tools/analyze_w5.py artifacts/pilot
```

Runner in ngân sách API ước lượng trước khi chạy. Đối chiếu nó với số thật sau
pilot:

```bash
grep -c api_response /tmp/w5_*_otel.log   # trên server
```

Pilot dùng để kiểm tài nguyên Pi có đủ không, đo thời gian mỗi phiên và lượng
request API, xem agent có hoàn thành workload ổn định không, chọn timeout, và
kiểm độ chính xác của mốc hiển thị.

**Nếu pilot khiến bạn sửa runner hoặc workload thì không gộp mẫu cũ vào kết quả
chính.** Đổi `RESULT_DIR` cho lần chạy mới.

## 6. Chạy chính

**Dùng `tools/run_campaign.sh`, không gọi thẳng `run_w5.sh`.** Một lần chạy
bảy giờ mà đứt giữa chừng thì mất tất, và điều đó đã xảy ra hai lần: một lần
client reboot ở phút 280, một lần tiến trình bị giết ở phút 100 trong khi máy
vẫn sống. Kịch bản chiến dịch chạy **từng phiên một** vào thư mục riêng nên
đứt chỗ nào chỉ mất phiên đó, và chạy lại là nó tự bỏ qua phiên đã xong.

```bash
# [Pi1] setsid nohup để sống qua việc đóng tmux và mất SSH
cd ~/SSH-SCRIPT/w5-mux-tt
setsid nohup bash tools/run_campaign.sh config.env artifacts/lan \
    > /var/tmp/w5_campaign.log 2>&1 &

# theo dõi
tail -f /var/tmp/w5_campaign.log

# đứt thì chạy LẠI ĐÚNG LỆNH TRÊN, nó bỏ qua phiên đã đủ dòng
```

Kịch bản còn làm hai việc bắt buộc mà `run_w5.sh` không làm:

- **Khởi động lại Ollama trước mỗi phiên.** Đã đo `llama-server` rò rỉ đều đặn
  ~41 MB mỗi phút: RAM trống của server tụt 6,21 GB → 0,34 GB trong 143 phút
  rồi kẹt ở đó suốt hai giờ còn lại, và các phiên cuối hỏng vì cạn RAM. Khởi
  động lại thu hồi trọn 10 GB, tốn ~8 giây nạp lại model.
- **Dọn tiến trình mồ côi** trên server. Khi client chết giữa chừng, wrapper
  phía server từng sống tiếp **20 giờ 35 phút**, giữ PTY và slot của model.
  (Nay wrapper cũng tự thoát nhờ `W5_IDLE_TIMEOUT_SECONDS`.)

Mỗi loại mạng là một lần chạy riêng: đổi bố trí vật lý của Pi 1, đổi
`W5_NETWORK` trong `config.env`, và đổi thư mục kết quả
(`artifacts/lan`, `artifacts/wifi`, `artifacts/cellular`).

Mặc định **1 block × 50 lượt**, tức 7 phiên và 50 mẫu cho mỗi ô
(giao thức × kịch bản × vai trò). Đo thật: **khoảng 7 giờ**. Với model local
không có hạn mức theo ngày, chạy trọn một lần được; giới hạn thật là thời gian.

**`config.env` KHÔNG được rsync cập nhật** (nó nằm trong danh sách loại trừ để
không đè cấu hình riêng của từng máy). Mỗi lần đổi tham số trong repo phải chép
tay `experiment_envs/<cặp máy>/w5-mux-tt.env` sang `config.env` trên máy đo,
nếu không sẽ chạy bằng cấu hình cũ mà không hay biết.

Nếu vẫn muốn chia nhỏ theo ngày, hoặc đang dùng backend đám mây:

```bash
# ngày 1
W5_BLOCK_RANGE=1-5  W5_MAX_API_REQUESTS=900 RESULT_DIR=artifacts/day1 bash run_w5.sh config.env
# ngày 2
W5_BLOCK_RANGE=6-10 W5_MAX_API_REQUESTS=900 RESULT_DIR=artifacts/day2 bash run_w5.sh config.env
# gộp khi phân tích
python3 tools/analyze_w5.py artifacts/day1 artifacts/day2 --out artifacts/all
```

`W5_BLOCKS` giữ nguyên qua mọi ngày vì nó quyết định phép luân phiên. Runner
đếm request thật và dừng sạch ở ranh giới phiên trước khi chạm trần, rồi ghi
`run_summary.json` nói đã chạy tới block nào.

Phân bố qua nhiều khung giờ; không chạy hết một giao thức rồi mới chuyển sang
giao thức khác — lịch luân phiên đã lo việc này trong từng block.

Nếu nguồn lực hạn chế, bắt đầu với LAN và một mạng Internet.

Chỉ một phiên thí nghiệm hoạt động tại một thời điểm. Không chạy speed test
trong lúc đo.

## 7. Phân tích

```bash
# [dev] sau khi kéo artifacts về
for net in lan wifi cellular; do
  python3 w5-mux-tt/tools/verify_w5.py  "artifacts/$net"
  python3 w5-mux-tt/tools/analyze_w5.py "artifacts/$net"
  python3 w5-mux-tt/tools/plot_w5.py    "artifacts/$net" "figures/$net" --network "$net"
done
```

Đọc kết quả theo bốn nguyên tắc:

- Báo riêng cho từng mạng, từng kịch bản và từng vai trò.
- Mỗi bảng độ trễ đi kèm tỷ lệ hoàn thành và tỷ lệ test đạt.
- So sánh giao thức **trong cùng block** (`paired_by_block.csv`) để nhiễu theo
  thời gian bị triệt tiêu.
- P95 chỉ mang tính thăm dò khi mỗi cấu hình mới có 20 phiên.
- Kịch bản S2 và S4 trả lời câu hỏi ghép kênh; S1 là mốc so sánh cho chúng.

Nếu độ trễ giữa các giao thức gần nhau trong phạm vi sai số thì báo cáo đúng
như vậy, thay vì buộc phải chọn một giao thức thắng.

## 8. Khi kết nối hỏng giữa chừng

Bộ đo cơ bản **không tự reconnect**. Phiên được ghi nhận lỗi và kết thúc theo
timeout; `sessions.csv` ghi `disconnected=1`. Đánh giá khả năng phục hồi kết nối
là một bộ đo riêng với chính sách riêng, không trộn vào đây.
