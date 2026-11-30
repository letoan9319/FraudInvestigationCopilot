# Fraud Investigation Copilot

Bàn làm việc tiếng Việt hỗ trợ chuyên viên điều tra giao dịch đáng ngờ trong ví điện tử. Bản nâng cấp **P0 (28/11/2026)** vận hành trên bộ dữ liệu xác định 14 ngày (**3.200 giao dịch**, **320 tài khoản**, **180 thiết bị**, **80 IP**, **45 merchant**), gồm **5 hồ sơ cảnh báo (`A01–A05`)** và **5 hồ sơ đối chứng chống báo động giả (`C01–C05`)**, tích hợp bộ lập kế hoạch tiếng Việt có kiểm chứng (**Gemini** → **DeepSeek** → **Chế độ mẫu**), đồ thị tương tác tùy chỉnh cửa sổ `1–72 giờ` & `1–3 hop`, mô phỏng cảnh báo trực tiếp cô lập từng phiên và xuất bản nháp **SAR** chuẩn in A4. Điểm `0–100` dùng để ưu tiên hồ sơ cần xác minh, không tự động kết luận gian lận.

**Tài liệu dự án:** [Báo cáo kỹ thuật 3 trang (Markdown)](docs/technical-report.md) · [Báo cáo kỹ thuật (PDF A4)](docs/technical-report.pdf) · [Kiến trúc, API & quy tắc tính điểm](docs/architecture.md) · [Kế hoạch triển khai P0](docs/implementation-plan.md).

## Chạy bản local

Cần `uv`, Node.js 24 và npm. Chạy từ thư mục gốc của repo. Lệnh đầu cài Python 3.12 và các phụ thuộc theo lockfile. **Không bắt buộc API key AI** để chạy bản demo local (hệ thống tự dùng chế độ mẫu tiếng Việt; nếu có `GEMINI_API_KEY` hoặc `DEEPSEEK_API_KEY` trong `.env`, hệ thống tự bật **Trợ lý AI trực tuyến**).

```powershell
uv sync --project apps/api --frozen --python 3.12
uv run --project apps/api --frozen python -m scripts.seed_demo --seed 20261127
npm --prefix apps/web ci
npm --prefix apps/web run build
uv run --project apps/api --frozen uvicorn apps.api.app.main:app --port 8080
```

Mở [ứng dụng local](http://127.0.0.1:8080) để vào **Tổng quan vận hành**. [OpenAPI tương tác](http://127.0.0.1:8080/docs) và [readiness](http://127.0.0.1:8080/healthz) phục vụ trên cùng cổng. Khi sửa frontend, giữ API ở cổng `8080`, chạy thêm `npm --prefix apps/web run dev` và truy cập URL Vite in ra. Nếu API dùng cổng khác, đặt `DEV_API_TARGET` thành URL tương ứng. Vite phục vụ bản React trước đây tại `/legacy.html` để đối chiếu trong môi trường phát triển.

### Chạy local bằng Docker Compose

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Các biến môi trường chính trong `.env.example`:

- **Phiên & bảo mật:** `COOKIE_SECURE=false` cho HTTP local (`true` khi chạy sau HTTPS), `SESSION_SECRET` (bắt buộc và giữ ổn định qua restart khi `COOKIE_SECURE=true`), `TRUST_PROXY_HEADERS=true`, `BUILD_ID=local`, `PORT=8080`.
- **AI Planner (tùy chọn):** `GEMINI_API_KEY`, `GEMINI_MODEL=gemini-2.5-flash-lite`, `DEEPSEEK_API_KEY`, `DEEPSEEK_MODEL=deepseek-chat`, `AI_RPM_PER_SESSION=5`, `AI_DAILY_QUOTA=150`.
- **Tên miền HTTPS (AWS EC2 / Caddy):** `DOMAIN=localhost` (đổi sang tên miền công khai khi triển khai EC2).

## Chạy MoMo với Neo4j

Overlay cục bộ tạo một Neo4j Community và volume dành riêng cho MoMo. Neo4j chỉ truy cập được trên mạng Docker. Điền một mật khẩu Neo4j riêng (tối thiểu 8 ký tự) vào `.env`, rồi chạy:

```powershell
docker compose -f compose.yaml -f compose.neo4j.yaml up --build -d
docker compose -f compose.yaml -f compose.neo4j.yaml logs graph-import
curl.exe --fail http://127.0.0.1:8080/healthz
```

`graph-import` nạp ledger giả lập từ SQLite vào Neo4j một lần, kể cả các giao dịch nền. Mỗi phiên bản dùng mã băm của ledger để định danh. Nạp lại cùng phiên bản không nhân đôi giao dịch. Khi một bản import hoàn tất, API đọc bản đang hoạt động vào lúc khởi động. Khởi động lại API sau khi nạp một phiên bản mới. Dừng môi trường bằng `docker compose -f compose.yaml -f compose.neo4j.yaml down`.

Dữ liệu có các nút `MomoAccount`, `MomoDevice`, `MomoIP`, `MomoMerchant` và `MomoCase`. Các cạnh `TRANSFERRED_TO`, `USED_DEVICE` và `CONNECTED_FROM_IP` giữ ID bằng chứng và mốc thời gian. Cạnh giao dịch giữ thêm số tiền, chiều, trạng thái và kênh. Nút `MomoGraph` liên kết tới snapshot đang hoạt động bằng `SERVES`.

Khi `GRAPH_BACKEND=neo4j`, API lấy hồ sơ từ Neo4j. Với môi trường bên ngoài Docker Compose, cung cấp `NEO4J_URI` và `NEO4J_PASSWORD`, cùng `NEO4J_USERNAME` và `NEO4J_DATABASE` nếu khác `neo4j`. Nếu không đọc được snapshot, `/healthz` trả 503. Cấu hình mặc định dùng SQLite. Engine Python vẫn thực hiện truy vết, tính điểm và xử lý mô phỏng riêng theo phiên. LLM vẫn dùng kế hoạch truy vấn có kiểm tra phạm vi.

Neo4j là nguồn dữ liệu cho bước tiếp theo. Khi dựng đồ thị con cho GNN, chọn snapshot, giới hạn theo phạm vi tài khoản và chỉ lấy cạnh có thời gian không vượt quá thời điểm lập hồ sơ. Khi thêm công cụ truy vấn cho LLM, dùng Cypher cố định có tham số và kiểm tra ID bằng chứng theo phiên.

## Trải nghiệm trong ba phút

1. **Điều tra hồ sơ A01.** Trong **Tổng quan vận hành**, mở **A01** (*Giả danh công an*), bấm **Dùng câu hỏi gợi ý** hoặc nhập câu hỏi tiếng Việt rồi bấm **Phân tích**. Đường tiền theo thời gian là `V001 → M101 → M102 → M103`. Mở phần giải trình để đối chiếu thời điểm `T104` với `T101` và kiểm tra dấu hiệu dùng chung thiết bị `D007` qua `E101`/`E102` (`+25 điểm`).
2. **Tùy chỉnh phạm vi trên đồ thị.** Bấm nút tài khoản (ví dụ `M101`) hoặc chọn từ danh sách **Tài khoản gốc**, chỉnh **Cửa sổ** (`1 / 6 / 24 / 72 giờ`) và **Số chặng** (`1–3`), rồi chọn **Truy vết dòng tiền**, **Thiết bị chung**, **Vòng chuyển tiền** hoặc **Tóm tắt hồ sơ**.
3. **Kiểm bằng chứng & xuất SAR chuẩn A4:** Chọn `T102` trong danh sách bằng chứng hoặc trên cạnh đồ thị để xem chi tiết `M101 → M102` (**14.500.000 VND**). Bấm **Tạo bản nháp SAR** để mở biểu mẫu A4 có lưới metadata, bảng trình tự sự kiện GMT+7, nút chuyển xem Markdown gốc, **Tải Markdown** (`SAR-A01.md`) hoặc **In / Lưu PDF** trên nền trắng chuẩn in.
4. **Kiểm tra hồ sơ đối chứng.** Quay về tổng quan, chọn **Đối chứng**, mở **C04** rồi bấm **Vì sao 0 điểm?**. Mở từng mã để đối chiếu IP quán cà phê, thiết bị riêng của từng tài khoản và giao dịch `TC401`.
5. **Chạy mô phỏng.** Bấm **Chạy mô phỏng** (`LIVE_POLICE`) ở tổng quan. Sau khi nhận đủ sự kiện, dashboard thêm hồ sơ thứ sáu với nhãn **Mô phỏng** và điểm `45/100`. Tải lại trang để kiểm tra phiên giữ nguyên qua cookie HttpOnly. Mở cửa sổ ẩn danh để kiểm tra tính cô lập, rồi bấm **Đặt lại demo** để khôi phục danh sách ban đầu.

## Triển khai công khai (HTTPS)

### 1. AWS EC2 với Docker Compose + Caddy Auto-TLS

Repo cung cấp sẵn `compose.ec2.yaml` và `deploy/Caddyfile` để tự động cấp chứng chỉ Let's Encrypt, cấu hình security headers (`HSTS`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`) và reverse proxy về container `copilot:8080` chạy người dùng non-root `copilot`.

```bash
cp .env.example .env
# Cập nhật .env:
#   DOMAIN=copilot.example.com
#   SESSION_SECRET=$(openssl rand -hex 32)
#   COOKIE_SECURE=true
#   TRUST_PROXY_HEADERS=true
#   GEMINI_API_KEY=...        # tùy chọn
#   DEEPSEEK_API_KEY=...      # tùy chọn
docker compose -f compose.ec2.yaml up -d --build
curl -fsS https://copilot.example.com/healthz
```

### 2. Render / Railway bằng Blueprint `render.yaml`

Repo kèm sẵn `render.yaml` (`env: docker`, `dockerfilePath: ./Dockerfile`, `healthCheckPath: /healthz`, tự sinh `SESSION_SECRET`, bật sẵn `COOKIE_SECURE=true` và `TRUST_PROXY_HEADERS=true`):

- **Render:** Kết nối repository → chọn **New Blueprint Instance** → Render tự đọc `render.yaml`, dựng image đa tầng và khai báo biến bí mật tùy chọn (`GEMINI_API_KEY`, `DEEPSEEK_API_KEY`).
- **Railway:** Tạo dự án từ repo dùng `Dockerfile` ở thư mục gốc, gắn các biến môi trường `COOKIE_SECURE=true`, `TRUST_PROXY_HEADERS=true`, `SESSION_SECRET=<32-byte-hex>`, `GEMINI_API_KEY` / `DEEPSEEK_API_KEY` (tùy chọn). `Dockerfile` tự đọc `PORT` động và bật `--proxy-headers --forwarded-allow-ips=*`.

## Đánh giá, benchmark và kiểm thử

Chạy các lệnh sau từ thư mục gốc (Playwright tự khởi động API trên cổng `18080` và tắt khi hoàn tất):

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

Trên bản staging đã cấu hình key, chạy bộ đánh giá từ môi trường ứng dụng. Lệnh đầu kiểm tra chuỗi Gemini → DeepSeek → bộ mẫu. Lệnh thứ hai chỉ gọi DeepSeek để đo riêng provider dự phòng.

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

**Chỉ số kiểm chứng thực tế trên bộ dữ liệu `--seed 20261127` (`sha256: 68b6616ebf8f...`):**

- **Bộ dữ liệu 14 ngày:** `3.200` giao dịch, `320` tài khoản, `180` thiết bị, `80` IP, `45` merchant, `909` sự kiện thiết bị, `605` sự kiện IP, `10` hồ sơ (`A01–A05`, `C01–C05`).
- **Kiểm thử tự động:** `38/38` bài kiểm thử backend (`pytest`), `2/2` kịch bản Playwright Chromium E2E, `ruff` sạch, `0` lệch hợp đồng OpenAPI/TypeScript, container non-root và proxy HTTPS `X-Forwarded-Proto` xác thực đạt.
- **Đánh giá 20 câu hỏi tiếng Việt (`scripts/eval_planner.py`, chế độ mẫu):** `20/20` (`100,0%`), `p50 = 0,086 ms`, `p95 = 1,130 ms`.
- **Benchmark phát hành (`scripts/benchmark_release.py`):** nạp khởi động `207,82 ms`, `OS RSS = 67,60 MB` (đỉnh `76,14 MB`, ngưỡng `< 350 MB`), 30 truy vấn đồ thị đã warm đạt `p50 = 7,08 ms` / `p95 = 8,66 ms` (ngưỡng `< 800 ms`), `5/5` phiên mô phỏng đồng thời cô lập hoàn toàn trong `150,0 ms`.

## Bản đồ mã nguồn

| Đường dẫn | Trách nhiệm |
|---|---|
| [Dữ liệu & kịch bản](data/) | `schema.sql`, `scenario_specs.json` (`A01–A05`, `C01–C05`), `sim_timeline.json`, `golden_cases.json`, `eval_prompts_vi.json`. |
| [Generator & đánh giá](scripts/) | `seed_demo.py` (14 ngày, SHA-256 manifest), `export_contracts.py`, `eval_planner.py`, `benchmark_release.py`. |
| [Đồ thị & bộ phát hiện](apps/api/app/graph/) | `store.py` (nạp `mode=ro`, chỉ mục thời gian nhị phân), `analysis.py` (5 detector, cache điểm, cắt 60/120 bảo toàn bằng chứng). |
| [AI Planner & ngân sách](apps/api/app/ai/) | `planner.py`, `budget.py` (`5 RPM/phiên`, `150/ngày`), `providers/gemini.py`, `providers/deepseek.py`. |
| [Phiên, SAR & API](apps/api/app/) | `demo/state.py` (cookie đã ký + simulator), `reports/markdown.py`, `contracts.py`, `main.py` (proxy-safe origin + log JSON ẩn danh). |
| [Hợp đồng dùng chung](packages/contracts/) | OpenAPI, JSON Schema và fixture `a01.json` đồng bộ tự động với TypeScript `apps/web/src/api/schema.ts`. |
| [Dashboard](apps/web/src/dashboard/) | HTML, CSS và JavaScript thuần cho tổng quan vận hành, điều tra với Cytoscape.js, giải trình A01/C04 và bản in SAR A4. |
| [Triển khai & CI](deploy/) | `Dockerfile` (non-root + `--proxy-headers`), `compose.ec2.yaml`, `deploy/Caddyfile`, `render.yaml`, `.github/workflows/ci.yml`. |
| [Tài liệu & báo cáo](docs/) | `architecture.md`, `implementation-plan.md`, `technical-report.md`, `technical-report.html`, `technical-report.pdf`. |

## Nguồn dữ liệu và giấy phép

Toàn bộ dữ liệu giao dịch, tài khoản, thiết bị, IP và lời trình báo đều là dữ liệu giả lập nội bộ do dự án tạo sinh bằng PRNG có seed, không chứa thông tin định danh khách hàng thật. Mã nguồn phát hành theo [giấy phép MIT](LICENSE). Phụ thuộc đã khóa phiên bản nằm trong [uv.lock](apps/api/uv.lock) và [package-lock.json](apps/web/package-lock.json). Phông chữ Playfair Display và Source Sans 3 được đóng gói qua Fontsource kèm [giấy phép phông chữ](apps/web/public/licenses/).

- **Tài sản và thư viện có sẵn.** Dashboard tái sử dụng API workspace, đồ thị, nội dung giải trình và mẫu SAR của dự án. Các phụ thuộc bên thứ ba chính gồm Cytoscape.js, Vite, Fontsource, FastAPI, HTTPX, NetworkX và Neo4j Python Driver. React dùng cho giao diện đối chiếu. Playwright, TypeScript và Ruff phục vụ kiểm thử và phát triển. Phiên bản đầy đủ nằm trong hai lockfile ở trên.
- **Công cụ AI.** Đội dùng OpenAI Codex để hỗ trợ thiết kế, sửa mã và kiểm thử dashboard. Khi cấu hình API key, bộ lập kế hoạch trong sản phẩm dùng Gemini hoặc DeepSeek. Chế độ mẫu xử lý câu hỏi được hỗ trợ khi nhà cung cấp trực tuyến không khả dụng.
- **Tham khảo thiết kế.** GraphAI là nguồn tham khảo cho thanh điều hướng, bảng kiểm chứng dưới đồ thị và trợ lý theo ngữ cảnh. Giao diện Fraud Copilot triển khai các mẫu này bằng thành phần, dữ liệu và cơ chế điều tra của dự án.
- **Thành phần giao diện có sẵn.** Ô nhập của trợ lý tích hợp [Lucian UX/UI Prompt #028 – Auto-growing reply box](https://lucianlabs.dev/uxui-prompt/#028), giấy phép MIT, Seokwoooo (2026). Thành phần được nối với biểu mẫu tiếng Việt và giới hạn 500 ký tự của dự án.
- **Điều hướng Lucian.** Dashboard tích hợp [#417 – Collapsible sidebar](https://lucianlabs.dev/uxui-prompt/#417) cho thanh điều hướng trái và nút thu gọn trợ lý bên phải. [#039 – Sliding pill tabs](https://lucianlabs.dev/uxui-prompt/#039) nối với bộ lọc hồ sơ và bảng kiểm chứng. Cả hai thành phần dùng giấy phép MIT, Seokwoooo (2026).
