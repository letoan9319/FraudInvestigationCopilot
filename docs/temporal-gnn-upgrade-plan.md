# Kế hoạch nâng cấp GNN xếp hạng hồ sơ MoMo

## Quyết định hiện tại

Tiếp tục trên `exp/temporal-edge-gnn`. Dùng bộ luật làm mốc xếp hạng EC2 trong khi thử nghiệm. Mục tiêu của GNN là đưa thêm hồ sơ đáng kiểm tra vào danh sách ưu tiên mà vẫn bảo toàn hành vi truy vết và chấm điểm theo luật.

## Chẩn đoán từ benchmark

| So sánh trung bình ba seed | PR-AUC | Precision@10 |
| --- | ---: | ---: |
| Bộ luật | 0,6896 | 73,3% |
| LightGBM | 0,5776 | 63,3% |
| GraphSAGE | 0,6664 | 73,3% |
| GNN mới đủ thuộc tính cạnh | 0,6028 | 63,3% |
| Cùng GNN mới, che thuộc tính cạnh | 0,6510 | 70,0% |

- **Dữ liệu chưa đại diện cho thuộc tính mới.** Ở seed gốc, cả 3.653 cạnh giao dịch trong đồ thị con đều là `COMPLETED/TRANSFER`. Độ trễ chuyển tiếp chính cố định theo họ, lần lượt 8, 24, 15 phút ở train, 37 phút ở validation và 19 phút ở test, giống nhau giữa hai lớp trong mỗi họ. Trong khi đó, bộ sinh tạo khác biệt nhãn rõ hơn qua xác suất gom tiền, chia sẻ thiết bị và vòng tiền. Đặc trưng thời gian có thể phản ánh mẫu sinh dữ liệu và chênh lệch giữa họ.
- **Hai GNN đổi nhiều thành phần cùng lúc.** Bản mới tăng từ 15.961 lên 18.505 tham số, đổi phép tổng hợp, bỏ pooling các tài khoản và thêm đặc trưng hồ sơ ở đầu ra. So sánh bản đủ cạnh với bản che cạnh cô lập giá trị của nhóm thuộc tính trên kiến trúc mới. Chênh lệch giữa GraphSAGE và bản che cạnh vẫn cần thí nghiệm riêng để xác định thành phần gây mất điểm.
- **Độ tuổi cạnh chưa trực tiếp biểu diễn quan hệ thời gian trong chuỗi.** Mô hình hiện thấy khoảng cách từ từng sự kiện đến `as_of` và tổng hợp hàng xóm bằng trung bình. Nó phải tự học việc ghép một giao dịch vào với giao dịch ra ở cùng tài khoản và so sánh thứ tự. Đây là giả thuyết kiến trúc cần kiểm tra qua đặc trưng ghép giao dịch hợp lệ.
- **Ba seed chỉ đo độ nhạy với lấy mẫu.** Mỗi lượt chỉ có 20 ca dương trong 60 ca test từ cùng một họ. Một hồ sơ làm Precision@10 đổi 10 điểm phần trăm ở một lượt. Cần thêm nhóm độc lập trước khi dùng kết quả làm điều kiện phát hành.

### Chạy thử cô lập thuộc tính

Chạy lại seed `20261130` với cùng dữ liệu, cấu hình huấn luyện và quy tắc chọn checkpoint theo PR-AUC validation. Ở các biến thể cùng kiến trúc, các cột bị che được đặt về 0 ở cả train, validation và test. Hàng cuối ghép thêm trung bình embedding các tài khoản vào đầu ra.

| Biến thể GNN mới | PR-AUC validation | PR-AUC test | Đúng trong top 10 |
| --- | ---: | ---: | ---: |
| Che toàn bộ thuộc tính cạnh | 0,6921 | 0,5851 | 6 |
| Chỉ dùng thời gian cạnh | 0,6830 | 0,5705 | 6 |
| Chỉ dùng số tiền cạnh | 0,6814 | 0,5720 | 6 |
| Dùng thời gian và số tiền | 0,6799 | 0,5730 | 6 |
| Đủ thuộc tính cạnh | 0,6895 | 0,5840 | 6 |
| Đủ thuộc tính cạnh và pooling tài khoản | 0,6610 | 0,5946 | 6 |

Pooling cải thiện test ở lượt này nhưng giảm validation. Đây là kết quả chẩn đoán trên tập test đã xem, nên dùng để đặt giả thuyết cho lần thử kế tiếp.

## Các vòng nâng cấp

| Vòng | Việc thực hiện | Điều kiện đi tiếp |
| --- | --- | --- |
| 1. Dữ liệu và cách chia | Giữ benchmark cũ để hồi quy. Xây benchmark mới có các họ sinh theo cơ chế khác nhau và ca đối chứng tương tự về cấu trúc. Thêm giao dịch thất bại, hoàn tiền, trả lương, IP công cộng, chuyển tiếp hợp lệ và sai thứ tự, với độ trễ và số tiền chồng lấn giữa hai lớp. Tách train/validation/test theo thời gian và cụm, giữ riêng các họ test chưa xem. Chốt nhãn độc lập với luật. | Bộ test có nhiều cụm và họ độc lập. Dữ liệu giả lập và dữ liệu điều tra có nhãn, nếu có, được báo cáo riêng. |
| 2. Chốt baseline | Chạy luật, logistic, LightGBM và GraphSAGE trên cùng hồ sơ. Với bảng đặc trưng, thêm fan-in/fan-out, số đối tác, thời gian nhận–chuyển, tỷ lệ chuyển tiếp và độ phổ biến của thiết bị/IP. Khóa pipeline và quy tắc chọn model trước khi chạy test cuối. | Có baseline mạnh được tái lập. Mỗi biến thể dùng cùng snapshot và cùng quy tắc cắt thời gian. |
| 3. Kiểm chứng kiến trúc | Bắt đầu từ GraphSAGE gốc. Lần lượt thử cổng trọng số cạnh trên các quan hệ chuyển tiền, thời gian tương đối giữa hai giao dịch, số tiền hoặc tỷ lệ chuyển tiếp, rồi trạng thái/kênh. Giữ readout và kích thước gần nhau khi so sánh. Dùng mô hình chỉ có đặc trưng bảng và bản xáo thời gian trong từng họ làm đối chứng. | Chỉ giữ thành phần có lợi lặp lại trên nhiều tập validation độc lập. Thử ensemble với LightGBM khi GNN bổ sung tín hiệu trên validation. |
| 4. Chạy test đã khóa và staging | Chọn một ứng viên. Chấm test cuối một lần, rồi chạy shadow trên luồng Neo4j của staging để so sánh thứ hạng và quan sát ca đối chứng. Ghi phiên bản mô hình, đặc trưng, snapshot và mã sự kiện. Khi điểm thiếu hoặc lệch snapshot, xác nhận API tự quay về luật. | Đạt toàn bộ ngưỡng bên dưới trước khi mở PR vào `main`. Việc bật xếp hạng trên EC2 diễn ra sau khi kiểm tra staging. |

Khi dựng đồ thị tại `as_of`, dùng thời điểm sự kiện và thời điểm ghi nhận nếu nguồn có cả hai. Nếu dữ liệu mô phỏng chưa có thời điểm ghi nhận, ghi rõ benchmark chỉ kiểm soát thời điểm sự kiện. Nhãn tương lai dùng để chấm kết quả phải nằm ngoài tập đặc trưng. Mã hồ sơ, mã họ và mô tả được tạo từ nhãn cũng nằm ngoài tập đặc trưng.

## Ngưỡng mở PR vào main

Chốt ngưỡng dưới đây trước khi mở test mới. Đây là ngưỡng đề xuất cho vòng tiếp theo.

- **PR-AUC** tăng ít nhất 0,02 so với baseline mạnh nhất, chọn trên validation. Cận dưới khoảng tin cậy 95% của chênh lệch phải lớn hơn 0, dùng bootstrap ghép cặp theo cụm hoặc theo họ. Kết quả PR-AUC và Precision@10 cũng phải ít nhất bằng bộ luật đang phục vụ demo. Nếu số nhóm độc lập quá ít để ước lượng ổn định, bổ sung dữ liệu trước khi quyết định.
- **Precision@10** trung bình theo phiên xếp hàng ít nhất bằng baseline. Cận dưới của chênh lệch đạt biên không thua kém −5 điểm phần trăm. Báo cáo riêng kết quả theo từng họ và số ca đối chứng lọt top 10, gồm IP công cộng, hoàn tiền và trả lương. Số ca đối chứng lọt top 10 không tăng so với baseline.
- **Hồi quy và an toàn vận hành.** A01 vẫn loại T104 khỏi đường tiền, C04 vẫn 0 điểm luật, mã bằng chứng vẫn mở và tô sáng đúng. Xác minh thiếu hoặc sai phiên bản điểm thì xếp theo luật. Đo p95 đầu cuối ở cùng tải staging, với ngân sách đề xuất tối đa 10% chậm hơn mốc hiện hành.

Nếu GNN trượt ngưỡng, giữ mô hình thắng benchmark và dùng lỗi theo từng nhóm để chọn giả thuyết kế tiếp. Việc sửa mô hình sau khi xem test cần một tập test mới được khóa. Kết quả chỉ dựa trên dữ liệu mô phỏng đủ để đánh giá chế độ demo có nhãn thử nghiệm. Dùng ngoài demo cần kiểm định riêng bằng dữ liệu có nhãn đại diện.

[Benchmark MoMo theo từng seed](temporal-gnn-benchmark.json) · [Temporal Graph Benchmark](https://papers.nips.cc/paper_files/paper/2023/hash/066b98e63313162f6562b35962671288-Abstract-Datasets_and_Benchmarks.html)
