# Báo cáo kỹ thuật · Fraud Investigation Copilot

**Ngày cập nhật:** 28/11/2026 · **Phiên bản:** Bản nâng cấp P0 · **Mã nguồn:** [github.com/letoan9319/FraudInvestigationCopilot](https://github.com/letoan9319/FraudInvestigationCopilot)

---

## 01 / 03 · Tổng quan hệ thống & Nghiệp vụ điều tra

**Fraud Investigation Copilot** là bàn làm việc hỗ trợ chuyên viên điều tra giao dịch đáng ngờ trong ví điện tử. Hệ thống rút ngắn chu trình rà soát một hồ sơ từ hàng chục bảng truy vấn rời rạc xuống một không gian trực quan duy nhất, nơi mọi nhận định và báo cáo đều gắn trực tiếp với mã bằng chứng gốc.

> **Trạng thái hoàn thiện P0 (28/11/2026):** Hoàn tất toàn bộ luồng nghiệp vụ P0 gồm mở cảnh báo và hồ sơ đối chứng, truy vấn tiếng Việt có kiểm chứng (**Gemini** → **DeepSeek** → **Chế độ mẫu**), đồ thị tương tác tùy chỉnh cửa sổ `1–72 giờ` & `1–3 hop`, mô phỏng cảnh báo trực tiếp cô lập đa phiên, xuất bản nháp **SAR** chuẩn in A4, trên bộ dữ liệu xác định 14 ngày (**3.200 giao dịch**), kèm cấu hình HTTPS sẵn sàng cho **AWS EC2 (Caddy)** và **Render / Railway**.

### Quy trình điều tra 4 bước

1. **Mở cảnh báo / đối chứng:** Chuyên viên vào bản demo qua cookie phiên `HttpOnly` (tự khôi phục khi nhấn `F5`), xem sổ hồ sơ tách rõ tab **Cảnh báo (`A01–A05`)** và tab **Đối chứng (`C01–C05`)** kèm điểm ưu tiên `0–100` và mức độ `Thấp / Trung bình / Cao`.
2. **Đặt câu hỏi hoặc chọn tham số:** Nhập câu hỏi tiếng Việt tự do, chọn nhanh câu gợi ý, hoặc bấm trực tiếp vào nút tài khoản trên đồ thị để đổi **Tài khoản gốc**, tùy chỉnh **Cửa sổ (`1 / 6 / 24 / 72 giờ`)** và **Số hop (`1–3`)**.
3. **Truy vấn graph & kiểm bằng chứng:** Hệ thống dựng đồ thị dòng tiền có hướng kèm liên kết thiết bị/IP, nổi bật cạnh thuộc dấu hiệu phát hiện; bấm cạnh hoặc mã bằng chứng để kiểm tra cặp tài khoản, thời gian GMT+7 và số tiền VND nguyên.
4. **Xuất Markdown & in PDF SAR A4:** Tạo bản nháp SAR tái tính từ dữ liệu gốc theo đúng `snapshot_revision`, xem dưới dạng biểu mẫu A4 có cấu trúc hoặc Markdown gốc, tải file `SAR-{id}.md` UTF-8 và in/lưu PDF nền trắng thuần.

### Minh họa nghiệp vụ: Hồ sơ A01 & Mô phỏng trực tiếp

- **Hồ sơ A01 (*Giả danh công an*, gốc `V001`):** Chuyên viên hỏi *"Truy vết tiền từ V001 trong 24 giờ qua và xem bên nhận có chung thiết bị không"*. Bộ thực thi đồ thị lần ra chuỗi chuyển tiền tăng nghiêm ngặt theo thời gian `V001 → M101 (T101: 18.000.000 VND) → M102 (T102: 14.500.000 VND) → M103 (T103: 9.600.000 VND)` và tự động loại `T104` (`-40 phút`, xảy ra trước `T101`). Đồng thời phát hiện `M102` và `M103` cùng dùng thiết bị `D007` (`E101`, `E102`, `+25 điểm` · mức **Trung bình**).
- **Mô phỏng trực tiếp (`LIVE_POLICE`):** Khi bấm **Chạy mô phỏng**, ba lô sự kiện lần lượt cập nhật theo đồng hồ máy chủ tại `0 giây` (`T1: 15M`, `0 điểm`), `1 giây` (`T2, T3` + `E1, E2 → D1`, `25 điểm` **Trung bình**) và `2,5 giây` (`T4, T5`, bổ sung `fan_out +20` → **`45/100` mức Cao**), tự động thêm hồ sơ thứ 6 gắn nhãn `LIVE` vào đầu inbox. Mọi thực thể mang tiền tố `L{run_id}-`, bảo đảm hai phiên trình duyệt độc lập không bao giờ chồng lấn dữ liệu và giữ nguyên trạng thái khi `F5`.

---

## 02 / 03 · Kiến trúc Guardrailed Text-to-Graph & Thuật toán

### Luồng xử lý Guardrailed Text-to-Graph

```
UI (React 19 + Cytoscape.js)
   │  POST /api/v1/investigations | quick_plan
   ▼
FastAPI + Cookie Phiên (HttpOnly) + Proxy-Safe Origin (TRUST_PROXY_HEADERS)
   ├──► Thao tác nhanh / Câu mẫu ──────────────────────────┐
   └──► Ngân sách AI (5 RPM/phiên · 150/ngày GMT+7)        │
           │                                               │
           ▼                                               ▼
        Điều phối Planner (tổng 9s):                  Kiểm phạm vi & Schema
        Gemini (4s) → DeepSeek (3s) → Mẫu tiếng Việt ─► (Allowlist + Pydantic)
                                                           │
SQLite 14 ngày (mode=ro, 3.200 tx) ──► Case Index (bisect) ┤
Simulator (0 / 1 / 2,5s) ────────────► + LRU Summary Cache ▼
                                             Indexed MultiDiGraph Executor
                                                           │
                                                           ▼
                                       CaseView (≤60 node, ≤120 cạnh) & SAR A4
```

### Thuật toán phân tích, chấm điểm & kiểm soát báo động giả

| Phép phân tích | Thuật toán & giới hạn | Kiểm soát báo động giả & bảo toàn bằng chứng |
|---|---|---|
| **Truy vết (`trace_flow`)** | Temporal DFS trên cạnh `COMPLETED`, timestamp tăng nghiêm ngặt (`ts > prev`), `1–3 hop`, ngân sách `200` ứng viên / `12` đường; bảo toàn tiền tố khi chạm giới hạn (`0 điểm`). | Loại bỏ cạnh ngược hoặc cùng thời điểm (`T104` ở `A01`, chuỗi `TC501–TC503` ở `C05`). |
| **Vòng chuyển tiền (`cycle`)** | Tìm chu trình `3–4` cạnh trên **toàn tiểu đồ thị các tài khoản trong scope**, neo `case_root` chống vòng đảo chiều giả, khử trùng theo tập ID cạnh (`+20 điểm`). | Loại bỏ kênh `REFUND` (`C03 = 0đ`) và giao dịch `FAILED`. |
| **Thiết bị chung (`shared_device`)** | Cửa sổ trượt `24 giờ` (áp dụng nhất quán cả khi truy vấn `72 giờ`), yêu cầu `≥ 2` tài khoản khác nhau (`+25 điểm`). | Miễn trừ cặp `(merchant, settlement)` dùng chung máy POS (`C01 = 0đ`). |
| **Fan-in / Fan-out & Thiết bị mới** | Multi-match `fan_in` (`≥ 4` nguồn / 30p, `+20`), `fan_out` (`≥ 3` đích / 15p, `+20` hoặc `+5` → trần nhóm `25`); `new_device` cần lịch sử thiết bị cũ + gom đủ giao dịch đi trong 30p (`+15`). | Miễn `fan_in` cho `merchant` trừ khi đồng thời `fan_out`; loại kênh `PAYROLL`, tài khoản `payroll` (`C02 = 0đ`) và `SETTLEMENT`; IP công cộng `0 điểm` (`C04 = 0đ`). |
| **Cắt tải đồ thị (`60 / 120`)** | Trần `60 node / 120 cạnh`; nạp ưu tiên toàn bộ sự kiện thuộc `findings` trước sự kiện nền. | Xóa nút gốc cô lập, loại finding thiếu ID, bật cờ `truncated=true` để giữ bất biến 100% ID đối chiếu được. |

### Công nghệ theo tầng & Vai trò của AI Planner

- **Frontend:** React 19, TypeScript, Vite 7, Cytoscape.js 3.30, Fontsource (Playfair Display + Source Sans 3), kiểu sinh tự động từ OpenAPI (`openapi-typescript`).
- **Backend & Đồ thị:** Python 3.12, FastAPI, Pydantic v2 (`strict=True`, `extra="forbid"`), NetworkX `MultiDiGraph`, SQLite chỉ đọc (`mode=ro`), `httpx`, `itsdangerous`.
- **Vai trò giới hạn của AI Planner:** `Gemini 2.5 Flash-Lite` (`responseSchema` JSON với enum động tối đa 15 tài khoản trong scope, timeout `4s`) làm nguồn chính; tự động dự phòng sang `DeepSeek` (`deepseek-chat`, JSON mode, `3s`) rồi bộ khớp tiếng Việt cục bộ trong tổng thời hạn `9s`. LLM **không bao giờ** tính điểm hay sinh dữ liệu bằng chứng. Ngân sách `5 lượt/phút/phiên` & `150 lượt/ngày` (GMT+7) bảo vệ chi phí; nhật ký vận hành JSON chỉ ghi `request_id`, `path`, `status`, `latency_ms`, `plan_source`, tuyệt đối không ghi prompt, cookie hay API key.

---

## 03 / 03 · Dữ liệu đối chứng, Thực nghiệm & Sẵn sàng triển khai

### Bộ dữ liệu 14 ngày & Ma trận đối chứng chống báo động giả

Generator `scripts/seed_demo.py --seed 20261127` tạo bộ dữ liệu xác định gồm **3.200 giao dịch**, **320 tài khoản**, **180 thiết bị**, **80 IP**, **45 merchant**, **909 sự kiện thiết bị**, **605 sự kiện IP**, **10 hồ sơ** (`A01–A05` + `C01–C05`), khóa toàn vẹn bằng `PRAGMA foreign_key_check` và mã băm SHA-256 `68b6616ebf8ff74f4ff1af7c04981a09cde82bbc7f639a86326637d4085dc54e`.

| Mã | Kịch bản đối chứng nghiệp vụ hợp lệ | Cơ chế xử lý trong bộ phát hiện | Kết quả |
|---|---|---|---|
| **C01** | Cửa hàng tạp hóa `MC01` nhận 5 giao dịch POS, dùng chung `DPOS01` với `SC01` và quyết toán `SETTLEMENT`. | Miễn `fan_in` cho merchant hợp lệ, miễn `shared_device` cho cặp `(merchant, settlement)`. | `0/100 LOW` |
| **C02** | Tài khoản `PC02` (`payroll`) chi hộ lương cho 4 nhân viên trong 10 phút qua kênh `PAYROLL`. | Bỏ qua tài khoản `payroll` và kênh `PAYROLL` trong `fan_out`. | `0/100 LOW` |
| **C03** | Hoàn tiền đơn hàng `UC03 → MC03 → XC03 → UC03` với nhánh về kênh `REFUND`. | Loại bỏ cạnh `REFUND` khi tìm chu trình 3–4 cạnh. | `0/100 LOW` |
| **C04** | Ba tài khoản dùng chung Wi-Fi quán cà phê `IP-CAFE-01` trên 3 thiết bị riêng biệt. | Sự kiện IP chỉ giữ vai trò ngữ cảnh mạng, không cộng điểm rủi ro. | `0/100 LOW` |
| **C05** | Chuỗi giao dịch `UC05 → MC05 → XC05 → YC05` có timestamp lệch ngược (`-8p`, `-35p`, `-50p`). | DFS đòi hỏi timestamp tăng nghiêm ngặt nên không tạo chuỗi rủi ro giả. | `0/100 LOW` |

### Kết quả kiểm thử, đánh giá & đo hiệu năng thực tế

| Hạng mục đo kiểm | Phạm vi / Công cụ | Kết quả đo thực tế (28/11/2026) | Mục tiêu P0 |
|---|---|---|---|
| **Kiểm thử Backend & Hợp đồng** | `pytest` (38 test: `test_core` 13, `test_graph_controls` 15, `test_ai_planner` 10), `ruff`, `export_contracts` | **38/38 đạt**, `ruff` sạch, `0` lệch contract (`OpenAPI`/`TS`), toàn bộ golden `A01–A05` & đối chứng `C01–C05` (`15/15`) đạt | Đạt 100% |
| **Kiểm thử E2E trình duyệt thật** | Playwright Chromium (`apps/web/tests/workspace.spec.ts`) | **2/2 đạt**: luồng `A01 → 72h → T102 → SAR/Print nền trắng`; cô lập đa phiên, giữ phiên `F5`, mobile `390px`/`320px` (`33/33` nút `≥ 44px`) | Đạt 100% |
| **Đánh giá 20 câu tiếng Việt** | `scripts/eval_planner.py` (`data/eval_prompts_vi.json`, chế độ mẫu) | **20/20 (100,0%)** trên cả 6 trường (gồm 3 ca từ chối `clarify`); `p50 = 0,086 ms`, `p95 = 1,130 ms` | `≥ 18/20` |
| **Benchmark phát hành 3.200 tx** | `scripts/benchmark_release.py` (30 req graph warm + 5 phiên song song) | Seed build `859,62 ms`; khởi động `207,82 ms`; `OS RSS = 67,60 MB` (đỉnh `76,14 MB`, tracemalloc `7,70 MB`); graph `p50 = 7,08 ms` / `p95 = 8,66 ms` / `max = 8,78 ms`; `5/5` phiên cô lập trong `150,0 ms` | `p95 < 800 ms`, `RSS < 350 MB` |
| **Độ tin cậy CI & Proxy HTTPS** | `.github/workflows/ci.yml`, `Dockerfile` | Khắc phục gốc lỗi `curl (56)` do `docker-proxy` mở cổng trước khi `uvicorn` sẵn sàng bằng `--retry 15 --retry-all-errors --retry-delay 1`, `HEALTHCHECK` và smoke test `X-Forwarded-Proto: https` + `Origin: https://...` | Smoke xanh 100% |

### Kiến trúc triển khai HTTPS & Bước cuối trước khi nộp (R1)

- **AWS EC2 (`compose.ec2.yaml` + `deploy/Caddyfile`):** Container `copilot` chạy người dùng non-root `copilot` sau Caddy 2 tự động cấp TLS Let's Encrypt, gắn `HSTS` / `X-Frame-Options: DENY` và chuyển tiếp `X-Forwarded-Proto`.
- **Render / Railway (`render.yaml`):** Blueprint Docker một chạm, tự sinh `SESSION_SECRET`, bật sẵn `COOKIE_SECURE=true`, `TRUST_PROXY_HEADERS=true` và đọc động biến `PORT` kèm `--proxy-headers`.
- **Công việc còn lại (Gói R1):** Gắn `GEMINI_API_KEY` / `DEEPSEEK_API_KEY` thật lên staging HTTPS công khai để chạy `eval_planner --mode live`, kiểm chứng độ trễ mạng từ Việt Nam và cold-start sau 30 phút nhàn rỗi, sau đó quay video demo ≤ 3 phút và đóng gói bộ hồ sơ nộp cùng một commit SHA.
