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

Ứng viên đủ điều kiện **review để merge phần thử nghiệm**. Snapshot demo gốc có năm hồ sơ cảnh báo chỉ với kênh `TRANSFER`. Chưa có hồ sơ cảnh báo trả lương hoặc hoàn tiền để kiểm tra chất lượng trên bản demo đang chạy. Sổ giao dịch demo dùng `POS`/`QR` cho thanh toán mua hàng, còn bộ sinh này dùng `PURCHASE`. Cần xác nhận cách ánh xạ kênh và lịch sử mà snapshot cung cấp trước khi bật xếp hạng LedgerSAGE trên EC2. Nhánh `main` và EC2 chưa cập nhật.

[Validation đã khóa](business-gnn-validation.json) · [Kết quả test](business-gnn-test.json) · [Đo staging cục bộ](business-gnn-staging.json)
