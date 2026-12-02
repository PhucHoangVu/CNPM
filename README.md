# PSE.G104 – Hệ thống quản lý hoạt động bán vé và lịch chiếu

Bản tích hợp demo nội bộ `0.1.0` của bài tập lớn Công nghệ phần mềm. Dự án hợp nhất ba mô-đun **Lập lịch suất chiếu (Schedule)**, **Giao dịch vé (Ticket Transaction)** và **Tra cứu/In lại vé (Ticket Lookup)** trên một ứng dụng Flask, sử dụng chung cơ sở dữ liệu SQLite theo `db/schema.sql`.

> Nhánh tích hợp: `integration-phuc-v2`. Theo quy ước làm việc của nhóm, mỗi thành viên phát triển trên branch riêng; không push trực tiếp lên `Main`.

## 1. Thành phần và cấu trúc dự án

```text
CNPM/
├── app/
│   ├── __init__.py                 # Tạo Flask application, đăng ký các Blueprint
│   ├── database.py                 # Kết nối và khởi tạo SQLite dùng chung
│   └── modules/
│       ├── schedule/               # Mô-đun lập lịch suất chiếu
│       └── ticket_lookup/          # Mô-đun tra cứu và in lại vé
├── ticket_transaction/
│   ├── app.py                      # Blueprint giao dịch vé
│   ├── db.py                       # Kết nối CSDL của mô-đun
│   └── ticket_service.py           # Nghiệp vụ giữ ghế, thanh toán mô phỏng, phát vé
├── db/
│   └── schema.sql                  # Lược đồ SQLite dùng chung, user_version = 1
├── scripts/
│   └── seed_shared_demo.py         # Khởi tạo dữ liệu demo dùng chung
├── tests/
│   ├── test_schedule_module.py
│   ├── test_ticket_lookup.py
│   └── test_integration_workflow.py
├── ticket_transaction/tests/       # Bộ kiểm thử mô-đun giao dịch vé
├── docs/                           # Tài liệu kết quả xây dựng mô-đun
├── data/                           # Tự sinh khi chạy; chứa cinema.db
├── requirements.txt
├── run.py                          # Điểm khởi chạy ứng dụng tích hợp
├── Phien_ban_demo.md
└── README.md
```

## 2. Môi trường

Môi trường đã được sử dụng để chạy bản demo:

| Thành phần | Phiên bản |
|---|---:|
| Hệ điều hành | Windows 64-bit |
| Python | 3.13.14 |
| Flask | 3.1.3 |
| Pytest | 9.2.0 |
| SQLite (Python `sqlite3`) | 3.50.4 |

Các thư viện Python khai báo trong `requirements.txt`:

```text
Flask>=3.0,<4.0
pytest>=8.0
```

Lược đồ sử dụng bảng `STRICT`; vì vậy cần SQLite từ 3.37.0 trở lên. Phiên bản SQLite nêu trong bảng là phiên bản ghi nhận trên máy triển khai demo, không phải giới hạn phiên bản được khóa trong dự án.

## 3. Cài đặt và khởi chạy trên Windows

Mở Terminal/PowerShell hoặc Git Bash tại thư mục gốc repository.

### Bước 1. Tạo môi trường ảo

```bash
python -m venv .venv
```

### Bước 2. Kích hoạt môi trường

**PowerShell:**

```powershell
.\.venv\Scripts\Activate.ps1
```

**Git Bash:**

```bash
source .venv/Scripts/activate
```

### Bước 3. Cài đặt thư viện

```bash
python -m pip install -r requirements.txt
```

### Bước 4. Khởi tạo cơ sở dữ liệu và dữ liệu demo

```bash
python -m scripts.seed_shared_demo
```

Script tự khởi tạo schema từ `db/schema.sql` nếu database chưa tồn tại, sau đó tạo dữ liệu demo gồm:

- 4 tài khoản có vai trò `SCHEDULER`, `MANAGER`, `CASHIER`, `CUSTOMER`;
- 2 phim (1 phim đang được niêm yết và 1 phim không niêm yết);
- 1 phòng chiếu;
- 10 ghế, mã từ `A1` đến `A10`.

**Lưu ý:** Script chỉ nạp dữ liệu khi các bảng nghiệp vụ đang trống. Nếu database đã có dữ liệu, script sẽ dừng và báo lỗi để tránh ghi đè. Hãy sao lưu dữ liệu trước khi thay đổi hoặc xóa database. Script chưa tạo suất chiếu, đơn đặt vé hay vé.

Database mặc định được tạo tại `data/cinema.db`. Có thể đặt đường dẫn khác bằng biến môi trường `CINEMA_DB` trước khi chạy script và ứng dụng.

### Bước 5. Khởi chạy ứng dụng tích hợp

```bash
python run.py
```

Ứng dụng chạy tại:

```text
http://127.0.0.1:5000
```

Kiểm tra trạng thái:

```text
http://127.0.0.1:5000/health
```

Phản hồi thành công đã ghi nhận:

```json
{"application":"Cinema Management System","status":"ok"}
```

Dừng máy chủ bằng `Ctrl + C` trong cửa sổ Terminal. Ứng dụng tích hợp được cấu hình `debug=False`; đây vẫn là Flask development server, chỉ dùng cho chạy thử nội bộ, không phải cấu hình triển khai production.

## 4. Cấu hình ứng dụng và cơ sở dữ liệu

- `run.py` gọi `create_app()` từ package `app`.
- `app/__init__.py` đăng ký lần lượt `schedule_bp`, `ticket_bp` và `ticket_lookup_bp` vào cùng một Flask application.
- `app/database.py` khởi tạo schema từ `db/schema.sql`, kiểm tra `PRAGMA user_version` và cung cấp kết nối chung cho các mô-đun Schedule và Ticket Lookup.
- Các kết nối SQLite bật `foreign_keys`, `journal_mode=WAL` và `busy_timeout=5000`.
- Ticket Transaction nhận cùng đường dẫn database qua cấu hình `DATABASE` của ứng dụng.
- `FLASK_SECRET_KEY` có thể được đặt trong môi trường để thay khóa bí mật mặc định dành riêng cho demo.

Ví dụ PowerShell:

```powershell
$env:FLASK_SECRET_KEY = "thay-bang-khoa-bi-mat-rieng"
$env:CINEMA_DB = "D:\Project\CNPM\CNPM\data\cinema.db"
python -m scripts.seed_shared_demo
python run.py
```

Không sử dụng khóa mặc định trong môi trường công khai. Khi thay đường dẫn `CINEMA_DB`, cần dùng cùng một giá trị cho cả bước nạp dữ liệu và bước khởi chạy.

## 5. Các API chính

Các API dưới đây được đăng ký trong ứng dụng tích hợp. Endpoint `/health` dùng để kiểm tra ứng dụng; các API nghiệp vụ có thể yêu cầu phiên người dùng và vai trò phù hợp.

| Mô-đun | Phương thức | Endpoint | Mục đích |
|---|---|---|---|
| Health | GET | `/health` | Kiểm tra trạng thái ứng dụng |
| Schedule | POST | `/api/showtimes` | Tạo suất chiếu ở trạng thái `DRAFT` |
| Schedule | PUT | `/api/showtimes/{show_id}` | Cập nhật suất chiếu |
| Schedule | POST | `/api/showtimes/{show_id}/publish` | Công bố suất chiếu |
| Schedule | POST | `/api/showtimes/{show_id}/cancel` | Hủy suất chiếu |
| Schedule | GET | `/api/showtimes/published` | Lấy danh sách suất đã công bố; hỗ trợ lọc `film_id`, `date_from`, `date_to`, `show_id` |
| Ticket Transaction | GET | `/api/shows/{show_id}/seats` | Xem sơ đồ ghế và trạng thái giữ ghế |
| Ticket Transaction | POST | `/api/orders/hold` | Giữ từ 1 đến 8 ghế cho một suất |
| Ticket Transaction | POST | `/api/orders/{code}/pay` | Xử lý kết quả thanh toán mô phỏng |
| Ticket Transaction | GET | `/api/orders/{code}` | Xem thông tin đơn và vé |
| Ticket Lookup | GET | `/api/lookup/showtimes` | Tra cứu các suất chiếu đã công bố |
| Ticket Lookup | GET | `/api/lookup/tickets` | Tra cứu vé theo mã vé hoặc mã giao dịch |
| Ticket Lookup | POST | `/api/lookup/tickets/reprint` | Mô phỏng in lại vé |

Một số quy tắc nghiệp vụ tiêu biểu:

- Lập lịch kiểm tra xung đột phòng chiếu và khoảng đệm dọn phòng 15 phút.
- Khi công bố suất, hệ thống chụp danh sách ghế khả dụng vào `showtime_seats`.
- Giữ ghế theo lô; thời hạn giữ là 300 giây ở quầy và 600 giây trực tuyến.
- Thanh toán là mô phỏng qua API, không kết nối cổng thanh toán thật.
- In lại vé kiểm tra vai trò `CASHIER`; yêu cầu lặp với cùng `request_code` được xử lý theo cơ chế idempotency.

## 6. Phiên người dùng và tài khoản demo

Ứng dụng tích hợp hiện lấy người dùng hiện tại từ `session["actor_id"]`, sau đó đối chiếu tài khoản và vai trò trong bảng `accounts`. Repository này **chưa cung cấp giao diện đăng nhập hoặc endpoint đăng nhập hoàn chỉnh**. Các tài khoản được script seed tạo ra phục vụ dữ liệu demo; trường `password_hash` được đặt bằng giá trị đánh dấu `DEMO_ONLY_NOT_A_PASSWORD_HASH`, không phải mật khẩu có thể dùng để đăng nhập.

Do đó, việc gọi trực tiếp các API nghiệp vụ cần được thực hiện từ một ứng dụng/front-end có cơ chế thiết lập phiên phù hợp. Bộ kiểm tra tích hợp hiện dùng Flask test client để tạo phiên kiểm thử; cách làm này chỉ phục vụ xác minh luồng backend, không phải luồng đăng nhập của người dùng cuối.

## 7. Chạy các bộ kiểm tra hiện có

Thực hiện tại thư mục gốc repository, trừ lệnh của Ticket Transaction có bước chuyển thư mục riêng.

**Schedule:**

```bash
python -m pytest -q tests/test_schedule_module.py
```

**Ticket Lookup:**

```bash
python -m pytest -q tests/test_ticket_lookup.py
```

**Ticket Transaction:**

```bash
cd ticket_transaction
python -m unittest discover -s tests -v
cd ..
```

**Kiểm tra tích hợp workflow:**

```bash
python -m pytest -v tests/test_integration_workflow.py -s
```

Kết quả được ghi nhận trong bộ minh chứng ngày 03/12/2026: Schedule `11 passed`; Ticket Transaction `12 tests – OK`; Ticket Lookup `9 passed`; workflow tích hợp `1 passed`. Đây là kết quả chạy các bộ kiểm tra được cung cấp và kiểm tra tích hợp sơ bộ trên bản ghép, không thay thế hoạt động kiểm thử chính thức, đánh giá độ bao phủ yêu cầu hoặc nghiệm thu của người phụ trách mục 5.2.

## 8. Giới hạn và lưu ý bàn giao

1. Phiên bản `0.1.0` là bản demo nội bộ, không phải hệ thống production.
2. Chưa có giao diện người dùng và cơ chế đăng nhập/mật khẩu hoàn chỉnh trong repository tích hợp.
3. Thanh toán và in vé chỉ được mô phỏng; không có kết nối cổng thanh toán hoặc máy in vật lý.
4. `data/cinema.db` là database runtime, nên không đưa database cá nhân đã phát sinh dữ liệu vào commit. Có thể tạo lại bằng script seed trên database mới.
5. Không chạy script seed trên database đang có dữ liệu nghiệp vụ; script sẽ từ chối nạp.
6. Khi có thay đổi schema, cần quản lý version/migration trước khi dùng chung database đã tồn tại. Hiện ứng dụng chỉ nhận schema version `1` hoặc database mới version `0`.
7. Các thành viên làm việc trên branch riêng; bản tích hợp của Phúc được phát triển trên `integration-phuc-v2`, không push trực tiếp lên `Main`.

## 9. Thông tin phiên bản

- Dự án: PSE.G104 – Quản lý hoạt động bán vé và lịch chiếu của rạp chiếu phim.
- Phiên bản demo: `0.1.0`.
- Branch tích hợp: `integration-phuc-v2`.
- Repository: <https://github.com/minhminh05mm/CNPM>
- Người phụ trách tích hợp: Vũ Hoàng Phúc.
- Ngày ghi nhận môi trường và minh chứng: 03/12/2026.
- Tài liệu đi kèm: `Phien_ban_demo.md` và `C5_Ket_qua_xay_dung.docx`.
