from __future__ import annotations

import sqlite3
from typing import Any


def _dict_rows(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]


def list_published_showtimes(
    conn: sqlite3.Connection,
    film_id: int | None = None,
    date_from_ms: int | None = None,
    date_to_ms: int | None = None,
    show_id: int | None = None,
) -> list[dict[str, Any]]:
    """Read only published showtimes; date bounds apply to start_at, inclusively."""
    sql = """
        SELECT id AS show_id, film_id, room_id, film_title, room_name,
               start_at, end_at, price_vnd, state, revision, published_at
        FROM showtimes
        WHERE state = 'PUBLISHED'
    """
    params: list[Any] = []
    if film_id is not None:
        sql += " AND film_id = ?"
        params.append(film_id)
    if date_from_ms is not None:
        sql += " AND start_at >= ?"
        params.append(date_from_ms)
    if date_to_ms is not None:
        sql += " AND start_at <= ?"
        params.append(date_to_ms)
    if show_id is not None:
        sql += " AND id = ?"
        params.append(show_id)
    sql += " ORDER BY start_at ASC, id ASC"
    return _dict_rows(conn.execute(sql, params).fetchall())


def find_ticket_by_code(conn: sqlite3.Connection, ticket_code: str):
    return conn.execute(
        """
        SELECT t.id, t.code AS ticket_code, t.order_id, t.original_order_id,
               t.show_id, t.seat_id, t.price_vnd, t.status, t.issued_at,
               t.invalidated_at, t.printed_at, t.checked_in_at, t.reprint_count,
               t.replaces_ticket_id,
               s.film_title, s.room_name, s.start_at, s.end_at,
               ss.seat_label,
               bo.code AS original_order_code,
               pe.transaction_code
        FROM tickets t
        JOIN showtimes s ON s.id = t.show_id
        LEFT JOIN showtime_seats ss
          ON ss.show_id = t.show_id AND ss.seat_id = t.seat_id
        JOIN booking_orders bo ON bo.id = t.original_order_id
        LEFT JOIN payment_events pe
          ON pe.order_id = t.original_order_id AND pe.outcome = 'APPROVED'
        WHERE t.code = ?
        ORDER BY pe.id DESC
        LIMIT 1
        """,
        (ticket_code,),
    ).fetchone()


def find_tickets_by_transaction_code(conn: sqlite3.Connection, transaction_code: str):
    payment = conn.execute(
        """
        SELECT order_id
        FROM payment_events
        WHERE transaction_code = ? AND outcome = 'APPROVED'
        """,
        (transaction_code,),
    ).fetchone()
    if payment is None:
        return []
    # original_order_id deliberately returns the original and replacement tickets
    # belonging to the same original purchase.
    rows = conn.execute(
        """
        SELECT t.id, t.code AS ticket_code, t.order_id, t.original_order_id,
               t.show_id, t.seat_id, t.price_vnd, t.status, t.issued_at,
               t.invalidated_at, t.printed_at, t.checked_in_at, t.reprint_count,
               t.replaces_ticket_id,
               s.film_title, s.room_name, s.start_at, s.end_at,
               ss.seat_label,
               bo.code AS original_order_code,
               ? AS transaction_code
        FROM tickets t
        JOIN showtimes s ON s.id = t.show_id
        LEFT JOIN showtime_seats ss
          ON ss.show_id = t.show_id AND ss.seat_id = t.seat_id
        JOIN booking_orders bo ON bo.id = t.original_order_id
        WHERE t.original_order_id = ?
        ORDER BY t.issued_at ASC, t.id ASC
        """,
        (transaction_code, payment["order_id"]),
    ).fetchall()
    return _dict_rows(rows)


def get_reprint_audit_by_request_code(conn: sqlite3.Connection, request_code: str):
    return conn.execute(
        """
        SELECT action, entity_type, entity_code, outcome, happened_at, reprint_count
        FROM audit_events
        WHERE request_code = ?
        """,
        (request_code,),
    ).fetchone()


def insert_reprint_audit(
    conn: sqlite3.Connection,
    actor_id: int,
    ticket_code: str,
    request_code: str,
    happened_at: int,
    reprint_count: int,
) -> None:
    conn.execute(
        """
        INSERT INTO audit_events (
            happened_at, actor_id, source, action, entity_type, entity_code,
            outcome, request_code, reprint_count
        )
        VALUES (?, ?, 'USER', 'REPRINT_TICKET', 'TICKET', ?, 'SUCCESS', ?, ?)
        """,
        (happened_at, actor_id, ticket_code, request_code, reprint_count),
    )


def update_ticket_after_reprint(
    conn: sqlite3.Connection, ticket_id: int, happened_at: int
) -> int:
    conn.execute(
        """
        UPDATE tickets
        SET printed_at = COALESCE(printed_at, ?),
            reprint_count = reprint_count + 1
        WHERE id = ? AND status = 'VALID'
        """,
        (happened_at, ticket_id),
    )
    row = conn.execute(
        "SELECT reprint_count FROM tickets WHERE id = ?",
        (ticket_id,),
    ).fetchone()
    return int(row["reprint_count"])
