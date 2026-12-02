# Bàn giao cho Phúc · Mục 5.1.2
Đăng ký blueprint trên ứng dụng Flask chung:

```python
from ticket_transaction.app import ticket_bp
app.register_blueprint(ticket_bp)
```

Cấu hình DATABASE hoặc DB_PATH trỏ tới SQLite dùng chung theo nhánh Minh_schema. Ứng dụng chung quản lý đăng nhập và SECRET_KEY. Mô-đun ưu tiên CURRENT_ACTOR_PROVIDER() cung cấp id của tài khoản đã xác thực, sau đó hỗ trợ g.current_actor hoặc session['actor_id'] nếu chưa cấu hình provider. Quyền và trạng thái hoạt động lấy từ bảng accounts. CUSTOMER thao tác trên đơn ONLINE của mình, CASHIER trên đơn COUNTER mình lập. Giờ nhận do máy chủ ghi khi tiếp nhận HTTP, theo epoch mili giây.

Phúc cần xác nhận điểm nối phiên và đồng hồ khi ghép (TICKET-02), cùng mã REJECTED_EXPIRED cho quầy ở mốc 300 giây (TICKET-04). Endpoint pay phục vụ thanh toán mô phỏng của bài tập. Ứng dụng đọc outcome gồm APPROVED, DECLINED, REFUND_REQUIRED và REJECTED_EXPIRED. Với APPROVED, trường status vẫn là PAID để giao diện cũ đọc được.

Chạy bộ test trong README, sau đó gửi bản tích hợp cho Tiến. Minh đối chiếu commit và ghi kết luận từng mục trong TR-TICKET-01.

