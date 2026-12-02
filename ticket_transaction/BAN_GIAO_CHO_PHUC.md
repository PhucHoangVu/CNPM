# Bàn giao mô-đun giao dịch vé cho Phúc

## Tệp cần nhận

- `db/schema.sql`: schema SQLite chung, đã đồng bộ từ nhánh `Minh_schema` (commit `d9b95ca`).
- `ticket_service.py`: toàn bộ logic giao dịch ghế, đơn, thanh toán và vé.
- `app.py`: API Flask để tích hợp giao diện.
- `tests/test_ticket_service.py`: 4 kiểm thử cốt lõi.

## Việc Phúc làm

1. Đưa thư mục này vào repo nhóm, ví dụ `src/ticket_transaction/`.
2. Chạy `pip install -r requirements.txt`, `python seed_demo.py`, rồi `python -m unittest discover -s tests -v`.
3. Khi Bình hoàn tất mô-đun lịch chiếu, thay dữ liệu mẫu bằng `showtimes` và `showtime_seats` do Bình tạo. Không thay đổi tên bảng/trạng thái.
4. Gọi các API trong `app.py` từ giao diện chung; giữ cùng một file SQLite và bật `PRAGMA foreign_keys = ON` trên mọi kết nối.
5. Ghi vào Chương 5.1: “Đã hiện thực FR-07 đến FR-12; đã kiểm thử chọn/giữ 1–8 ghế, chống tranh chấp, hết hạn 300/600 giây, thanh toán muộn và phát vé không lặp.”

## Cam kết giao diện

- Input lịch chiếu: `show_id`, `state=PUBLISHED`, `showtime_seats`.
- Output cho Quang: `order_code`, `transaction_code`, `ticket_code` và trạng thái đơn/vé.
- Trạng thái dùng chung: `HELD`, `PAID`, `EXPIRED`, `REFUND_REQUIRED`, `PAYMENT_FAILED`; ghế `AVAILABLE`, `HELD`, `SOLD`.

