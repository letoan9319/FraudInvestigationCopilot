# Benchmark độ trễ nhận–chuyển

## Thiết kế

- Giao thức `forwarding-queues-v1` có 1.760 hồ sơ giả lập. Train gồm 640 hồ sơ thuộc bốn họ, validation 480 hồ sơ thuộc ba họ và test 640 hồ sơ thuộc bốn họ. Mỗi họ có năm phiên và mỗi phiên có 32 hồ sơ. Họ, tài khoản và thời gian được tách giữa các tập. Các họ khác nhau về luồng giao dịch, phân bố độ trễ và tỷ lệ hoạt động kinh doanh. Các họ vẫn chia sẻ cùng bộ sinh tổng quát.
- Bộ sinh gồm giao dịch hoàn tất, thất bại, đang chờ, hoàn tiền, trả lương và ca đối chứng IP công cộng hoặc thương nhân. Mọi phương pháp nhận cùng snapshot tại `as_of`. Bộ sinh lọc cả thời điểm xảy ra và thời điểm hệ thống nhận được sự kiện.
- Độ trễ được tính cho từng tài khoản trung gian. Một giao dịch ra hợp lệ được ghép với giao dịch đến từ tài khoản gốc gần nhất xảy ra nghiêm ngặt trước nó. Bỏ hoàn tiền, giao dịch chưa hoàn tất và lần chuyển ngược về gốc khỏi đặc trưng chuyển tiếp. Đây là phép ghép để tạo đặc trưng xếp hạng hồ sơ.
- LightGBM nhận thống kê độ trễ theo toàn đồ thị và theo nhóm dùng chung thiết bị. GraphSAGE nhận đặc trưng tại từng tài khoản. Hai phương pháp đều có biến thể chỉ thêm độ trễ và biến thể thêm tỷ lệ tiền chuyển tiếp. RecipientSAGE dùng thêm phép tổng hợp riêng cho các tài khoản nhận tiền trực tiếp từ gốc.
- Chọn baseline theo PR-AUC validation. Chọn ứng viên GNN đơn hoặc trộn với mô hình bảng trên validation. Tính Precision@10 trong từng phiên rồi lấy trung bình. Dùng bootstrap ghép cặp trên 20 phiên test để tính khoảng tin cậy 95%.

## Chạy kiểm thử

```bash
uv run --project apps/api --with-requirements scripts/requirements-temporal-gnn.txt \
  python -m scripts.benchmark_forwarding_gnn --report forwarding-validation.json
uv run --project apps/api --with-requirements scripts/requirements-temporal-gnn.txt \
  python -m scripts.benchmark_forwarding_gnn --final --lock forwarding-validation.json --report forwarding-test.json
```

Chạy bước validation trước. Lệnh cuối tái lập ứng viên và baseline đã chọn rồi kiểm tra chúng khớp báo cáo khóa trước khi dựng tập test.

## Kết quả test v1

| Phương pháp | PR-AUC | Precision@10 |
| --- | ---: | ---: |
| Luật | 0,4340 | 39,0% |
| LightGBM | 0,4743 | 44,0% |
| LightGBM + độ trễ | 0,4658 | 38,0% |
| LightGBM + độ trễ và tỷ lệ số tiền | 0,4219 | 41,5% |
| Logistic + độ trễ (baseline đã khóa) | 0,4975 | 45,5% |
| GraphSAGE | 0,3933 | 39,5% |
| GraphSAGE + độ trễ | 0,4369 | 41,0% |
| GraphSAGE + độ trễ và tỷ lệ số tiền | 0,4382 | 41,5% |
| RecipientSAGE | 0,4922 | 42,5% |
| 75% RecipientSAGE + 25% LightGBM độ trễ (ứng viên đã khóa) | 0,5154 | 40,5% |

Ứng viên tăng 0,0179 PR-AUC so với logistic, với CI 95% từ −0,0354 đến +0,0639. Precision@10 giảm 5,0 điểm phần trăm, với CI 95% từ −9,0 đến −1,0 điểm. Tổng ca đối chứng lọt top 10 tăng từ 64 lên 73. Ứng viên đạt sàn bộ luật và trượt năm kiểm tra còn lại. Bốn họ test v1 được dùng để chẩn đoán vòng tiếp theo.

[Dữ liệu kết quả test v1](forwarding-gnn-benchmark.json)

## Vòng hai với logistic làm điểm neo

Thử hai seed RecipientSAGE và trung bình dự đoán của chúng. Mỗi tổ hợp dùng logistic làm điểm neo. Khi hồ sơ có giao dịch trả lương hoặc hoàn tiền đã hoàn tất trong snapshot, biến thể có giới hạn giảm mức điều chỉnh của GNN xuống một phần tư. Điều kiện dùng kênh giao dịch quan sát được, không dùng nhãn đối chứng.

Chốt cấu hình trên validation theo PR-AUC tăng ít nhất 0,02, Precision@10 và số ca đối chứng không xấu hơn logistic. Mỗi họ validation được phép giảm tối đa hai ca dương trong 50 hồ sơ top 10 của năm phiên. Trong 42 cấu hình, một cấu hình qua bước này. Nó dùng seed 712220, trọng số GNN 0,85 khi không có dấu hiệu trả lương hoặc hoàn tiền, và trọng số 0,2125 khi có. PR-AUC validation tăng 0,0227, Precision@10 giữ 44,7% và đối chứng giảm từ 43 xuống 42.

Tập test mới gồm 1.920 hồ sơ trong 60 phiên thuộc bốn họ chưa xem, độc lập với test v1 và lấy mẫu từ cùng bộ sinh tổng quát. Các ngưỡng merge giữ nguyên.

[Sàng lọc 42 cấu hình trên validation](forwarding-gnn-guarded-validation.json)
