# Mô-đun giao dịch vé — Đỗ Minh Hoàng

Mô-đun này hiện thực phần Chương 5.1, tương ứng FR-07 đến FR-12: chọn 1–8 ghế, giữ toàn bộ đơn, chống giữ/bán trùng, hết hạn giữ chỗ, thanh toán mô phỏng và phát vé đúng một lần. Tệp `db/schema.sql` là bản đồng bộ từ nhánh `Minh_schema` của repo nhóm.

## Chạy nhanh

```powershell
cd Hoang_ticket_transaction_module
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python seed_demo.py
python -m unittest discover -s tests -v
python app.py
```

Mở `http://127.0.0.1:5000/health` để kiểm tra dịch vụ. CSDL demo được tạo tại `data/cinema.db`.

## API bàn giao

| API | Mục đích |
|---|---|
| `GET /api/shows/<show_id>/seats` | Xem sơ đồ ghế và trạng thái Trống/Đang giữ/Đã bán |
| `POST /api/orders/hold` | Chọn 1–8 ghế và giữ cả đơn |
| `POST /api/orders/<order_code>/pay` | Thanh toán mô phỏng, phát vé hoặc chuyển `REFUND_REQUIRED` |
| `GET /api/orders/<order_code>` | Tra trạng thái đơn, giao dịch và vé |

Ví dụ giữ ghế online:

```json
POST /api/orders/hold
{"show_id": 1, "seat_ids": [1, 2], "channel": "ONLINE", "actor_id": 1}
```

Ví dụ thanh toán:

```json
POST /api/orders/ORD-...,/pay
{"transaction_code": "TXN-001", "payment_result": "SUCCESS"}
```

## Quy tắc đã cài đặt

- `COUNTER`: hết hạn ở giây 300; `ONLINE`: hết hạn ở giây 600.
- Cả đơn được ghi trong một `BEGIN IMMEDIATE`; chỉ cần một ghế không hợp lệ là hoàn tác toàn bộ, không giữ ghế nào.
- `seat_holds` có khóa chính `(show_id, seat_id)`; vé `VALID` có chỉ mục duy nhất theo `(show_id, seat_id)`. Hai yêu cầu đồng thời không thể cùng chiếm một ghế.
- Giao dịch online nhận từ giây 600 trở đi kiểm lại toàn bộ đơn. Nếu tất cả ghế còn khả dụng thì phát vé; nếu không, đơn là `REFUND_REQUIRED`.
- `transaction_code` là duy nhất. Gọi lại cùng mã trả đúng kết quả đã ghi, không phát vé lần hai.

## Bàn giao cho Phúc

Chỉ cần copy toàn bộ thư mục này vào repo nhóm, rồi Phúc chạy các lệnh ở trên. Khi ghép vào ứng dụng chung, giữ nguyên `db/schema.sql`, `ticket_service.py` và các test; thay `seed_demo.py` bằng dữ liệu lịch chiếu thực tế của Bình/Minh.

