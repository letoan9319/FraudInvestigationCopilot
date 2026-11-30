# Fraud Investigation Copilot

[![Verify scaffold](https://github.com/letoan9319/FraudInvestigationCopilot/actions/workflows/ci.yml/badge.svg)](https://github.com/letoan9319/FraudInvestigationCopilot/actions/workflows/ci.yml)

Bàn làm việc tiếng Việt hỗ trợ chuyên viên điều tra giao dịch đáng ngờ trong ví điện tử. Hệ thống kết hợp bộ lập kế hoạch ngôn ngữ tự nhiên có kiểm chứng (**DeepSeek → Gemini → Chế độ mẫu**), bộ phân tích đồ thị dòng tiền tất định trên sổ cái 14 ngày (**3.200 giao dịch**), mô phỏng cảnh báo trực tiếp cô lập từng phiên và xuất bản nháp **SAR** chuẩn in A4.

> Điểm `0–100` chỉ dùng để xếp hạng ưu tiên hồ sơ cần xác minh, không tự động kết luận gian lận hay khóa tài khoản.

**Tài liệu dự án:** [Báo cáo kỹ thuật 3 trang (PDF A4)](docs/technical-report.pdf) · [Báo cáo kỹ thuật (Markdown)](docs/technical-report.md) · [Kiến trúc, API & quy tắc tính điểm](docs/architecture.md) · [Kế hoạch triển khai](docs/implementation-plan.md)

## Tính năng chính

- **Sổ cái 14 ngày & đối chứng chống báo động giả:** Bộ sinh dữ liệu xác định (`--seed 20261127`) gồm **3.200 giao dịch**, **320 tài khoản**, **180 thiết bị**, **80 IP**, **45 merchant** với **5 hồ sơ cảnh báo (`A01–A05`)** và **5 hồ sơ đối chứng hợp lệ (`C01–C05`)** đạt `0/100` (POS bán lẻ, chi hộ lương, hoàn tiền `REFUND`, trùng Wi-Fi công cộng, nhánh ngược thời gian).
- **Truy vấn tiếng Việt có kiểm chứng (Guardrailed Text-to-Graph):** Điều phối theo trần `9 giây` (**DeepSeek** (`3s` mặc định, `5s` qua Deploy khi có Gemini) → **Gemini** (tối đa `4s` trong thời gian còn lại) → bộ phân tích mẫu tiếng Việt), giới hạn `5 lượt/phút/phiên` & `150 lượt/ngày`, chỉ sinh `Plan` theo JSON Schema và kiểm tra allowlist tài khoản trong phạm vi hồ sơ trước khi thực thi.
- **Đồ thị dòng tiền tương tác & tùy chỉnh phạm vi:** Hiển thị Cytoscape.js với 5 bộ phát hiện (*truy vết tăng thời gian*, *vòng chuyển tiền 3–4 cạnh trên toàn tiểu đồ thị*, *thiết bị chung cửa sổ trượt 24 giờ*, *gom tiền / tỏa tiền*, *thiết bị mới*), cho phép chọn **Tài khoản gốc** trực tiếp trên đồ thị, chỉnh **Cửa sổ** (`1 / 6 / 24 / 72 giờ`) và **Số hop** (`1–3 hop`).
- **Mô phỏng trực tiếp & giữ phiên qua `F5`:** Kịch bản `LIVE_POLICE` đẩy 3 lô sự kiện tại giây `0 / 1 / 2,5` (`0 → 25 → 45 điểm`, tự thêm hồ sơ thứ 6 gắn nhãn `LIVE`), cô lập hoàn toàn giữa các phiên bằng cookie HttpOnly đã ký và tự khôi phục trạng thái khi tải lại trang.
- **Xuất báo cáo SAR chuẩn in A4:** Tái tính từ cùng `snapshot_revision`, hiển thị lưới metadata, điểm từng dấu hiệu và bảng trình tự sự kiện GMT+7, hỗ trợ xem/tải Markdown (`SAR-<id>.md`) và in PDF A4 nền trắng.

## Chạy bản local

Cần `uv`, Node.js 24 và npm. Chạy từ thư mục gốc của repo. **Không bắt buộc API key AI** để chạy local — nếu chưa điền `GEMINI_API_KEY` hoặc `DEEPSEEK_API_KEY`, hệ thống tự chạy bộ phân tích mẫu tiếng Việt; khi có key trong `.env`, giao diện tự bật **Trợ lý AI trực tuyến**.

```powershell
uv sync --project apps/api --frozen --python 3.12
uv run --project apps/api --frozen python -m scripts.seed_demo --seed 20261127
npm --prefix apps/web ci
npm --prefix apps/web run build
uv run --project apps/api --frozen uvicorn apps.api.app.main:app --port 8080
```

Mở [ứng dụng local](http://127.0.0.1:8080) và bấm **Vào bản demo**. [OpenAPI tương tác](http://127.0.0.1:8080/docs) và [readiness](http://127.0.0.1:8080/healthz) chạy trên cùng cổng. Khi sửa frontend, giữ API ở cổng `8080`, chạy thêm `npm --prefix apps/web run dev` và build lại `apps/web` trước khi đóng gói.

### Chạy local bằng Docker Compose

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Các biến môi trường chính trong `.env.example`:

- **Phiên & bảo mật:** `COOKIE_SECURE=false` cho HTTP local (`true` khi chạy sau HTTPS), `SESSION_SECRET` (bắt buộc và ổn định qua restart khi `COOKIE_SECURE=true`), `TRUST_PROXY_HEADERS=true`, `BUILD_ID=local`, `PORT=8080`.
- **AI Planner (tùy chọn):** `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-2.5-flash-lite`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL=deepseek-chat`, `DEEPSEEK_BASE_URL` (tùy chọn khi dùng gateway khác), `AI_RPM_PER_SESSION=5`, `AI_DAILY_QUOTA=150`.
- **Tên miền HTTPS (AWS EC2 / Caddy):** `DOMAIN=localhost` (đổi sang tên miền công khai khi triển khai EC2).

## Trải nghiệm trong ba phút

Sau khi gửi câu hỏi, khung chat hiển thị tóm tắt kết quả. Mở **Xem đồ thị và bằng chứng** để xem đường tiền hoặc **Mã bằng chứng** để chọn một sự kiện. Khi cấu hình DeepSeek, **Giải thích sâu** gọi thêm một lượt với reasoning mức cao trên dữ liệu của chính kết quả đó và trả các ý diễn giải có dẫn chứng. Lượt này dùng chung hạn mức gọi AI với bộ lập kế hoạch.

1. **Điều tra hồ sơ A01:** Bấm **Vào bản demo** → mở **A01** (*Giả danh công an*), bấm **Dùng câu hỏi gợi ý** hoặc nhập câu hỏi tiếng Việt → **Phân tích**. Đường tiền tăng thời gian là `V001 → M101 → M102 → M103` (`T104` xảy ra trước nên bị loại khỏi đường truy vết), `E101`/`E102` nối về thiết bị dùng chung `D007` (`+25 điểm`).
2. **Tùy chỉnh phạm vi & chọn gốc trên đồ thị:** Bấm trực tiếp vào một nút tài khoản trên đồ thị Cytoscape (ví dụ `M101`) hoặc chọn từ **Tài khoản gốc**, chỉnh **Cửa sổ** (`1 / 6 / 24 / 72 giờ`) và **Số hop** (`1–3 hop`), rồi bấm nút thao tác nhanh (**Truy vết dòng tiền**, **Thiết bị chung**, **Vòng chuyển tiền**, **Tóm tắt hồ sơ**).
3. **Kiểm bằng chứng & xuất SAR chuẩn A4:** Chọn `T102` trong danh sách bằng chứng hoặc trên cạnh đồ thị để xem chi tiết `M101 → M102` (**14.500.000 VND**). Bấm **Tạo bản nháp SAR** để mở biểu mẫu A4, chuyển xem Markdown gốc, **Tải Markdown** (`SAR-A01.md`) hoặc **In / Lưu PDF**.
4. **Kiểm tra 5 hồ sơ đối chứng (`C01–C05`):** Chuyển sang tab **Đối chứng (5)** để xem 5 ca nghiệp vụ hợp lệ (`C01` POS bán lẻ, `C02` chi hộ lương, `C03` hoàn tiền `REFUND`, `C04` Wi-Fi công cộng, `C05` lệch ngược thời gian) đều đạt `0/100` (**Thấp**).
5. **Mô phỏng trực tiếp & giữ phiên khi `F5`:** Bấm **Chạy mô phỏng** (`LIVE_POLICE`). Điểm tăng `0 → 25 → 45` (**Cao**) và tự thêm hồ sơ `LIVE` vào đầu inbox. Nhấn `F5` để kiểm tra khôi phục phiên, mở thêm cửa sổ ẩn danh để kiểm cô lập đa phiên và bấm **Đặt lại demo** để quay về 5 hồ sơ ban đầu.

## Triển khai công khai (HTTPS)

### 1. AWS EC2 với Docker Compose + Caddy Auto-TLS

Repo cung cấp sẵn `compose.ec2.yaml` và `deploy/Caddyfile` để tự động cấp chứng chỉ Let's Encrypt, gắn security headers (`HSTS`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`) và reverse proxy về container non-root `copilot:8080`:

```bash
test -f .env || cp .env.example .env
# Với cài mới, chạy lệnh dưới đây rồi dán kết quả vào SESSION_SECRET trong .env.
openssl rand -hex 32
# Cập nhật .env:
#   DOMAIN=copilot.example.com
#   COOKIE_SECURE=true
#   TRUST_PROXY_HEADERS=true
#   GEMINI_API_KEY=...        # tùy chọn
#   DEEPSEEK_API_KEY=...      # tùy chọn
docker compose -f compose.ec2.yaml up -d --build
curl -fsS https://copilot.example.com/healthz
```

**Dùng Neo4j trên EC2.** Giữ `DOMAIN`, `SESSION_SECRET` và khóa AI đã cấu hình. Đặt mật khẩu Neo4j riêng trong `NEO4J_PASSWORD` ở `.env`, sau đó chạy từ cùng checkout và cùng Compose project với bản đang hoạt động để duy trì volume Caddy.

```bash
docker compose -f compose.ec2.yaml -f compose.neo4j.yaml up -d --build
docker compose -f compose.ec2.yaml -f compose.neo4j.yaml logs graph-import
curl -fsS https://copilot.example.com/healthz
```

Neo4j chỉ hoạt động trong mạng Docker. FastAPI khởi động sau khi nạp snapshot thành công. Neo4j cung cấp dữ liệu hồ sơ, NetworkX thực hiện truy vết và chấm điểm.

**Bật thử nghiệm GNN.** Thêm overlay `compose.gnn.yaml` vào cuối lệnh. File điểm kèm theo được tính từ snapshot demo `fixture-v1-68b6616ebf8f`. Dashboard mặc định xếp theo luật và hiển thị tùy chọn GNN khi file điểm khớp snapshot và đủ hồ sơ cảnh báo. Kết quả benchmark hiện chưa đạt ngưỡng đề xuất cho bản thi.

```bash
docker compose -f compose.ec2.yaml -f compose.neo4j.yaml -f compose.gnn.yaml up -d --build
```

Tái tạo benchmark với `uv run --project apps/api --with-requirements scripts/requirements-gnn.txt python -m scripts.benchmark_gnn`. Sau khi cấu hình kết nối Neo4j trong môi trường huấn luyện, thêm `--scores-out <file.json>` để xuất điểm cho snapshot đang hoạt động. Cấu hình `MOMO_GNN_SCORES_FILE` nếu dùng file riêng. [Báo cáo GNN](docs/gnn-ranking-benchmark.json)

Benchmark GNN theo thời gian so sánh bộ luật, LightGBM, GraphSAGE và GNN đọc thuộc tính từng cạnh trên cùng hồ sơ giả lập. Ba seed lấy mẫu lại cùng một họ kịch bản test. Các giao dịch trong bộ sinh đều là `COMPLETED/TRANSFER`, nên điểm benchmark chưa đo giá trị của trạng thái và kênh. Độ trễ ghi trong JSON chỉ đo phần forward trên CPU Windows. [Kết quả GNN theo thời gian](docs/temporal-gnn-benchmark.json)

```bash
uv run --project apps/api --with-requirements scripts/requirements-temporal-gnn.txt python -m scripts.benchmark_temporal_gnn
```

### 2. Render / Railway bằng Blueprint `render.yaml`

Repo kèm sẵn `render.yaml` (`env: docker`, `dockerfilePath: ./Dockerfile`, `healthCheckPath: /healthz`, tự sinh `SESSION_SECRET`, bật sẵn `COOKIE_SECURE=true` và `TRUST_PROXY_HEADERS=true`):

- **Render:** Kết nối repository → chọn **New Blueprint Instance** → Render tự đọc `render.yaml`, dựng image đa tầng và khai báo thêm `GEMINI_API_KEY` / `DEEPSEEK_API_KEY` (tùy chọn).
- **Railway:** Tạo dịch vụ từ `Dockerfile` gốc, cấu hình `COOKIE_SECURE=true`, `TRUST_PROXY_HEADERS=true`, `SESSION_SECRET=<32-byte-hex>`. `Dockerfile` tự nhận `PORT` động và bật `--proxy-headers --forwarded-allow-ips=*`.

## Đánh giá, benchmark và kiểm thử

Chạy các lệnh sau từ thư mục gốc (Playwright tự khởi động API ở cổng `18080` và đóng khi xong):

```powershell
# Lint, unit/integration tests và đánh giá AI Planner (20 câu hỏi tiếng Việt)
uv run --project apps/api --frozen ruff check apps/api scripts
uv run --project apps/api --frozen pytest apps/api/tests -q
uv run --project apps/api --frozen python -m scripts.eval_planner --mode template

# Benchmark phát hành trên bộ dữ liệu 3.200 giao dịch (startup, RSS, p50/p95, 5 phiên đồng thời)
uv run --project apps/api --frozen python -m scripts.benchmark_release

# Kiểm thử E2E trên Chromium thật (desktop + mobile 390px/320px + chế độ in A4)
Push-Location apps/web
npx playwright install chromium --only-shell
npm run e2e
Pop-Location
```

### Nghiệm thu AI trên staging

Trên bản staging đã cấu hình key, chạy bộ đánh giá từ môi trường ứng dụng. Lệnh đầu kiểm tra chuỗi DeepSeek → Gemini → bộ mẫu. Lệnh thứ hai chỉ gọi DeepSeek để đo riêng provider chính.

```powershell
uv run --project apps/api --frozen python -m scripts.eval_planner --mode live
uv run --project apps/api --frozen python -m scripts.eval_planner --mode live --provider deepseek --json
```

Mỗi câu trong báo cáo có danh sách provider đã thử theo thứ tự (`provider_attempts`), nguồn kết quả cuối (`source`) và đáp án thực tế. Với 17 câu có kế hoạch, runner chạy kế hoạch qua bộ phân tích đồ thị và đối chiếu chính xác các ID bằng chứng theo thời gian. Báo cáo ghi phiên bản dataset, tên model, số câu và p50/p95 theo nguồn. Độ trễ đo từ lúc nhận câu hỏi đến lúc planner trả quyết định, bao gồm các lần thử provider trước đó.

Chế độ live mặc định cần đạt ít nhất 18/20 câu và có ít nhất một kế hoạch từ provider khớp cả đáp án lẫn danh sách bằng chứng có giao dịch hoặc sự kiện. `--min-pass` điều chỉnh ngưỡng số câu. Mã thoát `0` nghĩa là đạt, `1` nghĩa là trượt nghiệm thu và `2` báo cấu hình hoặc tham số CLI thiếu hay sai. `--json` xuất báo cáo ra stdout để lưu kết quả của lần chạy.

### Đồng bộ hợp đồng

Khi thay đổi DTO hoặc fixture, xuất lại hợp đồng dùng chung và build lại frontend:

```powershell
uv run --project apps/api --frozen python -m scripts.export_contracts
npm --prefix apps/web run contracts
npm --prefix apps/web run build
```

**Chỉ số kiểm chứng thực tế (`--seed 20261127`, `sha256: 68b6616ebf8f...`):**

- **Bộ dữ liệu 14 ngày:** `3.200` giao dịch, `320` tài khoản, `180` thiết bị, `80` IP, `45` merchant, `909` sự kiện thiết bị, `605` sự kiện IP, `10` hồ sơ (`A01–A05`, `C01–C05`).
- **Kiểm thử & CI:** `46/46` bài kiểm thử backend (`pytest`), `2/2` kịch bản Playwright Chromium E2E, `ruff` sạch, `0` lệch hợp đồng OpenAPI/TypeScript, CI kiểm Docker non-root `uid=999` và proxy HTTPS `X-Forwarded-Proto`.
- **Đánh giá 20 câu hỏi tiếng Việt (`scripts/eval_planner.py`, chế độ mẫu):** `20/20` (`100,0%`), `p50 = 0,097 ms`, `p95 = 1,157 ms`.
- **Benchmark phát hành (`scripts/benchmark_release.py`):** nạp khởi động `126,24 ms`, `OS RSS = 65,93 MB` (đỉnh `71,25 MB`, ngưỡng `< 350 MB`), 30 truy vấn đồ thị đã warm đạt `p50 = 8,06 ms` / `p95 = 9,52 ms` (ngưỡng `< 800 ms`), `5/5` phiên mô phỏng đồng thời cô lập trong `172,52 ms`.

## Bản đồ mã nguồn

| Đường dẫn | Trách nhiệm |
|---|---|
| [Dữ liệu & kịch bản](data/) | `schema.sql`, `scenario_specs.json` (`A01–A05`, `C01–C05`), `sim_timeline.json`, `golden_cases.json`, `eval_prompts_vi.json`. |
| [Generator & đánh giá](scripts/) | `seed_demo.py` (14 ngày, SHA-256 manifest), `export_contracts.py`, `eval_planner.py`, `benchmark_release.py`. |
| [Đồ thị & bộ phát hiện](apps/api/app/graph/) | `store.py` (nạp `mode=ro`, chỉ mục thời gian nhị phân), `analysis.py` (5 detector, cache điểm, cắt 60/120 bảo toàn bằng chứng). |
| [AI Planner & ngân sách](apps/api/app/ai/) | `planner.py`, `budget.py` (`5 RPM/phiên`, `150/ngày`), `providers/gemini.py`, `providers/deepseek.py`. |
| [Phiên, SAR & API](apps/api/app/) | `demo/state.py` (cookie đã ký + simulator), `reports/markdown.py`, `contracts.py`, `main.py` (proxy-safe origin + log JSON ẩn danh). |
| [Hợp đồng dùng chung](packages/contracts/) | OpenAPI, JSON Schema và fixture `a01.json` đồng bộ tự động với TypeScript `apps/web/src/api/schema.ts`. |
| [Giao diện React](apps/web/src/features/) | Inbox `Cảnh báo`/`Đối chứng`, đồ thị Cytoscape.js, trợ lý + bộ lọc `window`/`hop`/`root`, bảng SAR chuẩn in A4. |
| [Triển khai & CI](deploy/) | `Dockerfile` (non-root + `--proxy-headers`), `compose.ec2.yaml`, `deploy/Caddyfile`, `render.yaml`, `.github/workflows/ci.yml`. |
| [Tài liệu & báo cáo](docs/) | `architecture.md`, `implementation-plan.md`, `technical-report.md`, `technical-report.html`, `technical-report.pdf`. |

## Nguồn dữ liệu và giấy phép

Toàn bộ dữ liệu giao dịch, tài khoản, thiết bị, IP và lời trình báo đều là dữ liệu giả lập nội bộ do dự án tạo sinh bằng PRNG có seed, không chứa thông tin định danh khách hàng thật. Mã nguồn phát hành theo [giấy phép MIT](LICENSE). Phụ thuộc đã khóa phiên bản nằm trong [uv.lock](apps/api/uv.lock) và [package-lock.json](apps/web/package-lock.json). Phông chữ Playfair Display và Source Sans 3 được đóng gói qua Fontsource kèm [giấy phép phông chữ](apps/web/public/licenses/).
