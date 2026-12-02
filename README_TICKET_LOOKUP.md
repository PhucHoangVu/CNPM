# Mô-đun 4c – Tra cứu lịch chiếu và in lại vé

## Phạm vi

- UC-02 / FR-05: chỉ trả về suất `PUBLISHED`, lọc theo phim, ngày (Unix epoch ms) hoặc `show_id`.
- UC-05 / FR-14: thu ngân tra vé theo `ticket_code` hoặc `transaction_code`.
- UC-05 / FR-15: in lại vé `VALID`, giữ nguyên mã vé, đơn gốc, giao dịch và giá; tăng `reprint_count`, đặt `printed_at` nếu chưa có và ghi `audit_events` trong cùng giao dịch.
- Cùng `request_code` đã thành công được trả lại kết quả cũ, không tăng bộ đếm lần hai.
- Lỗi in mô phỏng không thay đổi vé hoặc số lần in.

## Tích hợp

Sao chép thư mục `app/modules/ticket_lookup/` vào repo nhóm và đăng ký blueprint:

```python
from app.modules.ticket_lookup import ticket_lookup_bp
app.register_blueprint(ticket_lookup_bp)
```

Cấu hình `DATABASE` hoặc `DB_PATH` trỏ tới cùng file SQLite. Nếu ứng dụng chủ đã quản lý kết nối, có thể cung cấp:
- `TICKET_LOOKUP_DB_CONN_PROVIDER`: hàm trả về kết nối SQLite hiện tại.
- `CURRENT_ACTOR_PROVIDER`: hàm trả về actor dạng dict/object có `id`, `role`, `is_active`.

Mọi kết nối mới tự bật `foreign_keys`, `busy_timeout` và WAL.

## API

### Lịch đã công bố

`GET /api/lookup/showtimes?film_id=1&date_from=...&date_to=...&show_id=1`

`date_from` và `date_to` là Unix epoch milliseconds, áp dụng cho `start_at`, bao gồm hai đầu mút.

### Tra cứu vé

`GET /api/lookup/tickets?ticket_code=TKT-...`

hoặc

`GET /api/lookup/tickets?transaction_code=TXN-...`

Chỉ vai trò `CASHIER` được tra cứu vé.

### In lại

`POST /api/lookup/tickets/reprint`

```json
{
  "ticket_code": "TKT-...",
  "request_code": "REPRINT-UNIQUE-001"
}
```

`printer_success` mặc định `true`; đặt `false` để mô phỏng lỗi máy in. Khi một lần in lại khác được thực hiện, phải tạo `request_code` mới.

## Kiểm thử

Từ thư mục gốc repo, cài `Flask` và `pytest`, sau đó chạy:

```powershell
python -m pytest -q tests/test_ticket_lookup.py
```

Bộ test dùng trực tiếp `db/schema.sql` của Minh, không tạo hoặc sửa bảng.
