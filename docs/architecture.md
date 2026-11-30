# Kiến trúc kỹ thuật

**Phạm vi cập nhật ngày 28/11/2026 (bản nâng cấp P0).** Hệ thống triển khai trọn vẹn kiến trúc **Guardrailed Text-to-Graph** cho chuyên viên điều tra gian lận trên bộ dữ liệu xác định 14 ngày (**3.200 giao dịch**, **320 tài khoản**, **180 thiết bị**, **80 IP**, **45 merchant**, **5 cảnh báo `A01–A05`** và **5 ca đối chứng `C01–C05`**). LLM chỉ đóng vai trò chuyển đổi câu hỏi tiếng Việt thành kế hoạch truy vấn có cấu trúc (`Plan`); mọi phép lọc phạm vi, chấm điểm, trích xuất bằng chứng và lập báo cáo SAR đều do bộ thực thi đồ thị tất định trên máy chủ đảm nhiệm.

## Luồng yêu cầu

```mermaid
flowchart LR
    UI["React 19 + Cytoscape.js<br/>(Cảnh báo / Đối chứng / SAR A4)"] --> API["FastAPI + Cookie HttpOnly<br/>+ Proxy-Safe Origin"]
    API --> BUDGET["Ngân sách AI<br/>(5 RPM/phiên · 150/ngày GMT+7)"]
    BUDGET --> ORCH["Điều phối Planner (tổng 9s)<br/>DeepSeek 3–5s → Gemini 4s → Mẫu"]
    API --> QUICK["Thao tác nhanh / Câu mẫu"]
    ORCH --> CHECK["Kiểm phạm vi & Schema<br/>(Allowlist + Pydantic strict)"]
    QUICK --> CHECK
    SQL[("SQLite 14 ngày (mode=ro)<br/>3.200 tx · SHA-256 manifest")] --> IDX["Case Index (bisect)<br/>+ LRU Summary Cache"]
    SIM["Simulator 0 / 1 / 2,5s<br/>(Cookie + đồng hồ server)"] --> IDX
    CHECK --> EX["Indexed MultiDiGraph Executor<br/>(5 Detector + 5 Đối chứng)"]
    IDX --> EX
    EX --> VIEW["CaseView (≤60 node, ≤120 cạnh)<br/>+ scope_accounts"]
    VIEW --> UI
    VIEW --> SAR["Bản nháp SAR<br/>(Markdown + Bảng in A4)"]
    SAR --> UI
```

`POST /api/v1/session` cấp cookie phiên đã ký và trả `Workspace` gồm danh sách `alerts`, `controls` (`C01–C05`) và trạng thái `ai_mode` (`live` hoặc `template`). Khi chuyên viên đặt câu hỏi tiếng Việt, hệ thống ưu tiên khớp câu mẫu chuẩn trước, sau đó kiểm tra tài khoản ngoài phạm vi, rồi mới gọi chuỗi điều phối `DeepSeek (3s, hoặc 5s qua Deploy khi có Gemini) → Gemini (tối đa 4s) → Bộ khớp tiếng Việt cục bộ` trong tổng đồng hồ đơn điệu `9s`. Kế hoạch sau khi qua `check_scope()` đi vào bộ thực thi đồ thị đã lập chỉ mục để trả `CaseView`. Khi xuất SAR, trình duyệt chỉ gửi `alert_id`, `snapshot_revision` và `plan`; server tính lại từ dữ liệu gốc và dựng báo cáo thống nhất giữa Markdown và bản in A4.

## Các thành phần hệ thống (trạng thái P0 hoàn tất)

| Thành phần | Đầu vào → Đầu ra | Thiết kế đã triển khai |
|---|---|---|
| **Generator & Store** (`scripts/seed_demo.py`, `apps/api/app/graph/store.py`) | `scenario_specs.json` + `--seed 20261127` → SQLite → `dict[id, Case]` | Schema 9 bảng (`accounts` có `account_kind`, `merchants` nối `settlement_account_id`, `alerts` có `kind`, `alert_accounts`, `transactions`, `device_events`, `ip_events`, `devices`, `ips`). Ghi tạm, kiểm `PRAGMA foreign_key_check`, băm SHA-256 hàng đã sắp thứ tự. Nạp một lần qua `mode=ro`; mỗi `Case` giữ `events` đã sắp thứ tự và dùng `_indexed_events` (LRU cache) + `bisect_left`/`bisect_right` để cắt cửa sổ thời gian trong `O(log N)`. |
| **Bộ thực thi & Detector** (`apps/api/app/graph/analysis.py`) | `Case + Plan → CaseView` | Dùng `NetworkX MultiDiGraph` giữ toàn bộ giao dịch song song theo khóa cạnh `event.id`. Bộ nhớ đệm `_summary_metrics` (`lru_cache(maxsize=256)` trên frozen `Case`, tự mất hiệu lực khi `replace()`) tăng tốc liệt kê inbox. 5 detector đã xử lý đầy đủ quy tắc đối chứng merchant/payroll/refund/public IP và cắt tải `60 node / 120 cạnh` theo ưu tiên bằng chứng. |
| **Điều phối AI & Ngân sách** (`apps/api/app/ai/`) | `Ask (prompt | quick_plan) → Plan + plan_source` | `DeepSeekProvider` (JSON mode ở API mặc định, 3s. Deploy dùng 5s khi có Gemini hoặc tối đa 8s khi chạy riêng) → `GeminiProvider` (Structured Output `responseSchema` với enum tối đa 15 tài khoản trong scope, tối đa 4s) → `match_vietnamese_template` (bỏ dấu tiếng Việt, bóc tách cửa sổ `1/6/24/72 giờ`, `1–3 hop`, tài khoản trong scope và chặn hành động ngoài phạm vi). `Budget` thread-safe khóa `5 RPM/phiên` và `150 cuộc gọi/ngày` theo GMT+7; hết ngân sách vẫn cho phép `quick_action` và câu mẫu. |
| **Phiên & Simulator** (`apps/api/app/demo/state.py`) | Cookie đã ký + giờ server + `sim_timeline.json` → `revision, phase, run_id, live` | Cookie `fraud_demo` (`HttpOnly`, `SameSite=Lax`, `TTL=7200s`, `Secure=true` khi HTTPS) lưu `sid`, `epoch`, `started`. `run_id = sha256(sid-epoch)[:12]`; mọi thực thể live có tiền tố `L{run_id}-` bảo đảm cô lập tuyệt đối giữa các phiên. Revision mang dạng `{dataset_version}.{run_id}.{batch_count}`. |
| **API, Proxy & Quan sát** (`apps/api/app/main.py`, `contracts.py`) | JSON → Pydantic strict (`extra="forbid"`) → JSON | Middleware gắn `X-Request-ID`, đặt `Cache-Control: no-store`, giới hạn POST JSON ≤ 8 KB. `_expected_origin()` đọc `X-Forwarded-Proto` và `X-Forwarded-Host` khi `TRUST_PROXY_HEADERS=true` (khớp `--proxy-headers` của `uvicorn`) để POST cùng origin hoạt động chuẩn xác sau Caddy/Render/ALB TLS. Log JSON `fraud_copilot.api` chỉ ghi `request_id`, `method`, `path`, `status`, `latency_ms`, `plan_source` — không ghi prompt, cookie hay API key. |
| **Báo cáo SAR** (`apps/api/app/reports/markdown.py`, `Draft.tsx`) | `CaseView + Plan → Report` | Sinh Markdown UTF-8 gồm tổng hợp số giao dịch/tổng tiền VND, dấu hiệu cộng điểm, bảng trình tự sự kiện GMT+7 (có nhãn `Ngữ cảnh mạng, 0 điểm` cho IP) và danh mục xác minh. UI hiển thị biểu mẫu A4 có cấu trúc (`.report-sheet`), nút xem Markdown gốc, tải file `SAR-{id}.md` và `@media print` nền trắng thuần ẩn điều khiển thừa. |
| **Giao diện React** (`apps/web/src/features/`) | `Workspace / CaseView / Report` → UI | Tự khôi phục phiên khi `F5` (silent `GET /workspace`). Inbox chia tab **Cảnh báo** và **Đối chứng (5)**. Cytoscape.js tự co nhãn `width/height: "label"`, hỗ trợ bấm nút tài khoản chọn làm gốc truy vết (`trace-root`), bộ chọn `Tài khoản gốc` / `Cửa sổ (1/6/24/72h)` / `Số hop (1–3)`, chip gợi ý bấm được khi nhận `422`/`429`, tối ưu cảm ứng `≥ 44px` trên di động `390px`/`320px`. |
| **Đóng gói & Triển khai** (`Dockerfile`, `compose.ec2.yaml`, `deploy/Caddyfile`, `render.yaml`) | Source + lockfile → Multi-stage Docker image | Build 2 tầng (`node:24-bookworm-slim` → `python:3.12-slim` + `uv 0.12.18`), sinh sẵn SQLite trong image, chạy dưới tài khoản non-root `copilot`, có `HEALTHCHECK` và `--proxy-headers --forwarded-allow-ips=*`. Sẵn cấu hình HTTPS tự động cho AWS EC2 (`Caddy`) và Render/Railway (`render.yaml`). |

## Hợp đồng API (`/api/v1`)

Nguồn sự thật duy nhất nằm ở `apps/api/app/contracts.py`, xuất tự động ra `packages/contracts/openapi.json`, `packages/contracts/demo.schema.json`, `packages/contracts/fixtures/a01.json` và sinh kiểu TypeScript vào `apps/web/src/api/schema.ts` (được CI khóa lệch bằng `git diff --exit-code`).

| Phương thức & Route | Đầu vào | Phản hồi & quy tắc nghiệp vụ |
|---|---|---|
| `GET /healthz` | Không cần cookie | `Health(ready, build, dataset_version)`. Trả `503` nếu thiếu seed `A01` hoặc thiếu static build. |
| `POST /api/v1/session` | `{}` | Cấp/tái sử dụng cookie `fraud_demo`, trả `Workspace` (`snapshot_revision`, `alerts`, `controls`, `ai_mode`, `phase`, `run_id`, `default_alert_id`, `simulation_preview`). |
| `GET /api/v1/workspace` | Cookie phiên | Khôi phục trạng thái phiên hiện tại (hỗ trợ giữ phiên qua `F5` và polling simulator mỗi `750 ms`). |
| `GET /api/v1/alerts/{id}` | `?snapshot_revision=…` | Trả `CaseView` mặc định (`case_summary`, 24h) kèm `scope_accounts[]`. Sai revision trả `409`, ngoài phiên trả `404`. |
| `POST /api/v1/investigations` | `alert_id`, `snapshot_revision`, đúng 1 trong `prompt` (≤ 500 ký tự) hoặc `quick_plan` | Trả `Investigation(result, plan, plan_source)`. Câu mơ hồ / ngoài phạm vi trả `422 clarify` kèm `suggestions[]`; hết hạn mức AI trả `429 ai_quota_exceeded` kèm `suggestions[]`. |
| `POST /api/v1/simulations` | `{"scenario_id":"LIVE_POLICE"}` | Khởi chạy idempotent kịch bản 3 lô (`0s / 1s / 2,5s`). |
| `POST /api/v1/reset` | `{}` | Xóa run hiện tại và tăng `epoch` khi đang có run; không ghi vào SQLite. |
| `POST /api/v1/reports` | `alert_id`, `snapshot_revision`, `plan` (tùy chọn) | Tính lại kết quả theo `plan` (mặc định `case_summary`) và trả `Report` (`title`, `filename`, `markdown`, `evidence_ids`, `snapshot_revision`). |

Mã lỗi chuẩn hóa bởi `Error(code, message, request_id, suggestions)`: `401` (hết phiên), `403` (lệch origin), `404` (ngoài phiên), `409` (revision cũ), `413` (body > 8 KB), `415` (sai content-type), `422` (sai schema hoặc `clarify`), `429` (`ai_quota_exceeded`), `503` (chưa sẵn sàng).

## Thuật toán đồ thị, chấm điểm và kiểm soát báo động giả

| Phép phân tích | Thuật toán & giới hạn | Cơ chế kiểm soát báo động giả (False-Positive Controls) |
|---|---|---|
| **Truy vết (`trace_flow`)** | DFS theo thứ tự thời gian tăng nghiêm ngặt (`ts > prev`) trên cạnh `COMPLETED`, `1–3 hop`, trần `200` ứng viên / `12` đường; bảo toàn tiền tố hợp lệ khi chạm ngân sách (`0 điểm`). | Loại bỏ cạnh ngược hoặc bằng thời gian (ví dụ `T104` trong `A01`, chuỗi `TC501–TC503` trong `C05`). |
| **Thiết bị chung (`shared_device`)** | Nhóm `device_event` theo `device_id` trong cửa sổ trượt `24 giờ` (hoạt động nhất quán ngay cả khi truy vấn `72 giờ`), cần `≥ 2` tài khoản khác nhau (`+25 điểm`). Khi ghép vào `trace_flow`, chỉ xét các tài khoản nhận tiền trên đường truy vết. | Miễn trừ cặp `(merchant, settlement)` dùng chung thiết bị POS hợp lệ (`C01`: `MC01`/`SC01` trên `DPOS01`). |
| **Fan-in & Fan-out** | Cửa sổ trượt `fan_in` (`≥ 4` nguồn khác nhau trong `30 phút`, `+20`) và `fan_out` (`≥ 3` đích khác nhau trong `15 phút`, `+20` hoặc `+5` nếu đã có `fan_in` → trần nhóm `25`). Gom toàn bộ cụm khớp (multi-match) thay vì dừng sớm. | Miễn trừ `fan_in` cho tài khoản `merchant` trừ khi tài khoản đó đồng thời phát tán `fan_out` bất thường (`C01` = 0đ, merchant bị lạm dụng vẫn bị bắt). Loại trừ kênh `PAYROLL`, tài khoản `payroll` (`C02`) và giao dịch quyết toán `SETTLEMENT`. |
| **Vòng chuyển tiền (`cycle`)** | Tìm chu trình `3–4` cạnh tăng nghiêm ngặt thời gian trên **toàn bộ tiểu đồ thị tài khoản trong scope** (không chỉ đi qua root), neo `case_root` để chống vòng giả đảo chiều, khử trùng theo tập ID cạnh, hạn mức riêng `12` vòng (`+20 điểm`). | Loại bỏ mọi cạnh kênh `REFUND` (`C03` = 0đ) và giao dịch `FAILED`. |
| **Thiết bị mới (`new_device`)** | Yêu cầu tài khoản đã có ít nhất một thiết bị trong lịch sử trước đó (`ts < login.ts`), lần đầu xuất hiện thiết bị lạ và phát sinh `≥ 1` giao dịch đi `COMPLETED` trong `30 phút` tiếp theo (`+15 điểm`, gom đủ các giao dịch đi). | Không tính điểm sự kiện IP công cộng (`I501`/`I502` trong `A05`, `IP-CAFE-01` trong `C04` chỉ hiển thị ngữ cảnh `0 điểm`). |

- **Điểm & mức độ:** `score = min(100, sum(points))` tính trên cửa sổ chuẩn `24 giờ` (`LOW < 25`, `MEDIUM 25–44`, `HIGH ≥ 45`).
- **Cắt tải bảo toàn bằng chứng (`60 node / 120 cạnh`):** Mọi sự kiện thuộc `findings` được ưu tiên nạp trước sự kiện nền. Nếu vượt ngưỡng, bật cờ `truncated=true`, tự xóa nút gốc nếu cô lập khỏi các cạnh được giữ, và loại bỏ các `finding` thiếu ID để giữ bất biến: *100% mã trên đồ thị và trong dấu hiệu đều phân giải được tới `evidence[]`*.

## Quyết định kiến trúc đã chốt

1. **Một origin & SQLite nhúng chỉ đọc:** Phục vụ SPA và FastAPI trên cùng cổng giúp loại bỏ rủi ro CORS, giảm độ trễ và giữ đỉnh bộ nhớ tiến trình thực đo chỉ `76,14 MB` RSS (`< 350 MB` mục tiêu trên gói `512 MB`), đủ chỗ cho bộ dữ liệu 14 ngày `3.200` giao dịch và 5 phiên song song.
2. **Ảnh chụp mô phỏng dẫn xuất từ cookie + đồng hồ server:** Không cần hàng đợi nền hay ghi vào SQLite. Các phiên độc lập giữ `run_id` riêng biệt, chịu được tải lại trang (`F5`) và dễ kiểm thử tất định bằng đồng hồ giả.
3. **LLM chỉ lập kế hoạch (`Plan`), không bao giờ tính toán hay sinh bằng chứng:** Giới hạn bề mặt prompt-injection bằng `responseSchema`, danh sách allowlist tài khoản trong scope và lớp `check_scope()` độc lập trước khi chạy đồ thị; khi mất mạng hoặc hết hạn mức vẫn bảo toàn năng lực điều tra qua chế độ mẫu và thao tác nhanh.
