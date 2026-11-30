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
