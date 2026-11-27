# Kiến trúc kỹ thuật

**Phạm vi ngày 27/11/2026.** Bản local chạy một vòng điều tra bằng dữ liệu giả lập. Một `Case` chứa lời trình báo, mốc thời gian và tập sự kiện được phép đọc. Từ cùng một case, server dựng màn hình, truy vấn và bản nháp. Kiến trúc dưới đây chỉ rõ điểm thay thế khi chuyển từ fixture sang bộ dữ liệu cuộc thi.

## Luồng yêu cầu

```mermaid
flowchart LR
    UI["React và Cytoscape.js"] --> API["FastAPI và cookie phiên"]
    API --> SNAP["Snapshot seed và lô live đến hạn"]
    SQL[("SQLite chỉ đọc")] --> SNAP
    SIM["Lịch 0 / 1 / 2,5 giây"] --> SNAP
    API --> PLAN["Plan theo thao tác hoặc câu mẫu"]
    PROVIDER["P0 tiếp theo: Gemini và DeepSeek"] -.-> PLAN
    PLAN --> CHECK["Kiểm kiểu, giới hạn và tài khoản"]
    CHECK --> EX["Executor đồ thị"]
    SNAP --> EX
    EX --> VIEW["CaseView: dấu hiệu, graph, bằng chứng"]
    VIEW --> UI
    VIEW --> SAR["Bản nháp Markdown"]
    SAR --> UI
```

`POST /session` cấp phiên và trả inbox. Frontend mở A01 bằng revision từ inbox. Một câu hỏi sinh `Plan`, sau đó executor lọc dữ liệu theo `alert_id`, tài khoản gốc và `as_of`. Mỗi cạnh trên UI mang ID sự kiện trong cùng kết quả. Khi xuất SAR, trình duyệt chỉ gửi mã hồ sơ, revision và plan. Server tính lại kết quả, xếp timeline rồi trả Markdown.

## Các thành phần và ranh giới thay đổi

| Thành phần | Dữ liệu vào và ra | Quyết định đang dùng | Khi nâng lên P0 |
|---|---|---|---|
| Generator và store | JSON kịch bản → SQLite → `dict[id, Case]` | Sinh file tạm, kiểm FK, hash các hàng sắp theo ID rồi đổi tên. Manifest nằm trong DB. API dùng `mode=ro` và đóng kết nối sau khi nạp. | Thêm PRNG có seed, bảng merchant, metadata loại tài khoản và liên kết hồ sơ–thực thể. Gỡ phụ thuộc vào `alert_id` gắn trực tiếp trên mỗi event. |
| Phân tích | `Case + Plan → events, findings, truncated` | Đồ thị chuyển tiền có hướng, mỗi giao dịch là một multiedge. Lịch sử thiết bị, IP giữ ở dạng sự kiện riêng. | Lập index bất biến khi khởi động. Đo chi phí tìm scope, dựng graph và detector trước khi thêm cache. |
| Phiên và simulator | Cookie đã ký + giờ máy chủ + timeline → revision, delta, phase | `sid`, `epoch`, `started` nằm trong cookie HttpOnly. Run dẫn xuất từ sid và epoch. Mọi ID live có prefix run. | Ràng buộc thêm version dataset/timeline trong cookie, thử restart giữ secret và kiểm xung đột thao tác ở hai tab dùng chung cookie. |
| API và hợp đồng | JSON → model Pydantic → JSON | Route cùng origin dưới `/api/v1`. DTO cấm thuộc tính lạ. Frontend sinh kiểu từ OpenAPI. | Tách router khi ghép provider, bổ sung thông tin làm rõ có cấu trúc và log timing theo tầng. |
| Planner | `Ask` gồm câu hỏi hoặc quick plan → plan + nguồn | Bốn mẫu tiếng Việt có đối chiếu toàn câu, hoặc chọn intent có kiểu. Kiểm root thuộc tập tài khoản của case. Câu ngoài mẫu trả 422. | Thêm adapters Gemini/DeepSeek và điều phối timeout ở trước planner mẫu. Cùng dùng `check_scope` với report. |
| Báo cáo | `CaseView + Plan → Report` | Timeline GMT+7, tiền VND nguyên, điểm toàn hồ sơ, dấu hiệu trong phạm vi và danh sách việc cần xác minh. In và tải dùng cùng nội dung. | Bổ sung bảng SAR có định dạng in, chi tiết phân bổ điểm và đối chiếu ID tự động khi có thêm loại sự kiện. |
| Workspace | Workspace/CaseView/Report → inbox, graph, danh sách bằng chứng | Graph highlight theo ID cạnh. HTML có nút chọn bằng bàn phím. Chỉ polling khi mô phỏng chạy. | Mở bộ chọn cửa sổ/hop và nhiều câu gợi ý, rà tương phản, focus, cỡ màn hình và độ ổn định bố cục khi có delta. |
| Đóng gói và vận hành | Lockfile + source + fixtures → static bundle và image | Một process FastAPI phục vụ cùng origin. `/healthz` kiểm seed A01 và HTML build. CI có bước tái sinh contract, build web, test, build image và smoke hai endpoint trong container. | Kiểm các asset của bản build, đo bộ nhớ, triển khai staging HTTPS, kiểm billing và khóa release. |

SQLite hỗ trợ mở URI với `mode=ro`. NetworkX cho phép dùng khóa cạnh riêng cho nhiều giao dịch giữa cùng một cặp tài khoản. Hai đặc tính này giữ dữ liệu gốc bất biến và bảo toàn chứng từ, ví dụ T301 và T304 cùng đi M301 → M302. [SQLite URI](https://www.sqlite.org/uri.html) · [NetworkX MultiDiGraph](https://networkx.org/documentation/stable/reference/classes/multidigraph.html)

## Hợp đồng cho ba track

Hợp đồng chạy được lấy từ `apps/api/app/contracts.py`. Bản JSON Schema chung, OpenAPI và ví dụ A01 nằm ở `packages/contracts/`. TypeScript được sinh vào `apps/web/src/api/schema.ts`. Mỗi lần đổi trường, Track 2 xuất lại cả hai schema và fixture, Track 3 sinh kiểu mới và chạy E2E. Ví dụ tĩnh có revision `fixture-r0`. Khi gọi API, luôn lấy revision thật từ cùng phiên.

| Phương thức | Body hoặc query | Điều kiện để caller đi tiếp |
|---|---|---|
| GET `/healthz` | Không cần cookie | `ready`, `build`, `dataset_version`. 503 khi thiếu seed hoặc static build. |
| POST `/session` | `{}` | Lưu cookie do server cấp. Mở `default_alert_id` với revision trả về. |
| GET `/workspace` | Cookie phiên | Nhận alerts, phase, run ID, graph tạm và revision. Khi revision đổi, bỏ kết quả view trước. |
| GET `/alerts/{id}` | `?snapshot_revision=…` | `CaseView` mặc định lấy cả dòng vào, dòng ra và context trong cửa sổ tóm tắt. |
| POST `/investigations` | `alert_id`, revision và đúng một trong `prompt`, `quick_plan` | Trả plan đã kiểm, nguồn và view. Root ngoài phạm vi hoặc câu cần làm rõ trả 422. |
| POST `/simulations` | `{"scenario_id":"LIVE_POLICE"}` | Lặp lại với cookie của run đang có trả cùng run. Poll workspace theo lịch. |
| POST `/reset` | `{}` | Xóa run trong phiên, tăng epoch khi có run. Reset lần hai trên phiên sạch giữ revision. |
| POST `/reports` | `alert_id`, revision và plan tùy chọn | Thiếu plan dùng `case_summary`. Nếu revision đã đổi, trả 409 và client mở lại workspace. |

Các route ngoài health trong bảng dùng tiền tố `/api/v1`. POST dùng JSON có độ dài xác định, tối đa 8 KB. Phiên hết hạn trả 401, hồ sơ ngoài phiên trả 404, Origin khác trả 403. Response API phiên đặt `no-store`. Lỗi trả mã, thông điệp và `request_id`. Khi proxy TLS được bổ sung, kiểm Host và scheme quan sát bởi ứng dụng bằng yêu cầu thật từ cùng origin.

## Dữ liệu, ngữ nghĩa bằng chứng và điểm

Đơn vị thời gian của fixture là phút lệch so với `2026-11-26T14:00:00Z`. Store chuyển thành thời điểm có múi giờ. Số tiền là integer VND. Giao dịch có `from`, `to`, timestamp, amount, status và channel. Sự kiện thiết bị/IP có account, đích và thời điểm. Lời trình báo thuộc metadata của hồ sơ. Trong dataset mở rộng, merchant liên kết với tài khoản thanh toán qua khóa ngoại, còn IP công cộng chỉ bổ sung ngữ cảnh.

| Phép phân tích | Điều kiện và giới hạn | Bằng chứng quan sát được trong fixture |
|---|---|---|
| Truy vết | DFS từ root trên cạnh hoàn tất, timestamp tăng nghiêm ngặt. Tối đa 3 hop, 200 ứng viên, 12 đường. Kết quả hợp nhất theo ID. | A01 có T101 → T102 → T103. T104 xảy ra trước T101, vẫn có trong tóm tắt và bị loại khỏi đường truy vết. |
| Thiết bị chung | Nhóm event theo thiết bị, ít nhất hai account khác nhau, tối đa 24 giờ. Khi ghép vào trace chỉ xét các account đã nhận tiền trên đường. | E101 và E102 nối M102/M103 với D007, cộng 25 điểm một lần. |
| Fan-in và fan-out | Ít nhất 4 nguồn trong 30 phút hoặc 3 đích trong 15 phút. Mỗi chiều 20, tổng nhóm tối đa 25. Khi đủ cả hai, hiện 20 cho fan-in và 5 cho fan-out. | A02 có T201–T204. A03 vẫn chỉ có ba đích dù gồm bốn giao dịch. |
| Cycle | Vòng quay lại root dài 3–4 cạnh theo thời gian tăng, chỉ nhận giao dịch hoàn tất, bỏ `REFUND`. Hạn mức cycle độc lập với max hop của trace. | A04 gồm T401–T403, cộng 20. Cần mở rộng từ vòng qua root sang mọi vòng trong tiểu đồ thị hồ sơ. |
| Thiết bị mới | Có lịch sử thiết bị cũ của account, lần đầu quan sát thiết bị khác, có khoản chuyển đi trong 30 phút tiếp theo. | A05 dùng E500 làm lịch sử, E501 và T501 làm chứng cứ trực tiếp, cộng 15. I501/I502 chỉ hiện trong timeline. |

`score` là điểm ưu tiên của toàn hồ sơ trên cửa sổ chuẩn 24 giờ. `findings` thuộc truy vấn hiện tại, có thể chỉ phản ánh một phần điểm. Ngưỡng LOW dưới 25, MEDIUM từ 25, HIGH từ 45. Mỗi finding và mỗi cạnh trả về phải trỏ tới evidence trong chính response đó. View giới hạn 60 node, 120 cạnh. Khi cắt kết quả, giữ cờ `truncated`, loại finding thiếu ID và hiện thông báo. Chuyên viên xác minh nguồn tiền, chủ thiết bị và bối cảnh trước khi kết luận.

## Ba quyết định kiến trúc

**1. Một origin và bộ dữ liệu nhúng — đã áp dụng cho khung.** Đội ba người có thể chạy cả sản phẩm từ một bản build và một volume đọc cục bộ. Đổi lại, dữ liệu phải vừa RAM một worker và cần phát hành lại image khi thay seed. Neo4j/worker riêng là phương án xem lại khi có dữ liệu ngoài fixture, nhiều replica hoặc truy vấn liên hồ sơ. Track 1 đo RSS và p95 trên bộ dữ liệu đầy đủ trước khi đổi kiến trúc.

**2. Ảnh chụp dữ liệu được dẫn xuất từ phiên — đã áp dụng cho khung.** Run có ba lô đến hạn tại 0, 1 và 2,5 giây. Trình duyệt đọc mỗi 750 ms, backend xác định lô từ đồng hồ server và luôn dùng cùng bộ detector. Không cần hàng đợi hoặc scheduler. Với cookie giữ cùng trạng thái, đọc lại lần cuối cho đúng một alert. Trạng thái chỉ ghi trong cookie khiến hai tab chung cookie có thể đè thao tác Start/Reset đến đồng thời. Track 2 thử tình huống này và chốt cơ chế đồng bộ trước khi hỗ trợ nhiều tab cùng phiên. SSE chỉ đáng xem lại khi cần đẩy liên tục nhiều kịch bản.

**3. LLM chỉ lập kế hoạch — áp dụng ở hợp đồng, adapter nằm trong P0 tiếp theo.** Mô hình nhận prompt, intent cho phép và alias trong scope rồi trả JSON. Executor kiểm tra plan và tự tính tiền, mức ưu tiên, ID. So với truy vấn graph tự do, đội phải thêm intent bằng code khi mở rộng nghiệp vụ. Đổi lại, cùng một bộ fixture kiểm được cả hai provider và chế độ mẫu. Gemini hỗ trợ đầu ra theo schema. Track 2 cần kiểm tập con schema và model ID bằng tài khoản dự án trước khi tích hợp. [Gemini structured output](https://aistudio.google.com/docs/structured-output)

## Phạm vi kiểm chứng

Test backend đối chiếu năm bộ bằng chứng, trace ngược thời gian, cạnh song song, vòng hoàn tiền/không hoàn tất, bốn snapshot live, phiên độc lập, revision cũ và nội dung SAR. Hai bài Chromium đi qua ứng dụng thật ở desktop và mobile, kiểm số tiền T102, tải Markdown, chế độ in và reset. Kết quả này xác nhận đường tích hợp local với fixture nhỏ. Bộ dữ liệu 14 ngày, AI thật, hiệu năng theo percentile, bản in PDF được người đọc duyệt và staging qua mạng ngoài có cổng kiểm riêng trong kế hoạch.
