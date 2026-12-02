# Giao dịch vé · PSE.G104
Từ thư mục gốc repo, chạy trong PowerShell:

```powershell
cd ticket_transaction
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python app.py
```

Ứng dụng thử riêng cung cấp `/health` và khởi tạo SQLite theo `../db/schema.sql`. Để thử với suất mẫu, chạy `python seed_demo.py` trong môi trường demo riêng. Các thao tác trên đơn cần phiên đăng nhập của ứng dụng chung. Hướng dẫn ghép ở [bản bàn giao](BAN_GIAO_CHO_PHUC.md).

| Thao tác | Dữ liệu |
|---|---|
| GET /api/shows/1/seats | Ghế đang giữ có expires_at theo giờ máy chủ (epoch mili giây). |
| POST /api/orders/hold | JSON gồm show_id, seat_ids và channel. Trả order_code, held_at, expires_at, amount_vnd. |
| POST /api/orders/{code}/pay | Thanh toán mô phỏng với transaction_code và payment_result (SUCCESS hoặc FAILED). Trường outcome theo Bảng 4.3. |
| GET /api/orders/{code} | Trả trạng thái đơn và vé cho người thực hiện có quyền. |

