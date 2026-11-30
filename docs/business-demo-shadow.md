# Snapshot demo trả lương và hoàn tiền

`business-demo-v1-69e9394e28df` là dữ liệu mô phỏng riêng cho LedgerSAGE với `as_of` lúc `2026-11-26T14:00:00Z`. Snapshot demo gốc vẫn là bản mặc định. Bản mới có 7 hồ sơ cảnh báo, 7 hồ sơ đối chứng và 3.237 giao dịch.

| Hồ sơ | Vai trò | Dữ liệu để đối chiếu |
| --- | --- | --- |
| B01 | Cảnh báo trả lương | Hai kỳ trước, tài khoản nhận lương mới và các khoản chuyển tiếp về một đích |
| B02 | Cảnh báo hoàn tiền | Mua hàng qua POS/QR, nhiều khoản hoàn và người nhận mới không có giao dịch mua đã ghi nhận |
| BC01 | Đối chứng trả lương | Người nhận và tuyến chuyển tiền lặp lại giữa các kỳ |
| BC02 | Đối chứng hoàn tiền | Hoàn từng phần vào đúng khách, tổng tiền hoàn nằm trong giao dịch mua quan sát được |

Neo4j lưu thời điểm sự kiện và thuộc tính `recorded_at`. Khi dựng hồ sơ, Neo4j và SQLite chỉ đưa sự kiện vào nếu cả hai thời điểm đều không muộn hơn `as_of`. Các hàng kế thừa có độ trễ ghi nhận mô phỏng bằng 0. Hàng bổ sung có độ trễ được khai báo. Năm sự kiện kiểm thử đến muộn hoặc xảy ra sau `as_of` vẫn tồn tại trong sổ và nằm ngoài dữ liệu hồ sơ dùng để tính điểm.

Shadow dùng ứng viên đã khóa trong benchmark, chỉ chấm hồ sơ có khoản chi hiện tại liên kết được với lịch sử của bên chi và đúng đối tác. Điểm ghi vào báo cáo kiểm thử riêng. API vẫn xếp theo luật.

## Tái chạy trên Neo4j cô lập

```bash
uv run --project apps/api --frozen python -m scripts.seed_business_demo
uv run --project apps/api --frozen python -m scripts.load_neo4j --dataset data/demo-business.sqlite
uv run --project apps/api --frozen python -m scripts.audit_business_history
uv run --project apps/api --with-requirements scripts/requirements-temporal-gnn.txt \
  python -m scripts.benchmark_business_gnn --lock docs/business-gnn-validation.json \
  --report business-recheck.json --shadow-report business-shadow.json
```

Bước import cập nhật con trỏ snapshot của Neo4j đang kết nối. Dùng biến kết nối của staging cô lập cho quy trình trên.

## Kết quả

| Hồ sơ | Điểm luật | Điểm shadow |
| --- | ---: | ---: |
| B01 | 25 | 0,935147 |
| B02 | 20 | 0,332990 |
| BC01 | 0 | 0,026641 |
| BC02 | 0 | 0,007741 |

Điểm shadow phục vụ xếp hạng. B01 có 3 khoản lương hiện tại và 4 khoản lịch sử. Hai khoản hiện tại liên kết được với đúng người từng nhận lương. B02 có 4 khoản hoàn hiện tại và 3 giao dịch mua trước đó. Ba khoản hoàn liên kết được với đúng người từng thanh toán, còn giao dịch mua của người nhận mới đến sau `as_of`. Hai cảnh báo đứng trên cả hai ca đối chứng trong lần thử này.

Lần chạy tái lập chính xác benchmark đã khóa trên 1.024 hồ sơ và qua 6/6 ngưỡng offline. SQLite và Neo4j trả về cùng tập sự kiện. Đã qua 58 kiểm thử backend với Neo4j, 3 kiểm thử Chromium và kiểm tra API trên snapshot mới. A01 vẫn loại T104 khỏi đường tiền và C04 vẫn có 0 điểm luật.

Shadow chạy cục bộ và không cấp file điểm cho API. A01–A05 nằm ngoài phạm vi của LedgerSAGE. Chế độ staging bên dưới chỉ cấp điểm B01 và B02 cho dashboard. EC2 chưa được cập nhật.

[Kiểm tra lịch sử](business-demo-history.json) · [Điểm shadow từng hồ sơ](business-demo-shadow.json)

## Chế độ xếp hạng theo phạm vi

Dashboard mở mặc định ở chế độ theo luật. Khi chọn LedgerSAGE, nhóm đủ điều kiện được xếp theo điểm mô hình. Các cảnh báo còn lại giữ thứ tự theo luật. Tab đối chứng vẫn giữ danh sách đối chứng.

API chỉ cấp chế độ này khi snapshot có thời điểm ghi nhận và file điểm khớp phiên bản cũng như toàn bộ tập cảnh báo đủ điều kiện. Hồ sơ đủ điều kiện có khoản chi trả hoàn tất trong 24 giờ và lịch sử liên kết cùng đối tác trong phần trước đó của cửa sổ 35 ngày. File thiếu điểm, thừa hồ sơ ngoài phạm vi hoặc lệch phiên bản đưa dashboard về chế độ luật. File GNN cũ vẫn dùng phạm vi toàn bộ cảnh báo.

Tạo file điểm riêng từ báo cáo shadow sau khi nạp đúng snapshot vào Neo4j staging. Chạy API staging với `GRAPH_BACKEND=neo4j` và `GNN_SCORES_PATH` trỏ tới file vừa xuất. Môi trường theo luật chỉ cần cùng kết nối Neo4j và bỏ biến `GNN_SCORES_PATH`.

```bash
uv run --project apps/api --frozen python -m scripts.export_business_ranking \
  --shadow-report docs/business-demo-shadow.json --out /tmp/ledgersage-scores.json
```

### Kết quả staging cục bộ

Snapshot `business-demo-v1-69e9394e28df` chỉ cấp điểm LedgerSAGE cho B01 và B02, lần lượt 0,935147 và 0,332990. A01–A05 giữ đúng thứ tự theo luật khi bật chế độ riêng. Đối chứng giữ tab riêng. Chromium đã kiểm tra hai nhóm trên desktop và mobile, chuyển về chế độ luật và mở được B02. Kiểm thử API xác nhận snapshot sai phiên bản tự quay về luật, A01 vẫn loại T104 khỏi đường tiền và C04 vẫn có 0 điểm luật.

Đo HTTP `GET /api/v1/workspace` trên hai tiến trình API cùng đọc Neo4j cô lập, luân phiên thứ tự gọi trong ba lượt. Mỗi lượt đo 500 yêu cầu mỗi chế độ sau 50 yêu cầu làm nóng. Trung vị của ba p95 là **4,24 ms** theo luật và **4,28 ms** khi API cấp điểm LedgerSAGE, tăng **1,16%** so với ngân sách 10%. Đây là độ trễ trả điểm đã tính sẵn trên staging cục bộ. Kết quả chưa bao gồm đường truyền hoặc tải trên EC2.

[Kết quả đo p95 và kiểm thử phạm vi](business-demo-scoped-staging.json)

## Đo trên EC2 trước khi bật cho người dùng

Chạy các lệnh sau từ checkout đã merge trên EC2, với tài khoản có quyền dùng Docker. Compose staging dùng mạng nội bộ và volume riêng. Hai API dùng cùng snapshot và cùng image. Chỉ API `scoped` đọc file điểm thử nghiệm. Phép đo đi qua HTTP nội bộ trên máy EC2 để so overhead của hai chế độ, ngoài đường truyền Internet và Caddy.

```bash
(
set -o pipefail
project="momo-ledgersage-check-$(date +%s)-$$"
export MOMO_LEDGERSAGE_STAGING_PASSWORD="$(openssl rand -hex 16)"
stage=(docker compose -p "$project" -f compose.ledgersage-staging.yaml --profile benchmark)
trap '"${stage[@]}" down --volumes >&2' EXIT
"${stage[@]}" build graph-import &&
  "${stage[@]}" up -d --wait --wait-timeout 180 rules scoped &&
  "${stage[@]}" run --rm --no-deps -T benchmark | tee "ledgersage-$project.json"
)
```

Công cụ xác nhận điểm chỉ có B01/B02, thứ tự luật của A01–A05 giữ nguyên, A01 vẫn truy vết T101–T103 và C04 vẫn 0 điểm. Báo cáo trả p95 ba lượt và chênh lệch. Mã thoát 2 nghĩa là vượt ngân sách 10%. Chỉ xem xét bật chế độ người dùng sau khi đã đọc kết quả EC2.
