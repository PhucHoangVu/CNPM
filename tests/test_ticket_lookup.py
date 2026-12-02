from __future__ import annotations

import sqlite3
import tempfile
from pathlib import Path

import pytest
from flask import Flask

from app.modules.ticket_lookup import (
    TicketLookupError,
    get_published_showtimes,
    lookup_tickets,
    reprint_ticket,
)
from app.modules.ticket_lookup.routes import ticket_lookup_bp


ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "db" / "schema.sql"


@pytest.fixture()
def db():
    temp = tempfile.TemporaryDirectory()
    path = Path(temp.name) / "test.db"
    conn = sqlite3.connect(path, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA.read_text(encoding="utf-8"))
    conn.executescript("""
        INSERT INTO accounts(id, username, password_hash, role, is_active)
        VALUES (1, 'cashier', 'x', 'CASHIER', 1),
               (2, 'customer', 'x', 'CUSTOMER', 1);
        INSERT INTO films(id, title, duration_min, is_listed)
        VALUES (1, 'Demo Film', 100, 1);
        INSERT INTO rooms(id, name, is_active) VALUES (1, 'Room 1', 1);
        INSERT INTO seats(id, room_id, label, is_enabled)
        VALUES (1, 1, 'A1', 1), (2, 1, 'A2', 1);
        INSERT INTO showtimes(
            id, film_id, room_id, start_at, end_at, state, film_title,
            room_name, price_vnd, revision, published_at
        ) VALUES
            (1, 1, 1, 2000000, 8000000, 'PUBLISHED', 'Demo Film', 'Room 1', 90000, 1, 1000),
            (2, 1, 1, 9000000, 15000000, 'DRAFT', 'Demo Film', 'Room 1', 90000, 1, NULL);
        INSERT INTO showtime_seats(show_id, seat_id, room_id, seat_label)
        VALUES (1, 1, 1, 'A1'), (1, 2, 1, 'A2');
        INSERT INTO booking_orders(
            id, code, show_id, actor_id, channel, kind, state, held_at, expires_at
        ) VALUES (1, 'ORD-001', 1, 1, 'COUNTER', 'SALE', 'PAID', 1000, 301000);
        INSERT INTO order_items(order_id, show_id, seat_id, position, price_vnd)
        VALUES (1, 1, 1, 1, 90000);
        INSERT INTO payment_events(transaction_code, order_id, outcome, received_at, amount_vnd)
        VALUES ('TXN-001', 1, 'APPROVED', 2000, 90000);
        INSERT INTO tickets(
            id, code, order_id, original_order_id, show_id, seat_id,
            price_vnd, status, issued_at, reprint_count
        ) VALUES (1, 'TKT-001', 1, 1, 1, 1, 90000, 'VALID', 2000, 0);
    """)
    yield conn
    conn.close()
    temp.cleanup()


CASHIER = {"id": 1, "role": "CASHIER", "is_active": 1}
CUSTOMER = {"id": 2, "role": "CUSTOMER", "is_active": 1}


def test_only_published_showtimes_are_returned(db):
    rows = get_published_showtimes(db)
    assert len(rows) == 1
    assert rows[0]["show_id"] == 1
    assert rows[0]["state"] == "PUBLISHED"


def test_lookup_by_ticket_and_transaction_code(db):
    by_ticket = lookup_tickets(db, CASHIER, ticket_code="TKT-001")
    by_tx = lookup_tickets(db, CASHIER, transaction_code="TXN-001")
    assert by_ticket[0]["ticket_code"] == "TKT-001"
    assert by_tx[0]["ticket_code"] == "TKT-001"
    assert by_tx[0]["transaction_code"] == "TXN-001"


def test_lookup_requires_cashier(db):
    with pytest.raises(TicketLookupError) as error:
        lookup_tickets(db, CUSTOMER, ticket_code="TKT-001")
    assert error.value.code == "FORBIDDEN"


def test_reprint_updates_same_ticket_and_audit_atomically(db):
    result = reprint_ticket(db, CASHIER, "TKT-001", "REQ-001", now_ms=5000)
    ticket = db.execute(
        "SELECT code, status, price_vnd, printed_at, reprint_count FROM tickets WHERE id=1"
    ).fetchone()
    audit = db.execute(
        "SELECT action, entity_type, entity_code, outcome, reprint_count FROM audit_events"
    ).fetchone()
    assert result["ticket_code"] == "TKT-001"
    assert ticket["code"] == "TKT-001"
    assert ticket["status"] == "VALID"
    assert ticket["price_vnd"] == 90000
    assert ticket["printed_at"] == 5000
    assert ticket["reprint_count"] == 1
    assert audit["action"] == "REPRINT_TICKET"
    assert audit["entity_type"] == "TICKET"
    assert audit["entity_code"] == "TKT-001"
    assert audit["outcome"] == "SUCCESS"
    assert audit["reprint_count"] == 1


def test_same_request_code_is_idempotent(db):
    first = reprint_ticket(db, CASHIER, "TKT-001", "REQ-RETRY", now_ms=5000)
    second = reprint_ticket(db, CASHIER, "TKT-001", "REQ-RETRY", now_ms=6000)
    count = db.execute("SELECT reprint_count FROM tickets WHERE id=1").fetchone()[0]
    assert first["reprint_count"] == second["reprint_count"] == 1
    assert second["idempotent_replay"] is True
    assert count == 1


def test_failed_print_does_not_change_ticket_or_audit(db):
    with pytest.raises(TicketLookupError) as error:
        reprint_ticket(
            db, CASHIER, "TKT-001", "REQ-FAIL", printer_success=False, now_ms=5000
        )
    assert error.value.code == "PRINT_FAILED"
    ticket = db.execute(
        "SELECT printed_at, reprint_count, status FROM tickets WHERE id=1"
    ).fetchone()
    assert ticket["printed_at"] is None
    assert ticket["reprint_count"] == 0
    assert ticket["status"] == "VALID"
    assert db.execute("SELECT COUNT(*) FROM audit_events").fetchone()[0] == 0


def test_invalid_ticket_cannot_be_reprinted(db):
    db.execute(
        "UPDATE tickets SET status='REFUNDED', invalidated_at=3000 WHERE id=1"
    )
    with pytest.raises(TicketLookupError) as error:
        reprint_ticket(db, CASHIER, "TKT-001", "REQ-REFUNDED", now_ms=5000)
    assert error.value.code == "TICKET_NOT_REPRINTABLE"
    assert db.execute("SELECT reprint_count FROM tickets WHERE id=1").fetchone()[0] == 0


def test_reprint_requires_authentication(db):
    with pytest.raises(TicketLookupError) as error:
        reprint_ticket(db, None, "TKT-001", "REQ-UNAUTH", now_ms=5000)
    assert error.value.code == "UNAUTHORIZED"


def test_http_routes(db):
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["TICKET_LOOKUP_DB_CONN_PROVIDER"] = lambda: db
    app.config["CURRENT_ACTOR_PROVIDER"] = lambda: CASHIER
    app.register_blueprint(ticket_lookup_bp)
    client = app.test_client()

    shows = client.get("/api/lookup/showtimes")
    assert shows.status_code == 200
    assert len(shows.get_json()["showtimes"]) == 1

    lookup = client.get("/api/lookup/tickets?ticket_code=TKT-001")
    assert lookup.status_code == 200
    assert lookup.get_json()["tickets"][0]["ticket_code"] == "TKT-001"

    printed = client.post(
        "/api/lookup/tickets/reprint",
        json={"ticket_code": "TKT-001", "request_code": "HTTP-REQ-1", "now_ms": 7000},
    )
    assert printed.status_code == 200
    assert printed.get_json()["reprint_count"] == 1
