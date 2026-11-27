# Kế hoạch triển khai Fraud Investigation Copilot

**Mục tiêu của bản dự thi** là để chuyên viên mở một cảnh báo, hỏi bằng tiếng Việt, xác minh từng giao dịch trên graph, quan sát cảnh báo mới xuất hiện và tải bản nháp SAR trong một phiên ba phút. Kế hoạch này triển khai chi tiết tài liệu *momo-master-execution-plan (1).md* do đội cung cấp. Ngày làm việc dùng GMT+7. Vai trò T1/T2/T3 là phân công đề xuất để đội tự gán tên.

## Điểm xuất phát ngày 27/11

| Có thể thử bằng mã hiện tại | Phần cần hoàn thành để khóa P0 |
|---|---|
| Năm hồ sơ, 20 tài khoản, 17 giao dịch, 4 sự kiện thiết bị, 2 sự kiện IP. Bộ đối chiếu golden tách khỏi dữ liệu đầu vào. | Dataset 14 ngày khoảng 320 account, 180 device, 80 IP, 45 merchant và 3.200 giao dịch, đủ năm cụm đối chứng nghiệp vụ. |
| Bốn thao tác chạy trên cùng executor. Mô phỏng cho điểm 0 → 25 → 45. Live alert, reset và SAR dùng revision thật. | Index dữ liệu đầy đủ, đối chứng merchant/chi hộ, ngưỡng cắt tải, đo chất lượng và hoàn thiện trình bày kết quả. |
| FastAPI có hợp đồng xuất tự động, cookie ký hai giờ, chế độ mẫu và UI React/Cytoscape đã nối API. | Hai adapter AI, hiểu câu ngoài danh mục mẫu, quota, log vận hành, test timeout và thử từ hosting. |
| Dockerfile, Compose, CI và bài E2E có trong repo. | Chạy CI trên remote, smoke image trên staging, đo từ Việt Nam và sản xuất bốn hạng mục bàn giao trên cùng release. |

**Đường găng** đi từ scope và fixture ổn định → dữ liệu đầy đủ và planner thật cùng trả đúng contract → E2E staging → khóa release → hồ sơ nộp. T1 và T2 có thể bắt đầu ngay trên cùng fixture A01. T3 dùng fixture trong `packages/contracts/fixtures` để làm UI, sau đó chạy E2E qua API. Bất kỳ thay đổi nào làm ID, enum hoặc schema khác đi đều phải đến được cả ba track trong cùng vòng tích hợp.

## T1 · Dữ liệu, đồ thị và mô phỏng

| Gói việc | Kỹ thuật và thứ tự thực hiện | Đầu ra và điều kiện đóng |
|---|---|---|
| D1. Mở rộng ontology, 0,5 ngày | Bổ sung metadata account/device/IP, merchant và tài khoản settlement. Tách sự kiện dùng chung khỏi membership hồ sơ. Chốt tập account, transaction, device/IP event được đọc trong từng scope. Ràng buộc FK, ID duy nhất trên graph, amount dương, timestamp UTC. | Migration/schema mới, ví dụ một merchant và một event dùng lại ở hai góc nhìn. Test root ngoài scope trả 422, bằng chứng ngoài scope không xuất hiện. |
| D2. Generator 14 ngày, 0,5–1 ngày, sau D1 | Thêm `--seed 20261127`, dùng PRNG cục bộ; cố định anchor, phân bố giờ và số tiền theo lớp giao dịch. Dành namespace riêng cho A01–A05/live/đối chứng. Ghi manifest có seed, version, hash hàng chuẩn hóa, row counts. | Chạy hai lần cùng seed ra cùng hash. FK sạch, fixture gốc giữ nguyên ID/amount, đủ quy mô dự kiến. Chạy seed khác chỉ đổi phần nền. |
| G1. Scope và index, 0,5 ngày | Load một lần. Lưu adjacency vào/ra sắp theo `(ts,id)`, lịch sử theo account/device và tập account thuộc hồ sơ. Dùng tìm kiếm nhị phân để cắt khoảng thời gian, bổ sung delta của session khi đọc. | So đầu ra index với đường đọc trực tiếp trên năm ca. Tóm tắt A02 phải giữ đủ cả bốn cạnh **vào** root. Ghi thời gian nạp và bộ nhớ. |
| G2. Truy vết và cycle, 0,5 ngày, sau G1 | DFS theo thời gian, phân biệt các giao dịch song song bằng ID. Mở rộng cycle từ root sang các account trong scope, khử trùng theo tuple ID vòng, dùng chung một budget duyệt. Bảo toàn kết nối bằng chứng khi cắt graph. | Test 1/6/24/72 giờ, biên timestamp bằng nhau, 3/4 cạnh, hai nhánh, max hop, refund và cap. Khi vượt cap phải thấy thông báo và 100% ID kết quả phân giải được. |
| G3. Detector và đối chứng, 0,5–1 ngày | Fan-in/out dùng cửa sổ trượt và bộ đếm số peer khác nhau. Chuẩn hóa số điểm nhóm, số nguồn/đích, tổng tiền, thời gian. Quy tắc thiết bị mới cần đủ lịch sử trước đó. Chốt cách diễn giải thiết bị cửa hàng và payout theo lịch với cả đội. | Năm test dương và năm đối chứng gồm thiết bị POS chung, IP công cộng, chi hộ, refund và nhánh ngược thời gian. Với tình huống có cấu trúc giống ca dương, ghi tín hiệu quan sát được và lý do giảm ưu tiên để đội duyệt. |
| S1. Snapshot live, 0,5 ngày ghép với T2 | Bảo toàn run ID sau reload và gắn version lịch vào revision. Lô một có 1 cạnh, lô hai thêm 2 cạnh và 2 device event, lô ba thêm 2 cạnh. Một fingerprint cho mỗi `(sid, epoch, scenario)`. | Dùng đồng hồ giả tại 0/1/2,5/4 giây. Điểm 0/25/45/45, inbox có 5/5/6/6 hồ sơ, run khác phiên có ID riêng. Reset không ghi vào SQLite. |

## T2 · API, Text-to-Graph và SAR

| Gói việc | Kỹ thuật và thứ tự thực hiện | Đầu ra và điều kiện đóng |
|---|---|---|
| B1. Chốt contract, 0,25 ngày | Lấy Pydantic làm nguồn. Đổi schema, OpenAPI, kiểu TS và fixture trong cùng thay đổi. Tách schema đầu ra provider khỏi DTO API. Chốt `clarify` có gợi ý và lỗi `request_id`. | API, UI và fixture khớp kiểu. Mọi lỗi 401/403/404/409/413/422/429/503 có hành vi UI đã thống nhất. |
| B2. Adapter Gemini, 0,5 ngày | Tạo `ai/providers/gemini.py`. Interface dự kiến `plan(prompt, scope, deadline) -> PlanCandidate`. Gửi tối đa 500 ký tự, root và 15 alias có kiểm tra, bốn intent và schema rút gọn. Model ID qua env. | Mock phản hồi hợp lệ/sai schema/timeout. Gọi thử một lần từ staging sau khi đội cấp key và xác nhận model/quota. Lưu model thực dùng, latency và plan_source. |
| B3. DeepSeek và điều phối, 0,5 ngày, sau B1 | Tạo adapter JSON mode có cùng interface. Giữ một đồng hồ đơn điệu cho cả request, tối đa 4 giây Gemini, 3 giây DeepSeek và 9 giây toàn yêu cầu. Mỗi provider một lần, tối đa 2 upstream call đồng thời. | Khi 429, rỗng, lỗi JSON, hết giờ hoặc provider không khả dụng, chạy mẫu nếu ánh xạ được, còn lại trả câu làm rõ. Test ép lỗi không cần mạng. Cấm chọn root ngoài scope dù provider trả JSON đúng kiểu. |
| B4. Ngân sách và quan sát, 0,5 ngày | Đếm khoảng 5 lượt AI/phút/phiên và 150 cuộc gọi upstream/ngày toàn app. Reserve trước mỗi call, tính cả fallback thứ hai. Quick action vẫn chạy khi hết ngân sách AI. Log route, request ID, mã lỗi, model, nguồn plan, latency, token counts. | Test nhiều phiên đồng thời, ngày đổi theo timezone đã chọn và process restart. Rà log để bảo đảm prompt, cookie, key và bối cảnh hồ sơ không được ghi. Ghi rõ giới hạn bộ đếm một worker. |
| B5. Phiên và SAR, 0,5 ngày, phối hợp T1 | Chụp revision lúc nhận ask/report, kiểm scope trước đọc. Với report, tính lại bằng executor. Thêm phần số liệu, timeline có trạng thái giao dịch, ngữ cảnh IP và điểm áp dụng theo bộ lọc. Test TTL, HTTPS, đổi epoch, reload và thao tác song song hai tab. | SAR sau reset trả 409. Hai report cùng plan/revision có cùng IDs và số tiền. Bản Markdown và bản in tiếng Việt có cùng bằng chứng, nhãn chờ duyệt và các việc cần xác minh. |
| B6. Đánh giá planner, 0,5 ngày | Tạo 20 câu tiếng Việt có nhãn intent/root/window/hops/device, gồm 3 câu mơ hồ hoặc ngoài scope. Giữ bộ đánh giá ngoài dữ liệu prompt. Chạy riêng Gemini, DeepSeek và mẫu. | Mục tiêu ≥18/20 cho đúng plan hoặc làm rõ đúng. Ghi sai theo trường, latency, số lần fallback và chi phí thực đo. Slide báo kết quả theo từng provider. |

**Thứ tự xử lý một câu hỏi.** Khóa scope và revision → kiểm đầu vào → quick action đi thẳng tới validator, câu tự do tới provider → đối chiếu allowlist, alias và cửa sổ → chạy executor → trả evidence và nguồn plan. Khi thiếu thông tin định danh, hỏi lại người dùng. Nếu chỉ có một phần thời gian cho provider dự phòng, timeout nhận phần còn lại. Phần tóm tắt AI P1 chỉ nhận hàng bằng chứng đã thu gọn và chỉ mở sau khi đạt cổng P0.

## T3 · Giao diện, triển khai và bàn giao

| Gói việc | Kỹ thuật và thứ tự thực hiện | Đầu ra và điều kiện đóng |
|---|---|---|
| U1. Workspace và graph, 0,5–1 ngày | Bổ sung chọn window/hop cho trace; cập nhật Cytoscape theo ID, giữ vị trí node cũ, có zoom/fit. Liệt kê bằng chứng bằng HTML, chọn hàng và cạnh dùng chung ID. Hiện điểm toàn hồ sơ cạnh cửa sổ của truy vấn. | A01 click T102 thấy M101 → M102, 14.500.000 VND, đúng giờ. A03 chọn độc lập T301/T304. Dùng Tab chọn được bằng chứng, kiểm cả 1366×768 và 390 px. |
| U2. Trạng thái phiên, 0,5 ngày | Bổ sung trạng thái loading/empty/error/clarify/quota, phân biệt nguồn Gemini/DeepSeek/mẫu. Poll 750 ms khi run active, tối đa 8 giây, bỏ response cũ khi đổi phiên/alert. | Kiểm retry sau gián đoạn, reload giữa timeline và click lặp. Cảnh báo mới xuất hiện trong 5 giây trên staging. Chỉ reset phiên hiện tại. |
| U3. In và xuất SAR, 0,25 ngày | Trình bày timeline/bảng dấu hiệu cho A4, ẩn điều khiển khi in, tên file chứa case ID, Markdown UTF-8. | Người khác mở bản tải và PDF tiếng Việt, so mã giao dịch, số tiền và revision. |
| O1. Container và staging, 0,5 ngày | Một image đóng gói lockfile, static build, API, dataset. Đặt `COOKIE_SECURE=true`, secret ký ổn định, `PORT`, build SHA. Kiểm reverse proxy chuyển scheme/host. Theo kế hoạch gốc, Render là đích chính, Railway là phương án trước nộp. | Build từ checkout sạch, health 200, route lỗi API trả JSON, asset trả đúng MIME. Thử bằng HTTPS từ thiết bị/mạng ngoài. Chi phí và quota cần đội duyệt trước khi cấp dịch vụ. |
| O2. Đo bản release, 0,5 ngày, sau D2/B3/O1 | 30 request graph đã warm, lấy p95 và ghi vùng host; 5 phiên song song đo peak RSS. Đo workspace trên mạng Việt Nam và gọi lại sau 30 phút nhàn rỗi. | Mục tiêu workspace <3 giây, graph p95 <800 ms, RSS <350 MB trên instance 512 MB, AI trả kết quả/làm rõ trong 9 giây. Lưu điều kiện đo và mẫu thô để lập slide. |
| R1. Hồ sơ nộp, 1 ngày | Từ cùng commit, xuất PDF hướng dẫn A4 một trang có URL, ZIP mã nguồn kèm README/lockfile/generator và kê khai tài sản, slide PDF tối đa 10 trang, video MP4 dưới 3 phút. | Người khác mở link ẩn danh, giải nén ZIP và chạy lại, kiểm chữ/link/âm thanh. Ghi commit, SHA-256 từng file, giờ nộp và biên nhận. |

## Lịch tích hợp và quyết định cắt phạm vi

| Ngày | Việc ưu tiên theo track | Cổng cuối ngày |
|---|---|---|
| 27/11 | T1 duyệt fixture và hợp đồng scope. T2 chốt schema và bộ câu hỏi. T3 chạy local từ README, kiểm toolchain, lập danh sách cấu hình host. Trưởng nhóm đối chiếu trạng thái đăng ký. | Ba track cùng mở A01 và diễn giải đúng T102/D007. Đăng ký đội theo Điều 7 kết thúc 23:59:59 hôm nay. |
| 28/11 | T1 D1/D2. T2 B1/B2. T3 U1 và chuẩn bị O1. | Seed tái tạo được, schema khớp UI, A01 chạy end-to-end. Xác định được model/quota hoặc ghi rõ ai xử lý vướng mắc. |
| 29/11 | T1 G1/G2. T2 B3/B4. T3 nối UI với trạng thái planner và thử bản build staging. | Năm hồ sơ mở được; một truy vấn provider thật và một lỗi upstream cưỡng bức đi qua cùng executor. |
| 30/11 | T1 G3/S1. T2 B5. T3 U2/U3 và E2E qua HTTPS. | 20:00 khóa P0 khi hai phiên độc lập hoàn thành luồng ba phút. Nếu trễ, dồn cả đội vào thiếu sót P0. |
| 01/12 | T1 kiểm đối chứng và cap. T2 B6. T3 O2, test desktop/mobile và lỗi mạng. | 12:00 quyết định P1 nếu P0 ổn và việc thêm mất tối đa nửa ngày. 20:30 chốt RC1 với ba lượt tự thử. |
| 02/12 | T1 chốt số liệu cho slide. T2 kiểm ZIP/README và kê khai. T3 quay video, xuất PDF, thử release bằng mạng ngoài. | 20:00 có bốn hạng mục cùng phiên bản và người thứ hai đã dùng hướng dẫn. |
| 03/12 | 09:00–15:30 đối chiếu SHA, URL và quota. 16:30 duyệt bản cuối. 18:15 bắt đầu tải. | Mục tiêu nội bộ hoàn tất trước 19:00. Hạn chính thức 23:59:59. Trưởng nhóm đối chiếu biên nhận và duy trì khả năng truy cập đến hết 11/12. |

Lịch đóng đăng ký, hạn nộp và ngày Techday theo Điều 7, 10 và 14. Mốc giờ khóa P0/RC và hạn 19:00 là mốc nội bộ. Ngân sách 20 USD trong bản gốc là mức đề xuất cho cả đợt. Đội cần xác nhận giá, khả năng thanh toán và secret trước khi mua hosting hoặc gọi model tính phí. [Thể lệ MoMo Tech Contest](https://techday.momo.vn/assets/docs/the-le-cuoc-thi.pdf)

## Tiêu chí phát hành và xử lý rủi ro

- **Mất provider.** T2 ép timeout/429/JSON lỗi cho từng provider và cả hai. Ghi đúng nguồn kế hoạch. Người dùng vẫn mở bằng chứng hoặc nhận yêu cầu làm rõ trong ngân sách thời gian.
- **Dữ liệu trông giống gian lận.** T1 đưa đối chứng merchant, payout và IP công cộng vào cùng test suite. T3 hiển thị lời trình báo, dấu hiệu cấu trúc và việc cần xác minh. Khi thiếu ngữ cảnh, giữ trạng thái cần kiểm tra.
- **Kết quả cũ sau reset.** T2 kiểm report theo revision và snapshot. T3 hủy tác vụ cũ khi đổi phiên, test hai browser context và hai tab dùng chung cookie như hai tình huống riêng.
- **Môi trường nhỏ hoặc cold start.** T3 đo trên đúng gói hosting. Nếu vượt RAM/latency, giảm payload và index phần dữ liệu theo scope rồi đo lại. Dùng image đã thử ở host dự phòng nếu host chính chưa đạt trước freeze.
- **Bằng chứng và hồ sơ nộp lệch phiên bản.** T1 xác nhận golden, T2 đối chiếu asset declaration với lockfile, T3 kiểm build SHA và checksum của bốn file. Chỉ quay video và điền URL vào PDF sau khi chốt release.
- **P1/P2.** Chia sẻ hồ sơ seed và tóm tắt AI có kiểm ID chỉ xét sau cổng P0. Louvain, PageRank, shortest path, SSE và simulator nhiều kịch bản thuộc backlog sau nộp.

## Kịch bản nghiệm thu chéo

1. T3 mở cửa sổ ẩn danh, vào demo và mở A01. T2 dùng câu gợi ý truy vết V001 kèm thiết bị. T1 đối chiếu T101–T103, D007 và kiểm T104 chỉ xuất hiện ở tóm tắt.
2. Chọn T102 rồi tạo SAR. So hai đầu giao dịch, số tiền 14.500.000 VND, timestamp và ID giữa drawer, graph, Markdown và bản in. Mở A04 để kiểm vòng ba cạnh, A02 để kiểm giao dịch vào.
3. Mở phiên B ở browser context riêng. Tại A, chạy LIVE_POLICE, quan sát các lô, mở cảnh báo HIGH 45 điểm. Tại B kiểm inbox có năm hồ sơ. Reset A hai lần và thử tạo report dùng revision live cũ, kỳ vọng 409.
4. Lặp lại từ staging với một câu ngoài bốn mẫu và với provider lỗi có chủ đích. Ghi commit, dataset hash, model/source, latency, môi trường và lỗi còn mở. Chỉ báo một mục đạt sau khi người kiểm độc lập có thể lặp lại.
