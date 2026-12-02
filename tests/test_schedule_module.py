from __future__ import annotations

import sqlite3
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pytest
from flask import Flask

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from app.modules.schedule import (  # noqa: E402
    BUFFER_MS,
    Actor,
    ScheduleError,
    cancel_showtime,
    create_showtime,
    get_published_schedule,
    get_showtime_for_booking,
    open_db_connection,
    publish_showtime,
    schedule_bp,
    update_showtime,
)

SCHEMA_PATH = REPO_ROOT / "db" / "schema.sql"

T_18_00 = int(datetime(2026, 12, 10, 18, 0, 0, tzinfo=timezone.utc).timestamp() * 1000)
T_20_00 = T_18_00 + 120 * 60_000
T_20_14 = T_20_00 + 14 * 60_000
T_20_15 = T_20_00 + 15 * 60_000


def _seed_database(conn: sqlite3.Connection) -> dict[str, Any]:
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn.executescript(schema_sql)
    # Re-assert connection pragmas after executescript resets state if needed.
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")

    conn.execute("BEGIN IMMEDIATE")
    accounts = [
        ("admin_user", "hash_admin", "ADMIN"),
        ("scheduler_user", "hash_sched", "SCHEDULER"),
        ("manager_user", "hash_mgr", "MANAGER"),
        ("cashier_user", "hash_cash", "CASHIER"),
        ("customer_user", "hash_cust", "CUSTOMER"),
    ]
    actor_map: dict[str, Actor] = {}
    for username, pwd_hash, role in accounts:
        cur = conn.execute(
            "INSERT INTO accounts (username, password_hash, role, is_active) VALUES (?, ?, ?, 1)",
            (username, pwd_hash, role),
        )
        actor_map[role] = Actor(id=int(cur.lastrowid), role=role, username=username)

    cur_f1 = conn.execute(
        "INSERT INTO films (title, duration_min, is_listed) VALUES (?, ?, 1)",
        ("Phim Hanh Dong", 120),
    )
    listed_film_id = int(cur_f1.lastrowid)

    cur_f2 = conn.execute(
        "INSERT INTO films (title, duration_min, is_listed) VALUES (?, ?, 0)",
        ("Phim Ngung Chieu", 120),
    )
    unlisted_film_id = int(cur_f2.lastrowid)

    cur_room = conn.execute(
        "INSERT INTO rooms (name, is_active) VALUES (?, 1)",
        ("Phong 01",),
    )
    room_id = int(cur_room.lastrowid)

    seat_ids: list[int] = []
    for idx in range(1, 11):
        cur_seat = conn.execute(
            "INSERT INTO seats (room_id, label, is_enabled) VALUES (?, ?, 1)",
            (room_id, f"A{idx}"),
        )
        seat_ids.append(int(cur_seat.lastrowid))

    conn.execute("COMMIT")

    return {
        "actors": actor_map,
        "listed_film_id": listed_film_id,
        "unlisted_film_id": unlisted_film_id,
        "room_id": room_id,
        "seat_ids": seat_ids,
    }


@pytest.fixture()
def db_env(tmp_path: Path) -> dict[str, Any]:
    db_path = tmp_path / "test_cinema.db"
    conn = open_db_connection(str(db_path))
    seed = _seed_database(conn)
    seed["db_path"] = db_path
    seed["conn"] = conn
    try:
        yield seed
    finally:
        conn.close()


def test_create_showtime_success(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    res = create_showtime(
        conn,
        scheduler,
        film_id=film_id,
        room_id=room_id,
        start_at=T_18_00,
        price_vnd=85_000,
        now_ms=T_18_00 - 1_000_000,
    )

    assert res["state"] == "DRAFT"
    assert res["revision"] == 1
    assert res["start_at"] == T_18_00
    assert res["end_at"] == T_18_00 + 120 * 60_000
    assert res["price_vnd"] == 85_000

    audit = conn.execute(
        """
        SELECT actor_id, source, action, entity_type, entity_code, outcome
        FROM audit_events
        WHERE entity_type = 'SHOWTIME' AND entity_code = ?
        """,
        (str(res["show_id"]),),
    ).fetchone()
    assert audit is not None
    assert audit["actor_id"] == scheduler.id
    assert audit["source"] == "USER"
    assert audit["action"] == "CREATE_SHOWTIME"
    assert audit["outcome"] == "SUCCESS"


def test_buffer_boundary_14min_conflict(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    first = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=90_000
    )
    assert first["end_at"] == T_20_00
    assert T_20_14 - T_20_00 == 840_000 < BUFFER_MS

    with pytest.raises(ScheduleError) as exc_info:
        create_showtime(
            conn,
            scheduler,
            film_id=film_id,
            room_id=room_id,
            start_at=T_20_14,
            price_vnd=90_000,
        )

    assert exc_info.value.code == "SCHEDULE_CONFLICT"
    assert exc_info.value.http_status == 409
    count = conn.execute("SELECT COUNT(*) FROM showtimes").fetchone()[0]
    assert count == 1


def test_buffer_boundary_15min_valid(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    first = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=90_000
    )
    assert first["end_at"] == T_20_00
    assert T_20_15 - T_20_00 == 900_000 == BUFFER_MS

    second = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_20_15, price_vnd=95_000
    )
    assert second["state"] == "DRAFT"
    assert second["start_at"] == T_20_15
    assert second["end_at"] == T_20_15 + 120 * 60_000


def test_publish_rechecks_updated_film_duration(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    s1 = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=80_000
    )
    create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_20_15, price_vnd=80_000
    )

    conn.execute("BEGIN IMMEDIATE")
    conn.execute("UPDATE films SET duration_min = 125 WHERE id = ?", (film_id,))
    conn.execute("COMMIT")

    with pytest.raises(ScheduleError) as exc_info:
        publish_showtime(
            conn,
            scheduler,
            show_id=s1["show_id"],
            revision=s1["revision"],
            now_ms=T_18_00 - 500_000,
        )

    assert exc_info.value.code == "SCHEDULE_CONFLICT"
    assert exc_info.value.http_status == 409

    row = conn.execute(
        "SELECT state, revision, end_at, published_at FROM showtimes WHERE id = ?",
        (s1["show_id"],),
    ).fetchone()
    assert row["state"] == "DRAFT"
    assert row["revision"] == 1
    assert row["end_at"] == T_20_00
    assert row["published_at"] is None

    seats_count = conn.execute(
        "SELECT COUNT(*) FROM showtime_seats WHERE show_id = ?",
        (s1["show_id"],),
    ).fetchone()[0]
    assert seats_count == 0


def test_publish_snapshots_showtime_seats(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    draft = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=100_000
    )
    pub = publish_showtime(
        conn,
        scheduler,
        show_id=draft["show_id"],
        revision=draft["revision"],
        now_ms=T_18_00 - 300_000,
    )

    assert pub["state"] == "PUBLISHED"
    assert pub["revision"] == 2
    assert pub["seat_count"] == 10

    snapshot_before = conn.execute(
        "SELECT seat_id, seat_label FROM showtime_seats WHERE show_id = ? ORDER BY seat_id ASC",
        (draft["show_id"],),
    ).fetchall()
    assert len(snapshot_before) == 10

    # Mutate master seats after publishing; snapshot must remain isolated.
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "UPDATE seats SET is_enabled = 0 WHERE room_id = ? AND label = 'A1'",
        (room_id,),
    )
    conn.execute(
        "UPDATE seats SET label = 'Z99' WHERE room_id = ? AND label = 'A2'",
        (room_id,),
    )
    conn.execute(
        "INSERT INTO seats (room_id, label, is_enabled) VALUES (?, 'A11', 1)",
        (room_id,),
    )
    conn.execute("COMMIT")

    snapshot_after = conn.execute(
        "SELECT seat_id, seat_label FROM showtime_seats WHERE show_id = ? ORDER BY seat_id ASC",
        (draft["show_id"],),
    ).fetchall()
    assert [(r["seat_id"], r["seat_label"]) for r in snapshot_after] == [
        (r["seat_id"], r["seat_label"]) for r in snapshot_before
    ]
    assert [r["seat_label"] for r in snapshot_after] == [f"A{i}" for i in range(1, 11)]

    published_list = get_published_schedule(conn, film_id=film_id)
    assert len(published_list) == 1
    assert published_list[0]["show_id"] == draft["show_id"]

    booking_info = get_showtime_for_booking(conn, draft["show_id"])
    assert booking_info == {
        "show_id": draft["show_id"],
        "state": "PUBLISHED",
        "start_at": T_18_00,
        "end_at": T_20_00,
        "price_vnd": 100_000,
        "room_id": room_id,
        "film_id": film_id,
    }


def test_stale_revision_rejected(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    draft = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=80_000
    )
    updated = update_showtime(
        conn,
        scheduler,
        show_id=draft["show_id"],
        revision=1,
        price_vnd=95_000,
    )
    assert updated["revision"] == 2

    with pytest.raises(ScheduleError) as upd_exc:
        update_showtime(
            conn,
            scheduler,
            show_id=draft["show_id"],
            revision=1,
            price_vnd=99_000,
        )
    assert upd_exc.value.code == "STALE_REVISION"
    assert upd_exc.value.http_status == 409

    with pytest.raises(ScheduleError) as pub_exc:
        publish_showtime(
            conn,
            scheduler,
            show_id=draft["show_id"],
            revision=1,
        )
    assert pub_exc.value.code == "STALE_REVISION"
    assert pub_exc.value.http_status == 409

    row = conn.execute(
        "SELECT revision, price_vnd, state FROM showtimes WHERE id = ?",
        (draft["show_id"],),
    ).fetchone()
    assert row["revision"] == 2
    assert row["price_vnd"] == 95_000
    assert row["state"] == "DRAFT"


def test_concurrent_conflicting_writes(db_env: dict[str, Any]) -> None:
    db_path: Path = db_env["db_path"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]
    conn: sqlite3.Connection = db_env["conn"]

    barrier = threading.Barrier(2)

    def _worker() -> dict[str, Any]:
        worker_conn = open_db_connection(str(db_path))
        try:
            barrier.wait(timeout=5.0)
            return create_showtime(
                worker_conn,
                scheduler,
                film_id=film_id,
                room_id=room_id,
                start_at=T_18_00,
                price_vnd=90_000,
            )
        finally:
            worker_conn.close()

    successes: list[dict[str, Any]] = []
    conflicts: list[ScheduleError] = []

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(_worker), executor.submit(_worker)]
        for fut in futures:
            try:
                successes.append(fut.result())
            except ScheduleError as err:
                conflicts.append(err)

    assert len(successes) == 1
    assert len(conflicts) == 1
    assert conflicts[0].code == "SCHEDULE_CONFLICT"
    assert conflicts[0].http_status == 409

    total_rows = conn.execute("SELECT COUNT(*) FROM showtimes").fetchone()[0]
    assert total_rows == 1


def test_cancel_published_showtime_with_valid_tickets(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    manager: Actor = db_env["actors"]["MANAGER"]
    customer: Actor = db_env["actors"]["CUSTOMER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]
    seat_ids: list[int] = db_env["seat_ids"]

    t_pub = T_18_00 - 1_000_000
    t_order = t_pub + 10_000
    t_cancel = t_pub + 50_000

    draft = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=80_000
    )
    pub = publish_showtime(
        conn, scheduler, show_id=draft["show_id"], revision=draft["revision"], now_ms=t_pub
    )
    show_id = pub["show_id"]

    conn.execute("BEGIN IMMEDIATE")
    # 1. PAID order -> VALID ticket (no hold row, per tickets_require_released_hold trigger).
    cur_paid = conn.execute(
        """
        INSERT INTO booking_orders (code, show_id, actor_id, channel, kind, state, held_at, expires_at)
        VALUES (?, ?, ?, 'ONLINE', 'SALE', 'PAID', ?, ?)
        """,
        ("ORD-PAID-001", show_id, customer.id, t_order, t_order + 600_000),
    )
    paid_order_id = int(cur_paid.lastrowid)
    conn.execute(
        """
        INSERT INTO order_items (order_id, show_id, seat_id, position, price_vnd)
        VALUES (?, ?, ?, 1, 80000)
        """,
        (paid_order_id, show_id, seat_ids[0]),
    )
    cur_ticket = conn.execute(
        """
        INSERT INTO tickets (
            code, order_id, original_order_id, show_id, seat_id, price_vnd, status, issued_at
        )
        VALUES (?, ?, ?, ?, ?, 80000, 'VALID', ?)
        """,
        ("TKT-VALID-001", paid_order_id, paid_order_id, show_id, seat_ids[0], t_order),
    )
    ticket_id = int(cur_ticket.lastrowid)

    # 2. HELD order + seat_holds record on another seat.
    cur_held = conn.execute(
        """
        INSERT INTO booking_orders (code, show_id, actor_id, channel, kind, state, held_at, expires_at)
        VALUES (?, ?, ?, 'COUNTER', 'SALE', 'HELD', ?, ?)
        """,
        ("ORD-HELD-001", show_id, customer.id, t_order, t_order + 300_000),
    )
    held_order_id = int(cur_held.lastrowid)
    conn.execute(
        """
        INSERT INTO order_items (order_id, show_id, seat_id, position, price_vnd)
        VALUES (?, ?, ?, 1, 80000)
        """,
        (held_order_id, show_id, seat_ids[1]),
    )
    conn.execute(
        "INSERT INTO seat_holds (show_id, seat_id, order_id) VALUES (?, ?, ?)",
        (show_id, seat_ids[1], held_order_id),
    )
    conn.execute("COMMIT")

    # SCHEDULER must be forbidden when VALID tickets exist.
    with pytest.raises(ScheduleError) as sched_exc:
        cancel_showtime(
            conn,
            scheduler,
            show_id=show_id,
            revision=pub["revision"],
            reason="Bao tri may chieu",
            now_ms=t_cancel,
        )
    assert sched_exc.value.code == "FORBIDDEN"
    assert sched_exc.value.http_status == 403

    show_unchanged = conn.execute(
        "SELECT state, revision FROM showtimes WHERE id = ?", (show_id,)
    ).fetchone()
    assert show_unchanged["state"] == "PUBLISHED"
    assert show_unchanged["revision"] == 2
    ticket_unchanged = conn.execute(
        "SELECT status FROM tickets WHERE id = ?", (ticket_id,)
    ).fetchone()
    assert ticket_unchanged["status"] == "VALID"

    # MANAGER can cancel published showtime with VALID tickets.
    cancelled = cancel_showtime(
        conn,
        manager,
        show_id=show_id,
        revision=pub["revision"],
        reason="Su co ky thuat phong chieu",
        now_ms=t_cancel,
    )
    assert cancelled == {
        "show_id": show_id,
        "state": "CANCELLED",
        "revision": 3,
        "affected_tickets": 1,
    }

    show_after = conn.execute(
        "SELECT state, revision, cancelled_at FROM showtimes WHERE id = ?",
        (show_id,),
    ).fetchone()
    assert show_after["state"] == "CANCELLED"
    assert show_after["revision"] == 3
    assert show_after["cancelled_at"] == t_cancel

    ticket_after = conn.execute(
        "SELECT status, invalidated_at FROM tickets WHERE id = ?", (ticket_id,)
    ).fetchone()
    assert ticket_after["status"] == "NEEDS_REFUND_OR_EXCHANGE"
    assert ticket_after["invalidated_at"] == t_cancel

    holds_left = conn.execute(
        "SELECT COUNT(*) FROM seat_holds WHERE show_id = ?", (show_id,)
    ).fetchone()[0]
    assert holds_left == 0

    held_order_after = conn.execute(
        "SELECT state FROM booking_orders WHERE id = ?", (held_order_id,)
    ).fetchone()
    assert held_order_after["state"] == "VOID"

    audit = conn.execute(
        """
        SELECT actor_id, action, outcome
        FROM audit_events
        WHERE entity_type = 'SHOWTIME' AND entity_code = ? AND action = 'CANCEL_SHOWTIME'
        """,
        (str(show_id),),
    ).fetchone()
    assert audit is not None
    assert audit["actor_id"] == manager.id
    assert audit["outcome"] == "SUCCESS"


def test_unlisted_film_and_auth_checks(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    db_path: Path = db_env["db_path"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    customer: Actor = db_env["actors"]["CUSTOMER"]
    cashier: Actor = db_env["actors"]["CASHIER"]
    unlisted_film_id: int = db_env["unlisted_film_id"]
    listed_film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    # Unlisted film at service level -> 400 INVALID_INPUT.
    with pytest.raises(ScheduleError) as unlisted_exc:
        create_showtime(
            conn,
            scheduler,
            film_id=unlisted_film_id,
            room_id=room_id,
            start_at=T_18_00,
            price_vnd=80_000,
        )
    assert unlisted_exc.value.code == "INVALID_INPUT"
    assert unlisted_exc.value.http_status == 400

    # Flask HTTP checks.
    active_actor: dict[str, Any] = {"actor": None}
    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["DATABASE"] = str(db_path)
    app.config["CURRENT_ACTOR_PROVIDER"] = lambda: active_actor["actor"]
    app.register_blueprint(schedule_bp)

    client = app.test_client()
    payload = {
        "film_id": listed_film_id,
        "room_id": room_id,
        "start_at": T_18_00,
        "price_vnd": 80_000,
    }

    # Unauthenticated -> 401 UNAUTHORIZED.
    resp_unauth = client.post("/api/showtimes", json=payload)
    assert resp_unauth.status_code == 401
    assert resp_unauth.get_json()["error"] == "UNAUTHORIZED"

    # CUSTOMER -> 403 FORBIDDEN.
    active_actor["actor"] = customer
    resp_cust = client.post("/api/showtimes", json=payload)
    assert resp_cust.status_code == 403
    assert resp_cust.get_json()["error"] == "FORBIDDEN"

    # CASHIER -> 403 FORBIDDEN.
    active_actor["actor"] = cashier
    resp_cash = client.post("/api/showtimes", json=payload)
    assert resp_cash.status_code == 403
    assert resp_cash.get_json()["error"] == "FORBIDDEN"

    # Ensure rejected operations did not mutate showtimes table.
    count_after_reject = conn.execute("SELECT COUNT(*) FROM showtimes").fetchone()[0]
    assert count_after_reject == 0

    # Verify Flask happy path with SCHEDULER.
    active_actor["actor"] = scheduler
    resp_create = client.post("/api/showtimes", json=payload)
    assert resp_create.status_code == 201
    created_data = resp_create.get_json()
    show_id = created_data["show_id"]
    assert created_data["state"] == "DRAFT"

    resp_upd = client.put(
        f"/api/showtimes/{show_id}",
        json={"revision": created_data["revision"], "price_vnd": 95_000},
    )
    assert resp_upd.status_code == 200
    upd_data = resp_upd.get_json()
    assert upd_data["revision"] == 2
    assert upd_data["price_vnd"] == 95_000

    resp_pub = client.post(
        f"/api/showtimes/{show_id}/publish",
        json={"revision": upd_data["revision"]},
    )
    assert resp_pub.status_code == 200
    pub_data = resp_pub.get_json()
    assert pub_data["state"] == "PUBLISHED"
    assert pub_data["seat_count"] == 10

    resp_list = client.get(f"/api/showtimes/published?film_id={listed_film_id}")
    assert resp_list.status_code == 200
    items = resp_list.get_json()["showtimes"]
    assert len(items) == 1
    assert items[0]["show_id"] == show_id

    resp_cancel = client.post(
        f"/api/showtimes/{show_id}/cancel",
        json={"revision": pub_data["revision"], "reason": "Thay doi lich rap"},
    )
    assert resp_cancel.status_code == 200
    assert resp_cancel.get_json()["state"] == "CANCELLED"


def test_update_showtime_blocks_schedule_change_after_tickets_refunded(
    db_env: dict[str, Any],
) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    customer: Actor = db_env["actors"]["CUSTOMER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]
    seat_ids: list[int] = db_env["seat_ids"]

    t_pub = T_18_00 - 1_000_000
    t_order = t_pub + 10_000
    t_refund = t_order + 5_000

    draft = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=80_000
    )
    pub = publish_showtime(
        conn, scheduler, show_id=draft["show_id"], revision=draft["revision"], now_ms=t_pub
    )
    show_id = pub["show_id"]

    conn.execute("BEGIN IMMEDIATE")
    cur_f2 = conn.execute(
        "INSERT INTO films (title, duration_min, is_listed) VALUES (?, ?, 1)",
        ("Phim Moi", 100),
    )
    film2_id = int(cur_f2.lastrowid)

    cur_r2 = conn.execute(
        "INSERT INTO rooms (name, is_active) VALUES (?, 1)",
        ("Phong 02",),
    )
    room2_id = int(cur_r2.lastrowid)
    conn.execute(
        "INSERT INTO seats (room_id, label, is_enabled) VALUES (?, 'B1', 1)",
        (room2_id,),
    )

    cur_order = conn.execute(
        """
        INSERT INTO booking_orders (code, show_id, actor_id, channel, kind, state, held_at, expires_at)
        VALUES (?, ?, ?, 'ONLINE', 'SALE', 'REFUND_REQUIRED', ?, ?)
        """,
        ("ORD-REF-001", show_id, customer.id, t_order, t_order + 600_000),
    )
    order_id = int(cur_order.lastrowid)
    conn.execute(
        """
        INSERT INTO order_items (order_id, show_id, seat_id, position, price_vnd)
        VALUES (?, ?, ?, 1, 80000)
        """,
        (order_id, show_id, seat_ids[0]),
    )
    conn.execute(
        """
        INSERT INTO tickets (
            code, order_id, original_order_id, show_id, seat_id, price_vnd,
            status, issued_at, invalidated_at
        )
        VALUES (?, ?, ?, ?, ?, 80000, 'REFUNDED', ?, ?)
        """,
        ("TKT-REF-001", order_id, order_id, show_id, seat_ids[0], t_order, t_refund),
    )
    conn.execute("COMMIT")

    # Even with zero VALID tickets remaining, film/room/time cannot be changed.
    for kwargs in (
        {"film_id": film2_id},
        {"start_at": T_18_00 + 600_000},
        {"room_id": room2_id},
    ):
        with pytest.raises(ScheduleError) as exc_info:
            update_showtime(
                conn,
                scheduler,
                show_id=show_id,
                revision=pub["revision"],
                **kwargs,
            )
        assert exc_info.value.code == "INVALID_INPUT"
        assert exc_info.value.http_status == 400

    # Original snapshot fields used for ticket reconciliation remain intact.
    row = conn.execute(
        """
        SELECT film_id, room_id, start_at, end_at, film_title, room_name, revision
        FROM showtimes WHERE id = ?
        """,
        (show_id,),
    ).fetchone()
    assert row["film_id"] == film_id
    assert row["room_id"] == room_id
    assert row["start_at"] == T_18_00
    assert row["end_at"] == T_20_00
    assert row["film_title"] == "Phim Hanh Dong"
    assert row["room_name"] == "Phong 01"
    assert row["revision"] == 2

    # Unsold showtime remains editable per FR-03-04.
    unsold = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_20_15, price_vnd=90_000
    )
    new_start = T_20_15 + 60_000
    updated_unsold = update_showtime(
        conn,
        scheduler,
        show_id=unsold["show_id"],
        revision=unsold["revision"],
        film_id=film2_id,
        start_at=new_start,
    )
    assert updated_unsold["revision"] == 2
    assert updated_unsold["start_at"] == new_start
    assert updated_unsold["end_at"] == new_start + 100 * 60_000


def test_role_permissions_strict_table_4_4_ac17(db_env: dict[str, Any]) -> None:
    conn: sqlite3.Connection = db_env["conn"]
    db_path: Path = db_env["db_path"]
    admin: Actor = db_env["actors"]["ADMIN"]
    scheduler: Actor = db_env["actors"]["SCHEDULER"]
    manager: Actor = db_env["actors"]["MANAGER"]
    film_id: int = db_env["listed_film_id"]
    room_id: int = db_env["room_id"]

    # ADMIN and MANAGER cannot create showtimes.
    for forbidden_actor in (admin, manager):
        with pytest.raises(ScheduleError) as exc_info:
            create_showtime(
                conn,
                forbidden_actor,
                film_id=film_id,
                room_id=room_id,
                start_at=T_18_00,
                price_vnd=80_000,
            )
        assert exc_info.value.code == "FORBIDDEN"
        assert exc_info.value.http_status == 403

    # SCHEDULER creates draft showtime; ADMIN and MANAGER cannot update or publish it.
    draft = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_18_00, price_vnd=80_000
    )
    for forbidden_actor in (admin, manager):
        with pytest.raises(ScheduleError) as upd_exc:
            update_showtime(
                conn,
                forbidden_actor,
                show_id=draft["show_id"],
                revision=draft["revision"],
                price_vnd=85_000,
            )
        assert upd_exc.value.code == "FORBIDDEN"
        assert upd_exc.value.http_status == 403

        with pytest.raises(ScheduleError) as pub_exc:
            publish_showtime(
                conn,
                forbidden_actor,
                show_id=draft["show_id"],
                revision=draft["revision"],
            )
        assert pub_exc.value.code == "FORBIDDEN"
        assert pub_exc.value.http_status == 403

    # ADMIN also cannot cancel published showtimes via service or create via HTTP.
    pub1 = publish_showtime(
        conn, scheduler, show_id=draft["show_id"], revision=draft["revision"]
    )
    with pytest.raises(ScheduleError) as cancel_exc:
        cancel_showtime(
            conn,
            admin,
            show_id=pub1["show_id"],
            revision=pub1["revision"],
            reason="Thu quyen ADMIN",
        )
    assert cancel_exc.value.code == "FORBIDDEN"
    assert cancel_exc.value.http_status == 403

    app = Flask(__name__)
    app.config["TESTING"] = True
    app.config["DATABASE"] = str(db_path)
    app.config["CURRENT_ACTOR_PROVIDER"] = lambda: admin
    app.register_blueprint(schedule_bp)
    resp_admin_http = app.test_client().post(
        "/api/showtimes",
        json={
            "film_id": film_id,
            "room_id": room_id,
            "start_at": T_20_15,
            "price_vnd": 90_000,
        },
    )
    assert resp_admin_http.status_code == 403
    assert resp_admin_http.get_json()["error"] == "FORBIDDEN"

    # MANAGER can cancel a published showtime (with 0 tickets too).
    mgr_cancel = cancel_showtime(
        conn,
        manager,
        show_id=pub1["show_id"],
        revision=pub1["revision"],
        reason="Quan ly huy suat",
    )
    assert mgr_cancel["state"] == "CANCELLED"

    # SCHEDULER can cancel a published showtime that has 0 VALID tickets.
    draft2 = create_showtime(
        conn, scheduler, film_id=film_id, room_id=room_id, start_at=T_20_15, price_vnd=90_000
    )
    pub2 = publish_showtime(
        conn, scheduler, show_id=draft2["show_id"], revision=draft2["revision"]
    )
    sched_cancel = cancel_showtime(
        conn,
        scheduler,
        show_id=pub2["show_id"],
        revision=pub2["revision"],
        reason="Dieu phoi huy suat chua ban ve",
    )
    assert sched_cancel["state"] == "CANCELLED"

