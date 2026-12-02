# 5.1. Kết quả xây dựng mô-đun giao dịch vé

Mô-đun giao dịch vé được xây dựng bằng Python, Flask và SQLite, dựa trên kiến trúc phân lớp và lược đồ dữ liệu tại Chương 4. Mô-đun xử lý các yêu cầu FR-07 đến FR-12, gồm chọn ghế, giữ ghế tạm thời, chống trùng ghế, giải phóng ghế hết hạn, thanh toán mô phỏng và phát hành vé.

Khi khách hàng chọn ghế, hệ thống chỉ chấp nhận từ 1 đến 8 ghế trong cùng một suất chiếu. Dịch vụ mở một giao dịch SQLite `BEGIN IMMEDIATE`, kiểm tra lại trạng thái tất cả ghế, sau đó mới tạo đơn, các dòng đơn và bản ghi giữ ghế. Nếu bất kỳ ghế nào đang được giữ hoặc đã bán thì toàn bộ giao dịch bị hoàn tác; hệ thống không giữ một phần đơn.

Thời hạn giữ ghế được tính thống nhất theo kênh bán: 300 giây tại quầy và 600 giây trực tuyến. Mỗi ghế của một suất có khóa chính `(show_id, seat_id)` trong bảng `seat_holds`; đồng thời vé hợp lệ có chỉ mục duy nhất theo cùng cặp khóa. Nhờ đó hai yêu cầu đồng thời không thể cùng giữ hoặc bán một ghế.

Thanh toán được mô phỏng với mã giao dịch duy nhất. Khi thanh toán thành công trong hạn, hệ thống xóa lượt giữ, cập nhật đơn sang `PAID` và phát đúng một vé `VALID` cho mỗi ghế. Khi xác nhận thanh toán trực tuyến đến từ giây 600, hệ thống kiểm tra lại toàn bộ đơn. Nếu tất cả ghế vẫn khả dụng thì phát vé trong cùng giao dịch; nếu chỉ một ghế đã mất thì toàn bộ đơn chuyển `REFUND_REQUIRED` và không phát vé. Khi nhận lại cùng một mã giao dịch, hệ thống trả kết quả đã lưu nên không phát vé trùng.

Đã xây dựng bốn kiểm thử tự động: giữ ghế và phát vé đúng một lần; từ chối đơn có ghế trùng mà không giữ một phần; thanh toán trực tuyến muộn khi mất ghế; và hết hạn giữ tại quầy đúng giây 300. Tất cả kiểm thử đều đạt.

