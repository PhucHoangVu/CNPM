# PHIÊN BẢN DEMO – HỆ THỐNG QUẢN LÝ HOẠT ĐỘNG BÁN VÉ VÀ LỊCH CHIẾU

## 1. Thông tin phiên bản

- Tên dự án: PSE.G104 – Quản lý hoạt động bán vé và lịch chiếu của rạp chiếu phim.
- Phiên bản demo nội bộ: 0.1.0.
- Người phụ trách tích hợp: Vũ Hoàng Phúc.
- Repository: https://github.com/minhminh05mm/CNPM
- Branch tích hợp: `integration-phuc-v2`.
- SHA HEAD tham chiếu đã ghi nhận: `558daa8cd9b92182e87c4e4a34164e1c814c13cc`.
- Ngày ghi nhận môi trường và minh chứng: 03/12/2026.

**Lưu ý về SHA:** SHA trên là giá trị `git rev-parse HEAD` được ghi nhận trước khi commit các tệp tích hợp đang nằm trong staging ở lần kiểm tra tiếp theo. Sau khi tạo commit đóng gói cuối cùng trên `integration-phuc-v2`, cần cập nhật SHA phát hành bằng `git rev-parse HEAD`.

## 2. Thành phần được tích hợp

| Thành viên | Mô-đun / phần việc | Branch nguồn |
|---|---|---|
| Nguyễn Quang Minh | Cơ sở dữ liệu | `Minh_schema` |
| Tạ Hòa Bình | Lập lịch suất chiếu | `Binh-schedule-module` |
| Đỗ Minh Hoàng | Giao dịch vé | `Hoang-ticket-transaction` |
| Bùi Lê Minh Quang | Tra cứu và in lại vé | `Quang-ticket-lookup` |
| Vũ Hoàng Phúc | Tích hợp bản chạy chung | `integration-phuc-v2` |

Các commit nguồn đã ghi nhận khi tích hợp:

| Branch nguồn | Commit |
|---|---|
| `Minh_schema` | `d9b95cadd72623b2e789a9ed5d348ed6bd587684` |
| `Binh-schedule-module` | `9a9920538a10f26c6927b30b945d589fc5458152` |
| `Hoang-ticket-transaction` | `6a472be2bbad3489432895617cc6424bd7ef3256` |
| `Quang-ticket-lookup` | `b448cf0431008a437f56bae4d809e436823ae892` |

## 3. Môi trường triển khai

- Hệ điều hành: Windows 64-bit.
- Ngôn ngữ: Python `3.13.14`.
- Framework: Flask `3.1.3`.
- Công cụ kiểm thử: Pytest `9.2.0`.
- SQLite (Python `sqlite3`): `3.50.4`.
- Công cụ quản lý mã nguồn: Git và GitHub.
- IDE: Antigravity.

## 4. Cấu trúc và cấu hình dữ liệu

- File schema: `db/schema.sql`.
- Database mặc định khi chạy: `data/cinema.db`.
- Phiên bản schema: `PRAGMA user_version = 1`.
- Dữ liệu demo: 4 tài khoản, 2 phim, 1 phòng chiếu, 10 ghế.
- Tài khoản demo có vai trò `SCHEDULER`, `MANAGER`, `CASHIER`, `CUSTOMER`; giá trị `password_hash` chỉ là dữ liệu đánh dấu demo, không phải mật khẩu đăng nhập.

Ba mô-đun Schedule, Ticket Transaction và Ticket Lookup được đăng ký trên cùng Flask application và sử dụng đường dẫn SQLite dùng chung. Kết nối SQLite bật khóa ngoại, WAL và `busy_timeout`.

## 5. Hướng dẫn cài đặt và khởi chạy

### 5.1. Tạo môi trường ảo

```bash
python -m venv .venv
```

### 5.2. Kích hoạt môi trường

PowerShell:

```powershell
.\.venv\Scripts\Activate.ps1
```

Git Bash:

```bash
source .venv/Scripts/activate
```

### 5.3. Cài đặt thư viện

```bash
python -m pip install -r requirements.txt
```

### 5.4. Nạp dữ liệu demo

```bash
python -m scripts.seed_shared_demo
```

Chỉ nạp trên database chưa có dữ liệu nghiệp vụ. Script tự khởi tạo schema nếu cần và từ chối nạp nếu phát hiện dữ liệu đã tồn tại. Database chưa có suất chiếu, đơn đặt vé hoặc vé sau bước seed.

### 5.5. Khởi chạy

```bash
python run.py
```

Địa chỉ kiểm tra:

```text
http://127.0.0.1:5000/health
```

Kết quả ghi nhận:

```json
{"application":"Cinema Management System","status":"ok"}
```

## 6. Các mô-đun trong bản demo

- **Schedule:** tạo, cập nhật, kiểm tra xung đột, công bố và hủy suất chiếu; áp dụng khoảng đệm dọn phòng 15 phút.
- **Ticket Transaction:** xem ghế, giữ 1–8 ghế, xử lý thanh toán mô phỏng và phát vé; thời hạn giữ ghế 300 giây ở quầy và 600 giây trực tuyến.
- **Ticket Lookup:** tra cứu các suất đã công bố, tra cứu vé theo mã vé/mã giao dịch và mô phỏng in lại vé.

## 7. Kết quả xây dựng và kiểm tra sơ bộ

- Ba mô-đun đã được đăng ký trên một Flask application.
- Các mô-đun sử dụng chung schema SQLite.
- Ứng dụng khởi chạy thành công; endpoint `/health` trả HTTP 200 và trạng thái `ok`.
- Kết quả chạy bộ kiểm tra mô-đun được ghi nhận: Schedule `11 passed`; Ticket Transaction `12 tests – OK`; Ticket Lookup `9 passed`.
- Kiểm tra tích hợp sơ bộ workflow lập lịch → công bố suất → tra cứu suất → xem ghế → giữ ghế → thanh toán mô phỏng → phát vé → tra cứu và in lại vé: `1 passed`.

Đây là kết quả chạy các bộ kiểm tra hiện có và kiểm tra tích hợp sơ bộ phục vụ công việc xây dựng. Nội dung kiểm thử chính thức, đánh giá độ bao phủ yêu cầu và báo cáo kiểm thử thuộc mục 5.2 do thành viên phụ trách kiểm thử thực hiện.

## 8. Giới hạn của phiên bản demo

Đây là phiên bản demo nội bộ 0.1.0 phục vụ mục tiêu tích hợp và trình diễn các chức năng backend. Repository chưa có giao diện người dùng hoặc endpoint đăng nhập hoàn chỉnh; dữ liệu tài khoản seed chưa có mật khẩu thực tế. Thanh toán và in vé đang ở dạng mô phỏng, chưa kết nối cổng thanh toán hoặc máy in vật lý. Ứng dụng hiện dùng Flask development server, không phải cấu hình triển khai production.
