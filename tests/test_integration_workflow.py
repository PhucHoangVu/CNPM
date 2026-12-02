
import time
import sqlite3

import pytest

from app import create_app
from app.database import connect_database, init_database


@pytest.fixture
def integration_client(tmp_path):
    """
    Create an isolated database for integration testing.
    This test does not modify the demo database.
    """

    db_path = tmp_path / "integration_cinema.db"

    # Initialize the shared schema.
    init_database(db_path)

    connection = connect_database(db_path)

    try:
        connection.execute("BEGIN IMMEDIATE")

        # 1. Create demo accounts.
        accounts = [
            ("scheduler", "demo", "SCHEDULER", 1),
            ("manager", "demo", "MANAGER", 1),
            ("cashier", "demo", "CASHIER", 1),
            ("customer", "demo", "CUSTOMER", 1),
        ]

        connection.executemany(
            """
            INSERT INTO accounts
                (username, password_hash, role, is_active)
            VALUES (?, ?, ?, ?)
            """,
            accounts
        )

        account_ids = {
            row["username"]: row["id"]
            for row in connection.execute(
                "SELECT id, username FROM accounts"
            )
        }

        # 2. Create a listed film.
        cursor = connection.execute(
            """
            INSERT INTO films (title, duration_min, is_listed)
            VALUES (?, ?, ?)
            """,
            ("Integration Test Film", 120, 1)
        )

        film_id = cursor.lastrowid

        # 3. Create a cinema room.
        cursor = connection.execute(
            """
            INSERT INTO rooms (name, is_active)
            VALUES (?, ?)
            """,
            ("Integration Room", 1)
        )

        room_id = cursor.lastrowid

        # 4. Create ten seats.
        connection.executemany(
            """
            INSERT INTO seats (room_id, label, is_enabled)
            VALUES (?, ?, ?)
            """,
            [
                (room_id, f"A{i}", 1)
                for i in range(1, 11)
            ]
        )

        connection.execute("COMMIT")

    except Exception:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise

    finally:
        connection.close()

    # Create the main Flask application.
    app = create_app({
        "TESTING": True,
        "DATABASE": str(db_path),
        "SECRET_KEY": "integration-test-secret",
    })

    client = app.test_client()

    return {
        "client": client,
        "db_path": db_path,
        "accounts": account_ids,
        "film_id": film_id,
        "room_id": room_id,
    }


def login_as(client, actor_id):
    """Simulate a logged-in user through the shared Flask session."""

    with client.session_transaction() as session:
        session.clear()
        session["actor_id"] = actor_id


def test_complete_ticket_sales_workflow(integration_client):

    client = integration_client["client"]
    accounts = integration_client["accounts"]

    film_id = integration_client["film_id"]
    room_id = integration_client["room_id"]

    # =====================================================
    # STEP 1: SCHEDULE MODULE - CREATE SHOWTIME
    # =====================================================

    login_as(client, accounts["scheduler"])

    start_at = int(time.time() * 1000) + 86_400_000

    create_response = client.post(
        "/api/showtimes",
        json={
            "film_id": film_id,
            "room_id": room_id,
            "start_at": start_at,
            "price_vnd": 90000,
        }
    )

    assert create_response.status_code == 201

    created = create_response.get_json()

    show_id = created["show_id"]

    assert created["state"] == "DRAFT"

    # =====================================================
    # STEP 2: PUBLISH SHOWTIME
    # =====================================================

    publish_response = client.post(
        f"/api/showtimes/{show_id}/publish",
        json={
            "revision": created["revision"]
        }
    )

    assert publish_response.status_code == 200

    published = publish_response.get_json()

    assert published["state"] == "PUBLISHED"
    assert published["seat_count"] == 10

    # Verify that Lookup can read the published showtime.
    lookup_schedule = client.get(
        f"/api/lookup/showtimes?show_id={show_id}"
    )

    assert lookup_schedule.status_code == 200
    assert len(lookup_schedule.get_json()["showtimes"]) == 1

    # =====================================================
    # STEP 3: TRANSACTION MODULE - CHECK SEATS
    # =====================================================

    login_as(client, accounts["customer"])

    seat_response = client.get(
        f"/api/shows/{show_id}/seats"
    )

    assert seat_response.status_code == 200

    seats = seat_response.get_json()["seats"]

    assert len(seats) == 10

    # =====================================================
    # STEP 4: HOLD TWO SEATS
    # =====================================================

    hold_response = client.post(
        "/api/orders/hold",
        json={
            "show_id": show_id,
            "seat_ids": [1, 2],
            "channel": "ONLINE",
        }
    )

    assert hold_response.status_code == 201

    held = hold_response.get_json()

    order_code = held["order_code"]

    assert held["status"] == "HELD"
    assert held["amount_vnd"] == 180000

    # =====================================================
    # STEP 5: SIMULATE PAYMENT
    # =====================================================

    payment_response = client.post(
        f"/api/orders/{order_code}/pay",
        json={
            "transaction_code": "TXN-INTEGRATION-001",
            "payment_result": "SUCCESS",
        }
    )

    assert payment_response.status_code == 200

    payment = payment_response.get_json()

    assert payment["outcome"] == "APPROVED"
    assert payment["status"] == "PAID"
    assert len(payment["tickets"]) == 2

    ticket_codes = payment["tickets"]

    # =====================================================
    # STEP 6: LOOKUP MODULE - CASHIER LOOKUP
    # =====================================================

    login_as(client, accounts["cashier"])

    for ticket_code in ticket_codes:

        lookup_response = client.get(
            "/api/lookup/tickets",
            query_string={
                "ticket_code": ticket_code
            }
        )

        assert lookup_response.status_code == 200

        found_tickets = lookup_response.get_json()["tickets"]

        assert len(found_tickets) == 1
        assert found_tickets[0]["ticket_code"] == ticket_code

    # =====================================================
    # STEP 7: REPRINT ORIGINAL TICKET
    # =====================================================

    first_ticket = ticket_codes[0]

    reprint_response = client.post(
        "/api/lookup/tickets/reprint",
        json={
            "ticket_code": first_ticket,
            "request_code": "REPRINT-INTEGRATION-001",
        }
    )

    assert reprint_response.status_code == 200

    reprinted = reprint_response.get_json()

    assert reprinted["ticket_code"] == first_ticket
    assert reprinted["reprint_count"] == 1
    assert reprinted["status"] == "SUCCESS"

    # =====================================================
    # STEP 8: VERIFY IDEMPOTENT REPRINT
    # =====================================================

    retry_response = client.post(
        "/api/lookup/tickets/reprint",
        json={
            "ticket_code": first_ticket,
            "request_code": "REPRINT-INTEGRATION-001",
        }
    )

    assert retry_response.status_code == 200

    retry = retry_response.get_json()

    assert retry["reprint_count"] == 1
    assert retry["idempotent_replay"] is True

    # =====================================================
    # STEP 9: VERIFY THE SHARED DATABASE
    # =====================================================

    connection = sqlite3.connect(
        integration_client["db_path"]
    )

    try:
        ticket_count = connection.execute(
            "SELECT COUNT(*) FROM tickets WHERE show_id = ?",
            (show_id,)
        ).fetchone()[0]

        valid_count = connection.execute(
            """
            SELECT COUNT(*) FROM tickets
            WHERE show_id = ? AND status = 'VALID'
            """,
            (show_id,)
        ).fetchone()[0]

        reprint_count = connection.execute(
            """
            SELECT reprint_count FROM tickets
            WHERE code = ?
            """,
            (first_ticket,)
        ).fetchone()[0]

        assert ticket_count == 2
        assert valid_count == 2
        assert reprint_count == 1

    finally:
        connection.close()
