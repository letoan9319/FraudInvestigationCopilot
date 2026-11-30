# Benchmark sổ trả lương và hoàn tiền

## Cơ chế mô phỏng

Bộ sinh `business-ledger-v1` tạo sổ giao dịch riêng cho từng tổ chức. Mỗi hồ sơ bắt đầu từ lịch trả lương định kỳ hoặc các giao dịch mua hàng, sau đó phát sinh đợt chi trả. Ca dương được gán theo can thiệp vào đợt chi trả, gồm chuyển hướng người nhận, lặp khoản chi hoặc thay đổi tuyến rút tiền. Ca đối chứng có thể đổi nhân sự hoặc đơn vị xử lý, chia nhỏ khoản hoàn, giao dịch thử lại hoặc cùng dùng thiết bị tại một địa điểm. Thời gian và số tiền chồng lấn giữa hai lớp. Cơ chế này dùng lịch sử hoạt động của tổ chức và vòng đời thanh toán, khác bộ sinh chuỗi nhận–chuyển dùng ở hai vòng trước.

Mỗi phương pháp chỉ thấy giao dịch đã xảy ra và đã được ghi nhận tại `as_of`. Tên họ, mã hồ sơ, cơ chế can thiệp và nhãn đối chứng nằm ngoài đầu vào mô hình. Train có 1.280 hồ sơ thuộc năm họ, validation có 768 hồ sơ thuộc ba họ và test có 1.024 hồ sơ thuộc bốn họ khác. Tài khoản thuộc đúng một hồ sơ. Các phiên độc lập trong từng họ là đơn vị tính Precision@10 và bootstrap ghép cặp.

## Thay đổi mô hình

- Cửa sổ lịch sử 35 ngày cho thấy người nhận từng được trả lương, quy mô khoản chi và đích chuyển tiếp từng xuất hiện.
- Số tiền hoàn khả dụng được tính từ dòng tiền mua hàng quan sát được của chính người trả tiền, trừ các khoản hoàn trước đó. Đây là đặc trưng về mức độ phù hợp với sổ quan sát được. Việc thiếu giao dịch gốc có thể do thiếu dữ liệu, nên đặc trưng này không xác nhận hoàn tiền gian lận.
- GraphSAGE bổ sung ngữ cảnh đó tại từng nút. LedgerSAGE tổng hợp riêng người nhận trực tiếp và đích họ chuyển tiếp tới. Các baseline LightGBM và logistic nhận thống kê lịch sử cùng nguồn, theo từng loại nghiệp vụ. Benchmark giữ các mô hình GraphSAGE và RecipientSAGE đã có để đo đóng góp của phần mới.

Giữ các gate trong [kế hoạch nâng cấp](temporal-gnn-upgrade-plan.md). Ứng viên và baseline được chọn trên validation trước khi tạo tập test. Đầu ra mô hình là điểm ưu tiên thử nghiệm.

## Tái chạy

```bash
uv run --project apps/api --with-requirements scripts/requirements-temporal-gnn.txt \
  python -m scripts.benchmark_business_gnn --report business-validation.json
uv run --project apps/api --with-requirements scripts/requirements-temporal-gnn.txt \
  python -m scripts.benchmark_business_gnn --lock business-validation.json --report business-test.json
```

## Kết quả trên tập test đã khóa

Tập test gồm 1.024 hồ sơ, 258 ca dương và 32 phiên thuộc bốn họ. Baseline khóa theo validation là LightGBM có lịch sử. Cấu hình ứng viên khóa trước test dùng 80% điểm LedgerSAGE và 20% điểm LightGBM có lịch sử.

| Phương pháp | PR-AUC | Precision@10 | Trả lương đối chứng trong top 10 | Hoàn tiền đối chứng trong top 10 |
| --- | ---: | ---: | ---: | ---: |
| Luật | 0,4127 | 44,1% | 70 | 109 |
| GraphSAGE cũ | 0,5074 | 51,9% | 75 | 79 |
| RecipientSAGE | 0,5289 | 54,1% | 78 | 69 |
| Logistic có lịch sử | 0,6831 | 57,5% | 57 | 79 |
| LightGBM có lịch sử | 0,6962 | 56,6% | 58 | 81 |
| GraphSAGE có lịch sử | 0,6746 | 55,6% | 78 | 64 |
| LedgerSAGE | 0,7459 | 58,1% | 63 | 71 |
| Tổ hợp đã khóa | 0,7589 | 60,6% | 55 | 71 |

Tổ hợp đạt **6/6 gate offline**. Mức tăng PR-AUC là 0,0627, CI 95% [0,0254; 0,1011]. Precision@10 tăng 4,1 điểm phần trăm, CI 95% [0,6; 7,8] điểm. Số hồ sơ dương trong top 10 tăng từ 181 lên 194. Tổng ca đối chứng giảm từ 139 xuống 126. PR-AUC tăng từ 0,7345 lên 0,7922 ở cohort trả lương và từ 0,6668 lên 0,7289 ở cohort hoàn tiền.

## Shadow trên Neo4j cục bộ

Snapshot cô lập dùng fixture demo với hai hồ sơ mô phỏng bổ sung, một về trả lương và một về hoàn tiền. Qua HTTP cục bộ, 500 yêu cầu `/api/v1/workspace` mỗi chế độ sau warmup, luân phiên chế độ theo lượt, p95 là 3,91 ms với luật và 4,00 ms khi có điểm shadow, tăng 2,3% trong ngân sách 10%. API kiểm tra điểm thiếu, điểm lệch snapshot và điểm hợp lệ. A01 vẫn truy vết T101–T103 và loại T104 khỏi đường tiền. C04 vẫn 0 điểm luật.

57 kiểm thử backend với Neo4j cô lập, 9 kiểm thử mô hình và 3 kiểm thử giao diện Chromium đã qua. Kiểm thử giao diện bao gồm mở bằng chứng trong cuộc hội thoại A01. Kết quả vận hành ghi cho staging cục bộ. Chưa có phép đo EC2.

Ứng viên đạt ngưỡng để đưa phần thử nghiệm vào `main`. Quyết định bật xếp hạng trên EC2 phụ thuộc vào dữ liệu đầu vào của snapshot triển khai.

[Validation đã khóa](business-gnn-validation.json) · [Kết quả test](business-gnn-test.json) · [Đo staging cục bộ](business-gnn-staging.json)

## Kiểm tra nguồn lịch sử trước khi bật demo

- Chạy công cụ chỉ đọc `uv run --project apps/api --frozen python -m scripts.audit_business_history` với các biến kết nối Neo4j có sẵn. Công cụ so nguồn mà API sử dụng với giao dịch nền có cùng tài khoản gốc và đúng cửa sổ lịch sử. Số lượng giao dịch nền ở đây là số liệu về nguồn, chưa phải đặc trưng đường chạy xếp hạng.
- Neo4j cô lập nạp fixture `fixture-v1-68b6616ebf8f` có 3.200 giao dịch. Trong 3.166 giao dịch nền có 866 giao dịch mua và 133 giao dịch trả lương đã hoàn tất. Giao dịch trải từ 12 đến 26/11/2026. Loader hiện đưa các giao dịch có mã hồ sơ vào dữ liệu điều tra. Cả năm hồ sơ cảnh báo đều không có đợt trả lương hoặc hoàn tiền từ tài khoản gốc, cũng không có lịch sử mua/trả lương cùng gốc trong dữ liệu hồ sơ hoặc nguồn nền được kiểm. Không giao dịch nào có `recorded_at`; cần thời điểm ghi nhận hoặc snapshot đã khóa tại lúc chấm để tái tạo dữ liệu nhìn thấy ở `as_of`.
- Bước tạo đặc trưng xử lý `POS`, `QR` và `PURCHASE` như giao dịch mua khi giao dịch đã hoàn tất, đi từ đúng người trả tiền vào tài khoản bên hoàn tiền và xảy ra trước khoản hoàn. Giữ nguyên nhãn giao dịch trong Neo4j, API và bằng chứng. Giao dịch thất bại, chuyển ngược hướng, settlement và khoản mua cùng thời điểm đều bị loại khỏi ngân sách hoàn. Thay 14.321 nhãn `PURCHASE` bằng `POS`/`QR` trên 1.024 hồ sơ test giữ nguyên đầu vào của LedgerSAGE và LightGBM.
- Điều kiện còn thiếu để bật demo là snapshot có ca cảnh báo đúng nghiệp vụ và lịch sử liên kết được với bên trả lương, bên hoàn tiền và người nhận, kèm khả năng xác định giao dịch nào đã được ghi nhận lúc chấm. Khi có snapshot đó, chạy lại shadow trên môi trường triển khai và kiểm tra p95 theo ngưỡng hiện tại. Kết quả kiểm nguồn được đo trên fixture nhập vào Neo4j cục bộ.

[Kết quả kiểm nguồn lịch sử Neo4j](business-gnn-history-audit.json)
