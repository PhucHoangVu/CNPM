
import os
from pathlib import Path

from app.database import connect_database, init_database


PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATABASE_PATH = Path(
    os.environ.get(
        "CINEMA_DB",
        str(PROJECT_ROOT / "data" / "cinema.db")
    )
)

# Chỉ cho phép nạp dữ liệu khi database hoàn toàn trống.
TABLES_TO_CHECK = [
    "accounts",
    "films",
    "rooms",
    "seats",
    "showtimes",
    "showtime_seats",
    "booking_orders",
    "order_items",
    "seat_holds",
    "payment_events",
    "tickets",
    "ticket_actions",
    "audit_events",
]


def seed_demo_data():
    init_database(DATABASE_PATH)

    connection = connect_database(DATABASE_PATH)

    try:
        connection.execute("BEGIN IMMEDIATE")

        # Kiểm tra toàn bộ dữ liệu nghiệp vụ trước khi nạp.
        existing_data = {}

        for table in TABLES_TO_CHECK:
            count = connection.execute(
                f"SELECT COUNT(*) FROM {table}"
            ).fetchone()[0]

            if count > 0:
                existing_data[table] = count

        if existing_data:
            raise RuntimeError(
                "Database không trống. "
                "Không thực hiện nạp dữ liệu để tránh ghi đè: "
                f"{existing_data}"
            )

        # 1. Tạo tài khoản demo.
        # password_hash là giá trị đánh dấu, chưa dùng để đăng nhập.
        accounts = [
            (
                "demo_scheduler",
                "DEMO_ONLY_NOT_A_PASSWORD_HASH",
                "SCHEDULER",
                1
            ),
            (
                "demo_manager",
                "DEMO_ONLY_NOT_A_PASSWORD_HASH",
                "MANAGER",
                1
            ),
            (
                "demo_cashier",
                "DEMO_ONLY_NOT_A_PASSWORD_HASH",
                "CASHIER",
                1
            ),
            (
                "demo_customer",
                "DEMO_ONLY_NOT_A_PASSWORD_HASH",
                "CUSTOMER",
                1
            )
        ]

        connection.executemany(
            """
            INSERT INTO accounts
                (username, password_hash, role, is_active)
            VALUES (?, ?, ?, ?)
            """,
            accounts
        )

        # 2. Tạo danh mục phim.
        films = [
            ("Phim Demo Tich Hop", 120, 1),
            ("Phim Demo Ngung Chieu", 100, 0)
        ]

        connection.executemany(
            """
            INSERT INTO films
                (title, duration_min, is_listed)
            VALUES (?, ?, ?)
            """,
            films
        )

        # 3. Tạo phòng chiếu.
        connection.execute(
            """
            INSERT INTO rooms (name, is_active)
            VALUES (?, ?)
            """,
            ("Phong Chieu 01", 1)
        )

        room_id = connection.execute(
            "SELECT id FROM rooms WHERE name = ?",
            ("Phong Chieu 01",)
        ).fetchone()[0]

        # 4. Tạo 10 ghế cho phòng.
        seats = [
            (room_id, f"A{i}", 1)
            for i in range(1, 11)
        ]

        connection.executemany(
            """
            INSERT INTO seats (room_id, label, is_enabled)
            VALUES (?, ?, ?)
            """,
            seats
        )

        # Hoàn tất toàn bộ dữ liệu trong một transaction.
        connection.execute("COMMIT")

        print("=" * 50)
        print("NAP DU LIEU DEMO THANH CONG")
        print("=" * 50)

        print(f"Database: {DATABASE_PATH.resolve()}")

        print("\nTai khoan:")
        for row in connection.execute(
            "SELECT id, username, role FROM accounts ORDER BY id"
        ):
            print(dict(row))

        print("\nPhim:")
        for row in connection.execute(
            "SELECT id, title, is_listed FROM films ORDER BY id"
        ):
            print(dict(row))

        print("\nPhong chieu:")
        print(
            f"Room ID: {room_id}"
        )

        print(
            "So ghe:",
            connection.execute(
                "SELECT COUNT(*) FROM seats"
            ).fetchone()[0]
        )

        print("\nLuu y:")
        print("- Chua tao suat chieu.")
        print("- Chua tao don dat ve.")
        print("- Chua phat hanh ve.")

        print("=" * 50)

    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise

    finally:
        connection.close()


if __name__ == "__main__":
    seed_demo_data()
