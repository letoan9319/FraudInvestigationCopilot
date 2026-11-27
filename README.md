# Fraud Investigation Copilot

Bàn làm việc tiếng Việt cho chuyên viên điều tra gian lận. Bản khung local mở năm hồ sơ giả lập, truy vết dòng tiền, đối chiếu thiết bị, xem bằng chứng, chạy một mô phỏng riêng cho từng phiên và xuất bản nháp SAR. Điểm 0–100 dùng để ưu tiên hồ sơ cần xác minh.

**Bắt đầu với đội dự án:** [Kế hoạch chi tiết theo thành phần và ngày](docs/implementation-plan.md) · [Kiến trúc, API và quy tắc tính điểm](docs/architecture.md).

## Chạy bản local

Cần `uv`, Node.js 24 và npm. Chạy từ thư mục gốc. Lệnh đầu cài Python 3.12 và các phụ thuộc theo lockfile nếu máy còn thiếu. Không cần key AI cho bản khung.

```powershell
uv sync --project apps/api --frozen --python 3.12
uv run --project apps/api --frozen python -m scripts.seed_demo
npm --prefix apps/web ci
npm --prefix apps/web run build
uv run --project apps/api --frozen uvicorn apps.api.app.main:app --port 8080
```

Mở [ứng dụng local](http://127.0.0.1:8080), bấm **Vào bản demo**. [OpenAPI tương tác](http://127.0.0.1:8080/docs) và [readiness](http://127.0.0.1:8080/healthz) chạy trên cùng cổng. Khi sửa frontend, giữ API ở cổng 8080, chạy thêm `npm --prefix apps/web run dev` và dùng URL Vite in ra. Bản frontend đóng gói cần build lại sau khi sửa.

Nếu dùng Docker Desktop với Linux containers, chạy hai lệnh sau từ thư mục gốc. Bước build tạo dataset trong image.

```powershell
Copy-Item .env.example .env
docker compose up --build
```

Compose đọc `.env`. Khi chạy trực tiếp, đặt biến trong môi trường shell nếu cần. `COOKIE_SECURE=false` dùng cho HTTP local. Với HTTPS, đặt `COOKIE_SECURE=true` và `SESSION_SECRET` ngẫu nhiên, ổn định qua restart. `BUILD_ID` gắn revision build vào health. `PORT` đặt cổng cho container. Secret trống ở local khiến phiên cũ hết hiệu lực sau khi khởi động lại.

## Thử trong ba phút

1. Mở **A01**, bấm **Dùng câu hỏi gợi ý** rồi **Phân tích**. Đường tiền là V001 → M101 → M102 → M103. Hai sự kiện E101/E102 chỉ về D007.
2. Chọn **T102** trong danh sách bằng chứng hoặc trên graph. Chi tiết hiện M101 → M102 và **14.500.000 VND**. Tạo bản nháp SAR để tải Markdown hoặc in/lưu PDF.
3. Bấm **Chạy mô phỏng**. Ba lô đến ở giây 0, 1 và 2,5. Khi điểm đạt **45**, inbox có hồ sơ thứ sáu. **Đặt lại demo** đưa phiên về năm hồ sơ. Dùng hai browser context riêng để kiểm tính độc lập.
4. Mở **A02** để xem bốn nguồn tiền vào, **A03** để so hai giao dịch cùng cặp tài khoản, **A04** để kiểm vòng chuyển tiền và **A05** để đối chiếu thiết bị mới với IP công cộng.

Planner hiện hỗ trợ bốn thao tác trực tiếp và bốn mẫu câu đầy đủ trong `planner.py`. Nhãn **Chế độ mẫu** hiển thị trên UI. Hỗ trợ câu tiếng Việt tự do qua Gemini/DeepSeek, bộ dữ liệu nền khoảng 3.200 giao dịch, đo hiệu năng staging và hồ sơ nộp được phân công trong kế hoạch P0.

## Bản đồ mã nguồn

| Đường dẫn | Trách nhiệm |
|---|---|
| [Dữ liệu và golden cases](data/) | SQL, fixture năm hồ sơ, timeline live, ID và điểm kỳ vọng dùng riêng trong test. |
| [Generator](scripts/seed_demo.py) | Sinh SQLite và manifest có hash nội dung. File SQLite build local nằm trong gitignore. |
| [Graph](apps/api/app/graph/) | Load chỉ đọc, phân tích theo thời gian, chấm điểm và ánh xạ bằng chứng. |
| [Phiên và simulator](apps/api/app/demo/) | Khôi phục timeline từ cookie đã ký và giờ server. |
| [Planner](apps/api/app/ai/) / [SAR](apps/api/app/reports/) | Chuẩn hóa thao tác và dựng báo cáo từ cùng kết quả. |
| [FastAPI](apps/api/app/main.py) / [DTO](apps/api/app/contracts.py) | Routing, cookie, request ID, validate và quản lý revision. |
| [Hợp đồng dùng chung](packages/contracts/) | OpenAPI, JSON Schema và một CaseView A01 do backend sinh. |
| [Frontend](apps/web/src/features/) | Inbox, graph, trợ lý, chi tiết bằng chứng, bản in và tải báo cáo. |
| [CI](.github/workflows/ci.yml) | Kiểm backend, phát hiện lệch contract, build web, E2E và build image. |

## Kiểm tra và cập nhật hợp đồng

Chạy sau các bước cài đặt, sinh seed và build web. Playwright tự mở một API ở cổng 18080 và đóng khi xong.

```powershell
uv run --project apps/api --frozen ruff check apps/api scripts
uv run --project apps/api --frozen pytest apps/api/tests -q
Push-Location apps/web
npx playwright install chromium --only-shell
npm run e2e
Pop-Location
```

Khi thay DTO hoặc fixture, sinh lại các file dùng chung rồi build frontend.

```powershell
uv run --project apps/api --frozen python -m scripts.export_contracts
npm --prefix apps/web run contracts
npm --prefix apps/web run build
```

Seed tích hợp có 5 hồ sơ, 17 giao dịch và 6 sự kiện thiết bị/IP. Hai lần build cùng input cho cùng hash hàng, in trong manifest của generator. Golden test so ID giao dịch, mức điểm, quan hệ giữa finding/edge/evidence. E2E chạy Chromium qua API thật, gồm luồng A01 → tải SAR và live → reset trên màn hình 390 px.

## Nguồn dữ liệu và công cụ

Dữ liệu do dự án tạo từ kịch bản giả lập, dùng mã nội bộ cho account, device và IP. Tên hồ sơ mô tả lời trình báo giả lập. Source của repo theo [giấy phép MIT](LICENSE). Phụ thuộc trực tiếp và phiên bản đã khóa nằm trong [uv.lock](apps/api/uv.lock) và [package-lock.json](apps/web/package-lock.json). Giao diện đóng gói Playfair Display và Source Sans 3 qua Fontsource, kèm [giấy phép phông chữ](apps/web/public/licenses/). Codex hỗ trợ dựng khung và tài liệu kỹ thuật. Trước khi đóng gói bài dự thi, T2 hoàn tất bảng kê giấy phép, nguồn tài sản, model thực dùng và phần đội tự triển khai theo kế hoạch bàn giao.
