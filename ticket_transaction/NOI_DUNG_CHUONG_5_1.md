# 5.1.2. Kết quả xây dựng mô-đun giao dịch vé
Đỗ Minh Hoàng · Nhóm PSE.G104 · Ngày 02/12/2026

Mô-đun xử lý chọn và giữ 1–8 ghế cho cùng một suất, xác nhận thanh toán mô phỏng và phát hành vé theo FR-07 đến FR-12. Đơn giữ cả bộ ghế trong một giao dịch SQLite. Hạn giữ là 300 giây ở quầy và 600 giây trên kênh trực tuyến.

## Kết quả sau rà soát TR-TICKET-01
TICKET-01. Bản b513155 có thể phát vé mới cho suất đã hủy khi xác nhận trực tuyến đến muộn. Bản sửa đọc lại trạng thái suất trong giao dịch ghi. Thử với đơn hai ghế, suất đã hủy và xác nhận đến đúng giây 600 cho kết quả REFUND_REQUIRED, số vé phát thêm bằng 0. Cùng mốc đó, suất đang bán còn đủ ghế phát hai vé. Khi mất một ghế, cả đơn chuyển sang cần hoàn tiền.

TICKET-02. API lấy tài khoản từ phiên đã xác thực và đóng dấu thời điểm tiếp nhận tại máy chủ. Các ca thiếu phiên trả 401, sai quyền trả 403 và dữ liệu nghiệp vụ giữ nguyên. Đã kiểm riêng xác nhận trực tuyến ở giây 599 và giây 600.

TICKET-03. Mã giao dịch đã xử lý chỉ được dùng lại cho đúng đơn. Gửi lại trả kết quả cũ, giữ nguyên số vé và khoản thu. Dùng mã cho đơn khác trả 409 và dữ liệu cả hai đơn giữ nguyên.

TICKET-04. Tại giây 300 ở quầy, hệ thống giải phóng cả đơn, trả REJECTED_EXPIRED và ghi nhận số tiền bằng 0. Gửi lại cùng mã nhận cùng kết quả.

TICKET-05. Phản hồi giữ ghế có mã đơn, thời điểm giữ và hạn giữ. Sơ đồ ghế hiển thị hạn của ghế đang giữ. Thanh toán bị từ chối trong hạn trả DECLINED cùng hạn ban đầu và thời gian còn lại.

## Bàn giao và xác nhận
12/12 ca kiểm thử mô-đun đạt trên SQLite theo schema của Minh. Phúc đối chiếu điểm nối xác thực, giờ máy chủ và mã quầy hết hạn trên bản tích hợp. Tiến kiểm thử bản ghép. Minh ghi kết luận rà soát sau khi đối chiếu commit.

