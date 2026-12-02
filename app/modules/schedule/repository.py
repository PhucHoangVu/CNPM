from __future__ import annotations

import logging
import sqlite3
import time
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_BUFFER_MS = 900_000

_ALLOWED_SHOWTIME_UPDATE_FIELDS = frozenset(
    {
        "film_id",
        "room_id",
        "start_at",
        "end_at",
        "state",
        "film_title",
        "room_name",
        "price_vnd",
        "published_at",
        "cancelled_at",
    }
)


def _prepare_conn(conn: sqlite3.Connection) -> None:
    if conn.row_factory is not sqlite3.Row:
        conn.row_factory = sqlite3.Row


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


def get_film(conn: sqlite3.Connection, film_id: int) -> dict[str, Any] | None:
    """Fetch a single film record by ID."""
    _prepare_conn(conn)
    row = conn.execute(
        "SELECT id, title, duration_min, is_listed FROM films WHERE id = ?",
        (film_id,),
    ).fetchone()
    return _row_to_dict(row)


def get_room(conn: sqlite3.Connection, room_id: int) -> dict[str, Any] | None:
    """Fetch a single room record by ID."""
    _prepare_conn(conn)
    row = conn.execute(
        "SELECT id, name, is_active FROM rooms WHERE id = ?",
        (room_id,),
    ).fetchone()
    return _row_to_dict(row)


def list_active_seats_by_room(
    conn: sqlite3.Connection, room_id: int
) -> list[dict[str, Any]]:
    """Return all enabled seats for a room ordered by seat ID."""
    _prepare_conn(conn)
    rows = conn.execute(
        """
        SELECT id, room_id, label, is_enabled
        FROM seats
        WHERE room_id = ? AND is_enabled = 1
        ORDER BY id ASC
        """,
        (room_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def get_showtime(conn: sqlite3.Connection, show_id: int) -> dict[str, Any] | None:
    """Fetch a showtime record by ID."""
    _prepare_conn(conn)
    row = conn.execute(
        """
        SELECT id, film_id, room_id, start_at, end_at, state, film_title, room_name,
               price_vnd, revision, published_at, cancelled_at
        FROM showtimes
        WHERE id = ?
        """,
        (show_id,),
    ).fetchone()
    return _row_to_dict(row)


def find_conflicting_showtimes(
    conn: sqlite3.Connection,
    room_id: int,
    start_at: int,
    end_at: int,
    exclude_show_id: int | None = None,
    buffer_ms: int = DEFAULT_BUFFER_MS,
) -> list[dict[str, Any]]:
    """Find non-cancelled showtimes in the same room violating the cleaning buffer."""
    _prepare_conn(conn)
    sql = """
        SELECT id, film_id, room_id, start_at, end_at, state, film_title, room_name,
               price_vnd, revision, published_at, cancelled_at
        FROM showtimes
        WHERE room_id = ?
          AND state != 'CANCELLED'
          AND start_at < (? + ?)
          AND ? < (end_at + ?)
    """
    params: list[Any] = [room_id, end_at, buffer_ms, start_at, buffer_ms]
    if exclude_show_id is not None:
        sql += " AND id != ?"
        params.append(exclude_show_id)
    sql += " ORDER BY start_at ASC, id ASC"

    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def insert_showtime(
    conn: sqlite3.Connection,
    film_id: int,
    room_id: int,
    start_at: int,
    end_at: int,
    price_vnd: int,
    film_title: str,
    room_name: str,
) -> int:
    """Insert a new DRAFT showtime at revision 1 and return its ID."""
    _prepare_conn(conn)
    cursor = conn.execute(
        """
        INSERT INTO showtimes (
            film_id, room_id, start_at, end_at, state, film_title, room_name,
            price_vnd, revision, published_at, cancelled_at
        )
        VALUES (?, ?, ?, ?, 'DRAFT', ?, ?, ?, 1, NULL, NULL)
        """,
        (film_id, room_id, start_at, end_at, film_title, room_name, price_vnd),
    )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)


def update_showtime_row(
    conn: sqlite3.Connection,
    show_id: int,
    expected_revision: int,
    fields: dict[str, Any],
) -> int:
    """Update allowed showtime fields using optimistic concurrency on revision."""
    _prepare_conn(conn)
    invalid_keys = set(fields.keys()) - _ALLOWED_SHOWTIME_UPDATE_FIELDS
    if invalid_keys:
        raise ValueError(f"Unsupported showtime update columns: {sorted(invalid_keys)}")

    set_clauses = [f"{col} = ?" for col in fields]
    set_clauses.append("revision = revision + 1")
    params: list[Any] = list(fields.values())
    params.extend([show_id, expected_revision])

    sql = f"UPDATE showtimes SET {', '.join(set_clauses)} WHERE id = ? AND revision = ?"
    cursor = conn.execute(sql, params)
    return cursor.rowcount


def snapshot_showtime_seats(
    conn: sqlite3.Connection, show_id: int, room_id: int
) -> int:
    """Copy all currently enabled seats of the room into showtime_seats."""
    _prepare_conn(conn)
    cursor = conn.execute(
        """
        INSERT INTO showtime_seats (show_id, seat_id, room_id, seat_label)
        SELECT ?, id, room_id, label
        FROM seats
        WHERE room_id = ? AND is_enabled = 1
        ORDER BY id ASC
        """,
        (show_id, room_id),
    )
    return cursor.rowcount


def count_booking_orders_for_showtime(
    conn: sqlite3.Connection, show_id: int
) -> int:
    """Count booking orders referencing a given showtime."""
    _prepare_conn(conn)
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM booking_orders WHERE show_id = ?",
        (show_id,),
    ).fetchone()
    return int(row["cnt"]) if row is not None else 0


def delete_showtime_seats(conn: sqlite3.Connection, show_id: int) -> int:
    """Delete seat snapshots for a showtime (used only before orders exist)."""
    _prepare_conn(conn)
    cursor = conn.execute(
        "DELETE FROM showtime_seats WHERE show_id = ?",
        (show_id,),
    )
    return cursor.rowcount


def count_valid_tickets(conn: sqlite3.Connection, show_id: int) -> int:
    """Count issued tickets in VALID status for the given showtime."""
    _prepare_conn(conn)
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM tickets WHERE show_id = ? AND status = 'VALID'",
        (show_id,),
    ).fetchone()
    return int(row["cnt"]) if row is not None else 0


def count_tickets_for_showtime(conn: sqlite3.Connection, show_id: int) -> int:
    """Count all tickets ever issued for the showtime regardless of status."""
    _prepare_conn(conn)
    row = conn.execute(
        "SELECT COUNT(*) AS cnt FROM tickets WHERE show_id = ?",
        (show_id,),
    ).fetchone()
    return int(row["cnt"]) if row is not None else 0


def mark_tickets_needs_refund_or_exchange(
    conn: sqlite3.Connection, show_id: int, now_ms: int
) -> int:
    """Transition VALID tickets of a cancelled showtime to NEEDS_REFUND_OR_EXCHANGE."""
    _prepare_conn(conn)
    # Schema CHECK requires invalidated_at >= issued_at whenever status <> 'VALID'.
    cursor = conn.execute(
        """
        UPDATE tickets
        SET status = 'NEEDS_REFUND_OR_EXCHANGE',
            invalidated_at = CASE WHEN ? >= issued_at THEN ? ELSE issued_at END
        WHERE show_id = ? AND status = 'VALID'
        """,
        (now_ms, now_ms, show_id),
    )
    return cursor.rowcount


def close_open_holds_for_showtime(
    conn: sqlite3.Connection, show_id: int, now_ms: int
) -> int:
    """Release active seat holds and void HELD booking orders for a showtime."""
    _prepare_conn(conn)
    _ = now_ms
    cur_holds = conn.execute(
        "DELETE FROM seat_holds WHERE show_id = ?",
        (show_id,),
    )
    conn.execute(
        "UPDATE booking_orders SET state = 'VOID' WHERE show_id = ? AND state = 'HELD'",
        (show_id,),
    )
    return cur_holds.rowcount


def list_published_showtimes(
    conn: sqlite3.Connection,
    film_id: int | None = None,
    date_from_ms: int | None = None,
    date_to_ms: int | None = None,
    show_id: int | None = None,
) -> list[dict[str, Any]]:
    """List published showtimes optionally filtered by film, time range, and show ID."""
    _prepare_conn(conn)
    clauses = ["state = 'PUBLISHED'"]
    params: list[Any] = []

    if film_id is not None:
        clauses.append("film_id = ?")
        params.append(film_id)
    if date_from_ms is not None:
        clauses.append("start_at >= ?")
        params.append(date_from_ms)
    if date_to_ms is not None:
        clauses.append("start_at <= ?")
        params.append(date_to_ms)
    if show_id is not None:
        clauses.append("id = ?")
        params.append(show_id)

    sql = f"""
        SELECT id, film_id, room_id, start_at, end_at, state, film_title, room_name,
               price_vnd, revision, published_at, cancelled_at
        FROM showtimes
        WHERE {' AND '.join(clauses)}
        ORDER BY start_at ASC, id ASC
    """
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def insert_audit_event(
    conn: sqlite3.Connection,
    actor_id: int | None,
    action: str,
    target_type: str,
    target_id: str | int,
    result: str,
    details: dict[str, Any] | None = None,
    now_ms: int | None = None,
    source: str | None = None,
    request_code: str | None = None,
    reprint_count: int | None = None,
) -> int:
    """Insert an audit trail entry matching the audit_events schema."""
    _prepare_conn(conn)
    happened_at = now_ms if now_ms is not None else int(time.time() * 1000)
    event_source = (
        source if source is not None else ("USER" if actor_id is not None else "SYSTEM")
    )
    cursor = conn.execute(
        """
        INSERT INTO audit_events (
            happened_at, actor_id, source, action, entity_type, entity_code,
            outcome, request_code, reprint_count
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            happened_at,
            actor_id,
            event_source,
            action,
            target_type,
            str(target_id),
            result,
            request_code,
            reprint_count,
        ),
    )
    if details:
        logger.info(
            "audit_event action=%s entity=%s:%s outcome=%s details=%s",
            action,
            target_type,
            target_id,
            result,
            details,
        )
    assert cursor.lastrowid is not None
    return int(cursor.lastrowid)
