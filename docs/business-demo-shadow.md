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

Shadow chạy cục bộ và không cấp file điểm cho API. A01–A05 nằm ngoài phạm vi của LedgerSAGE. API hiện yêu cầu file điểm phủ toàn bộ tập cảnh báo, nên không dùng báo cáo bốn hồ sơ này để bật xếp hạng chung. Cần một chế độ xếp hạng riêng cho hồ sơ đủ điều kiện hoặc một snapshot trình diễn dành riêng cho nghiệp vụ, rồi kiểm tra p95 ở môi trường triển khai. EC2 chưa được cập nhật.

[Kiểm tra lịch sử](business-demo-history.json) · [Điểm shadow từng hồ sơ](business-demo-shadow.json)
