# Kế hoạch triển khai Fraud Investigation Copilot

**Cập nhật tiến độ ngày 28/11/2026.** Toàn bộ các gói công việc kỹ thuật **P0** thuộc ba track (**D1–D2, G1–G3, S1, B1–B6, U1–U3, O1–O2**) đã hoàn tất, tích hợp trên cùng hợp đồng OpenAPI/TypeScript không lệch chuẩn và kiểm chứng bằng bộ test tự động, bộ đánh giá 20 câu hỏi tiếng Việt cùng benchmark hiệu năng 3.200 giao dịch. Phần việc còn lại trước khi nộp bài thuộc gói **R1** (kiểm thử khói API key thật trên staging công khai, quay video demo ≤ 3 phút và đóng gói bộ hồ sơ nộp).

## Tổng quan trạng thái P0 (28/11/2026)

| Hạng mục | Trước nâng cấp (27/11) | Trạng thái P0 đã kiểm chứng (28/11) |
|---|---|---|
| **Bộ dữ liệu** | 5 hồ sơ, 20 tài khoản, 17 giao dịch | **Hoàn tất:** 14 ngày (`--seed 20261127`, `sha256: 68b6616ebf8f...`), `3.200` giao dịch, `320` tài khoản, `180` thiết bị, `80` IP, `45` merchant, `5` cảnh báo (`A01–A05`) + `5` ca đối chứng (`C01–C05`). |
| **Đồ thị & đối chứng** | Quét tuyến tính, vòng chỉ qua root, chưa có miễn trừ POS/lương | **Hoàn tất:** Chỉ mục thời gian nhị phân + LRU summary cache, vòng trên toàn tiểu đồ thị, cửa sổ trượt 24h, miễn trừ merchant/payroll/refund/public IP (`C01–C05` đạt `0/100`), cắt `60/120` ưu tiên bằng chứng. |
| **AI Planner & API** | 4 câu mẫu cứng, chưa có adapter LLM, chưa có quota | **Hoàn tất:** Chuỗi `Gemini 2.5 Flash-Lite (4s) → DeepSeek (3s) → Mẫu tiếng Việt` (tổng `9s`), ngân sách `5 RPM/phiên` & `150/ngày` GMT+7, log JSON ẩn danh, `20/20` (`100%`) trên `eval_prompts_vi.json`. |
| **Giao diện & SAR** | Cố định 24h/3 hop, SAR dạng text thô, mất phiên khi F5 | **Hoàn tất:** Tab `Cảnh báo`/`Đối chứng`, chọn gốc ngay trên đồ thị, bộ lọc `1/6/24/72h` & `1–3 hop`, giữ phiên khi `F5`, chip gợi ý `422`/`429`, biểu mẫu SAR chuẩn in A4 nền trắng, tương thích mobile `390px`/`320px`. |
| **Hạ tầng & hiệu năng** | CI bị lỗi `curl (56)` khi khởi động container, chưa có cấu hình HTTPS | **Hoàn tất:** Khắc phục CI readiness (`--retry-all-errors`) + kiểm `X-Forwarded-Proto: https`, image non-root `--proxy-headers`, sẵn `compose.ec2.yaml` + `deploy/Caddyfile` và `render.yaml`. Benchmark: load `207,82 ms`, RSS `67,60 MB`, graph `p95 = 8,66 ms`, 5 phiên đồng thời cô lập `100%`. |

## Track 1 · Dữ liệu, đồ thị và mô phỏng

| Gói việc | Trạng thái | Đầu ra đã kiểm chứng |
|---|---|---|
| **D1. Mở rộng ontology** | **Hoàn tất** | `data/schema.sql` bổ sung `accounts.account_kind` (`personal`/`merchant`/`settlement`/`payroll`), bảng `merchants` nối `settlement_account_id`, `alerts.kind` (`alert`/`control`), bảng `alert_accounts`, kiểm `PRAGMA foreign_key_check`. |
| **D2. Generator 14 ngày** | **Hoàn tất** | `scripts/seed_demo.py --seed 20261127` dùng PRNG cục bộ theo phân bố giờ GMT+7; sinh đúng `3.200` tx, `320` account, `180` device, `80` IP, `45` merchant, `909` device events, `605` IP events; tái tạo hai lần cho cùng SHA-256 `68b6616ebf8f...`. |
| **G1. Scope và index** | **Hoàn tất** | `apps/api/app/graph/store.py` nạp `mode=ro`, lập chỉ mục thời gian qua `_indexed_events` + `bisect_left`/`bisect_right`; `analysis.py` thêm `_summary_metrics` LRU cache tự vô hiệu khi `replace()`. |
| **G2. Truy vết và cycle** | **Hoàn tất** | `walk()` bảo toàn tiền tố khi chạm ngân sách `200/12`; `find_cycles()` tìm vòng `3–4` cạnh trên toàn bộ tài khoản trong scope, neo `case_root`, bỏ `REFUND`, giữ đủ cạnh song song và bảo toàn bằng chứng khi cắt `60/120`. |
| **G3. Detector và đối chứng** | **Hoàn tất** | Cửa sổ trượt `24h` cho `shared_devices` (miễn trừ cặp POS merchant–settlement), multi-match cho `fan_in`/`fan_out` (miễn trừ merchant hợp lệ, `PAYROLL`, `SETTLEMENT`), multi-transfer `new_device`. Toàn bộ `C01–C05` đạt `0/100 LOW` trong `test_graph_controls.py` (`15/15` bài kiểm thử). |
| **S1. Snapshot live** | **Hoàn tất** | `apps/api/app/demo/state.py` tạo `run_id` theo `sha256(sid-epoch)[:12]`, tiền tố `L{run_id}-`, 3 lô `0 / 1 / 2,5s` cho điểm `0 → 25 → 45` (`HIGH`), cô lập `5/5` phiên song song, reset không ghi SQLite. |

## Track 2 · API, Text-to-Graph và SAR

| Gói việc | Trạng thái | Đầu ra đã kiểm chứng |
|---|---|---|
| **B1. Chốt contract** | **Hoàn tất** | `apps/api/app/contracts.py` khóa `AlertSummary.origin` (`seed`/`simulator`/`control`), `Workspace.controls` & `ai_mode`, `CaseView.scope_accounts`, `Error.suggestions`, mã lỗi `429`; `packages/contracts/*` và `apps/web/src/api/schema.ts` đồng bộ `0` diff. |
| **B2. Adapter Gemini** | **Hoàn tất** | `apps/api/app/ai/providers/gemini.py` tích hợp `gemini-2.5-flash-lite` qua `httpx`, `responseSchema` với enum động tối đa 15 tài khoản trong scope, `temperature=0`, kiểm chứng qua `MockTransport`. |
| **B3. DeepSeek và điều phối** | **Hoàn tất** | `apps/api/app/ai/providers/deepseek.py` (`deepseek-chat`, JSON mode) và `planner.py` dùng một đồng hồ đơn điệu (`Gemini 4s → DeepSeek 3s → Mẫu tiếng Việt`, tổng `9s`), chặn tài khoản ngoài scope dù LLM trả JSON hợp lệ. |
| **B4. Ngân sách và quan sát** | **Hoàn tất** | `apps/api/app/ai/budget.py` khóa `5 RPM/phiên` và `150 lượt/ngày` (GMT+7); `quick_action` và câu mẫu vẫn chạy khi hết quota. Log JSON `fraud_copilot.api` không lưu prompt, cookie hay key. |
| **B5. Phiên, Proxy và SAR** | **Hoàn tất** | `_expected_origin()` hỗ trợ `TRUST_PROXY_HEADERS` sau TLS proxy; `apps/api/app/reports/markdown.py` bổ sung tổng hợp số liệu và bảng trình tự sự kiện GMT+7; SAR trả `409` khi lệch revision. |
| **B6. Đánh giá planner** | **Hoàn tất** | `data/eval_prompts_vi.json` (`20` câu tiếng Việt, gồm `3` câu mơ hồ/ngoài phạm vi/hành động cấm) và `scripts/eval_planner.py` đạt `20/20` (`100,0%`), `p50 = 0,086 ms`, `p95 = 1,130 ms` ở chế độ mẫu; hỗ trợ `--mode live` khi cấp key thật. |

## Track 3 · Giao diện, triển khai và bàn giao

| Gói việc | Trạng thái | Đầu ra đã kiểm chứng |
|---|---|---|
| **U1. Workspace và graph** | **Hoàn tất** | `FlowGraph.tsx` và `App.tsx` hỗ trợ tab `Cảnh báo`/`Đối chứng`, chọn gốc trực tiếp trên đồ thị, bộ lọc `1/6/24/72h` & `1–3 hop`, tự co kích thước nhãn node (kể cả `IP-PUBLIC`), giữ bố cục khi cập nhật. |
| **U2. Trạng thái phiên** | **Hoàn tất** | Tự khôi phục phiên khi `F5`, hiển thị chính xác `ai_mode` & `plan_source`, chip gợi ý bấm được cho `422`/`429`, nút cảm ứng `≥ 44px` và không tràn ngang ở `390px`/`320px`. |
| **U3. In và xuất SAR** | **Hoàn tất** | `Draft.tsx` hiển thị biểu mẫu SAR A4 cấu trúc, chuyển đổi xem Markdown gốc, tải `SAR-{id}.md` UTF-8 và kiểm chứng `@media print` nền trắng thuần bằng Playwright. |
| **O1. Container và hạ tầng HTTPS** | **Hoàn tất** | `Dockerfile` chạy non-root `copilot`, có `HEALTHCHECK` và `--proxy-headers`; thêm `compose.ec2.yaml`, `deploy/Caddyfile` (auto-TLS) và `render.yaml`; sửa lỗi CI `curl (56)` bằng `--retry-all-errors` và thêm smoke test `X-Forwarded-Proto: https`. |
| **O2. Đo bản release** | **Hoàn tất** | `scripts/benchmark_release.py` xác nhận trên 3.200 tx: startup `207,82 ms`, `OS RSS = 67,60 MB` (đỉnh `76,14 MB`), 30 truy vấn graph `p50 = 7,08 ms` / `p95 = 8,66 ms`, 5 phiên đồng thời cô lập `5/5` trong `150,0 ms`. |
| **R1. Staging thật & hồ sơ nộp** | **Còn lại (trước hạn nộp)** | Thực hiện sau khi cấp môi trường hosting công khai và API key thật (chi tiết mục dưới). |

## Hạng mục còn lại cho gói R1 (Staging & Nộp bài)

1. **Triển khai staging công khai (HTTPS):** Đẩy nhánh phát hành lên AWS EC2 (`compose.ec2.yaml` + tên miền + Caddy) hoặc Render (`render.yaml`), xác nhận `/healthz` trả `200`, `COOKIE_SECURE=true`, `SESSION_SECRET` ổn định qua restart và POST cùng origin qua HTTPS không gặp `403`.
2. **Kiểm thử khói API key thật (Gemini & DeepSeek):** Gắn `GEMINI_API_KEY` và `DEEPSEEK_API_KEY` trên staging, chạy `python -m scripts.eval_planner --mode live` ghi lại độ chính xác, `p50`/`p95` độ trễ mạng từ Việt Nam và kiểm tra một ca ép fallback khi tắt provider chính.
3. **Đo lại sau 30 phút nhàn rỗi & nghiệm thu chéo:** Kiểm tra cold-start trên gói hosting thật và xác nhận hai cửa sổ ẩn danh hoàn tất kịch bản 3 phút độc lập.
4. **Đóng gói 4 hạng mục nộp bài cùng một commit:**
   - PDF hướng dẫn A4 một trang chứa URL staging công khai.
   - Bản báo cáo kỹ thuật 3 trang (`docs/technical-report.pdf`) và slide trình bày tối đa 10 trang dùng chung số liệu từ commit release.
   - Video demo MP4 dài dưới 3 phút (chỉ quay sau khi khóa URL staging).
   - File ZIP mã nguồn kèm `README.md`, lockfile, generator, kê khai giấy phép/tài sản và bảng mã băm SHA-256 trước mốc khóa nội bộ.
