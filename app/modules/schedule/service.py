from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from . import repository
from .exceptions import ScheduleError

BUFFER_MS = 900_000
_T = TypeVar("_T")


@dataclass(frozen=True)
class Actor:
    """Authenticated user context passed to schedule service operations."""

    id: int
    role: str
    username: str = ""
    is_active: int = 1


def _now_ms() -> int:
    return int(time.time() * 1000)


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _require_positive_int(value: Any, field_name: str) -> int:
    if not _is_strict_int(value) or value <= 0:
        raise ScheduleError(
            "INVALID_INPUT",
            f"Trường {field_name} phải là số nguyên dương.",
            400,
        )
    return value


def _require_optional_int(value: Any, field_name: str) -> int | None:
    if value is None:
        return None
    if not _is_strict_int(value):
        raise ScheduleError(
            "INVALID_INPUT",
            f"Trường {field_name} phải là số nguyên.",
            400,
        )
    return value


def _extract_actor(actor: Any) -> Actor:
    if actor is None:
        raise ScheduleError(
            "UNAUTHORIZED",
            "Yêu cầu đăng nhập để thực hiện thao tác.",
            401,
        )

    if isinstance(actor, dict):
        actor_id = actor.get("id")
        role = actor.get("role")
        username = str(actor.get("username", ""))
        is_active = actor.get("is_active", 1)
    else:
        actor_id = getattr(actor, "id", None)
        role = getattr(actor, "role", None)
        username = str(getattr(actor, "username", ""))
        is_active = getattr(actor, "is_active", 1)

    if not _is_strict_int(actor_id) or actor_id <= 0 or not isinstance(role, str) or not role:
        raise ScheduleError(
            "UNAUTHORIZED",
            "Thông tin xác thực người dùng không hợp lệ.",
            401,
        )

    if is_active == 0:
        raise ScheduleError(
            "FORBIDDEN",
            "Tài khoản đã bị vô hiệu hóa.",
            403,
        )

    return Actor(id=actor_id, role=role, username=username, is_active=int(is_active))


def _require_role(actor: Any, allowed_roles: tuple[str, ...]) -> Actor:
    actor_obj = _extract_actor(actor)
    if actor_obj.role not in allowed_roles:
        raise ScheduleError(
            "FORBIDDEN",
            "Tài khoản không có quyền thực hiện thao tác này.",
            403,
        )
    return actor_obj


def _run_in_immediate_tx(conn: sqlite3.Connection, fn: Callable[[], _T]) -> _T:
    if conn.row_factory is not sqlite3.Row:
        conn.row_factory = sqlite3.Row

    started_tx = False
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
        started_tx = True

    try:
        result = fn()
        if started_tx:
            conn.execute("COMMIT")
        return result
    except sqlite3.IntegrityError as exc:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK")
        msg = str(exc)
        if "SCHEDULE_CONFLICT" in msg:
            raise ScheduleError(
                "SCHEDULE_CONFLICT",
                "Suất chiếu xung đột phòng hoặc vi phạm thời gian đệm dọn phòng 15 phút.",
                409,
            ) from exc
        raise ScheduleError(
            "INVALID_INPUT",
            f"Dữ liệu vi phạm ràng buộc cơ sở dữ liệu: {msg}",
            400,
        ) from exc
    except Exception:
        if started_tx and conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def create_showtime(
    conn: sqlite3.Connection,
    actor: Any,
    film_id: int,
    room_id: int,
    start_at: int,
    price_vnd: int,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Create a DRAFT showtime after validating catalog status and room buffer."""
    actor_obj = _require_role(actor, ("SCHEDULER",))
    valid_film_id = _require_positive_int(film_id, "film_id")
    valid_room_id = _require_positive_int(room_id, "room_id")
    valid_start_at = _require_positive_int(start_at, "start_at")
    valid_price_vnd = _require_positive_int(price_vnd, "price_vnd")
    valid_now_ms = (
        _require_positive_int(now_ms, "now_ms") if now_ms is not None else None
    )

    def _tx() -> dict[str, Any]:
        film = repository.get_film(conn, valid_film_id)
        if film is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy phim id={valid_film_id}.",
                404,
            )
        if film["is_listed"] == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phim đã ngừng hiển thị.",
                400,
            )

        room = repository.get_room(conn, valid_room_id)
        if room is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy phòng chiếu id={valid_room_id}.",
                404,
            )
        if room["is_active"] == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phòng chiếu hiện không hoạt động.",
                400,
            )

        end_at = valid_start_at + film["duration_min"] * 60_000
        conflicts = repository.find_conflicting_showtimes(
            conn,
            valid_room_id,
            valid_start_at,
            end_at,
            buffer_ms=BUFFER_MS,
        )
        if conflicts:
            raise ScheduleError(
                "SCHEDULE_CONFLICT",
                "Suất chiếu trùng phòng hoặc vi phạm thời gian đệm dọn phòng tối thiểu 15 phút.",
                409,
                details={"conflict_show_ids": [c["id"] for c in conflicts]},
            )

        show_id = repository.insert_showtime(
            conn,
            film_id=valid_film_id,
            room_id=valid_room_id,
            start_at=valid_start_at,
            end_at=end_at,
            price_vnd=valid_price_vnd,
            film_title=film["title"],
            room_name=room["name"],
        )
        ts = valid_now_ms if valid_now_ms is not None else _now_ms()
        repository.insert_audit_event(
            conn,
            actor_id=actor_obj.id,
            action="CREATE_SHOWTIME",
            target_type="SHOWTIME",
            target_id=show_id,
            result="SUCCESS",
            details={
                "film_id": valid_film_id,
                "room_id": valid_room_id,
                "start_at": valid_start_at,
                "end_at": end_at,
                "price_vnd": valid_price_vnd,
            },
            now_ms=ts,
        )
        return {
            "show_id": show_id,
            "state": "DRAFT",
            "revision": 1,
            "start_at": valid_start_at,
            "end_at": end_at,
            "price_vnd": valid_price_vnd,
        }

    return _run_in_immediate_tx(conn, _tx)


def update_showtime(
    conn: sqlite3.Connection,
    actor: Any,
    show_id: int,
    revision: int,
    film_id: int | None = None,
    room_id: int | None = None,
    start_at: int | None = None,
    price_vnd: int | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Update a showtime with optimistic locking and room/buffer validation."""
    actor_obj = _require_role(actor, ("SCHEDULER",))
    valid_show_id = _require_positive_int(show_id, "show_id")
    valid_revision = _require_positive_int(revision, "revision")
    valid_film_id = (
        _require_positive_int(film_id, "film_id") if film_id is not None else None
    )
    valid_room_id = (
        _require_positive_int(room_id, "room_id") if room_id is not None else None
    )
    valid_start_at = (
        _require_positive_int(start_at, "start_at") if start_at is not None else None
    )
    valid_price_vnd = (
        _require_positive_int(price_vnd, "price_vnd")
        if price_vnd is not None
        else None
    )
    valid_now_ms = (
        _require_positive_int(now_ms, "now_ms") if now_ms is not None else None
    )

    def _tx() -> dict[str, Any]:
        show = repository.get_showtime(conn, valid_show_id)
        if show is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy suất chiếu id={valid_show_id}.",
                404,
            )
        if show["revision"] != valid_revision:
            raise ScheduleError(
                "STALE_REVISION",
                "Phiên bản suất chiếu không khớp với dữ liệu hiện tại.",
                409,
                details={
                    "expected_revision": valid_revision,
                    "current_revision": show["revision"],
                },
            )
        if show["state"] == "CANCELLED":
            raise ScheduleError(
                "INVALID_INPUT",
                "Không thể cập nhật suất chiếu đã hủy.",
                400,
            )

        issued_tickets = repository.count_tickets_for_showtime(conn, valid_show_id)
        changing_schedule = (
            (valid_film_id is not None and valid_film_id != show["film_id"])
            or (valid_room_id is not None and valid_room_id != show["room_id"])
            or (valid_start_at is not None and valid_start_at != show["start_at"])
        )
        if issued_tickets > 0 and changing_schedule:
            raise ScheduleError(
                "INVALID_INPUT",
                "Suất chiếu đã từng phát hành vé không thể sửa phim, phòng hoặc khung giờ chiếu.",
                400,
            )

        new_film_id = valid_film_id if valid_film_id is not None else show["film_id"]
        new_room_id = valid_room_id if valid_room_id is not None else show["room_id"]
        new_start_at = valid_start_at if valid_start_at is not None else show["start_at"]
        new_price_vnd = (
            valid_price_vnd if valid_price_vnd is not None else show["price_vnd"]
        )
        if new_price_vnd <= 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Trường price_vnd phải là số nguyên dương.",
                400,
            )

        film = repository.get_film(conn, new_film_id)
        if film is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy phim id={new_film_id}.",
                404,
            )
        if new_film_id != show["film_id"] and film["is_listed"] == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phim đã ngừng hiển thị.",
                400,
            )

        room = repository.get_room(conn, new_room_id)
        if room is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy phòng chiếu id={new_room_id}.",
                404,
            )
        if room["is_active"] == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phòng chiếu hiện không hoạt động.",
                400,
            )

        new_end_at = (
            show["end_at"]
            if issued_tickets > 0
            else new_start_at + film["duration_min"] * 60_000
        )
        new_film_title = show["film_title"] if issued_tickets > 0 else film["title"]
        new_room_name = show["room_name"] if issued_tickets > 0 else room["name"]

        conflicts = repository.find_conflicting_showtimes(
            conn,
            new_room_id,
            new_start_at,
            new_end_at,
            exclude_show_id=valid_show_id,
            buffer_ms=BUFFER_MS,
        )
        if conflicts:
            raise ScheduleError(
                "SCHEDULE_CONFLICT",
                "Suất chiếu trùng phòng hoặc vi phạm thời gian đệm dọn phòng tối thiểu 15 phút.",
                409,
                details={"conflict_show_ids": [c["id"] for c in conflicts]},
            )

        room_changed_while_published = (
            show["state"] == "PUBLISHED" and new_room_id != show["room_id"]
        )
        if room_changed_while_published:
            if repository.count_booking_orders_for_showtime(conn, valid_show_id) > 0:
                raise ScheduleError(
                    "INVALID_INPUT",
                    "Suất đã phát sinh đơn đặt vé, không thể đổi phòng chiếu.",
                    400,
                )
            if not repository.list_active_seats_by_room(conn, new_room_id):
                raise ScheduleError(
                    "INVALID_INPUT",
                    "Phòng chiếu mới không có ghế khả dụng.",
                    400,
                )
            # showtime_seats references showtimes(id, room_id) without ON UPDATE CASCADE.
            repository.delete_showtime_seats(conn, valid_show_id)

        updated = repository.update_showtime_row(
            conn,
            valid_show_id,
            valid_revision,
            {
                "film_id": new_film_id,
                "room_id": new_room_id,
                "start_at": new_start_at,
                "end_at": new_end_at,
                "film_title": new_film_title,
                "room_name": new_room_name,
                "price_vnd": new_price_vnd,
            },
        )
        if updated == 0:
            raise ScheduleError(
                "STALE_REVISION",
                "Phiên bản suất chiếu không khớp với dữ liệu hiện tại.",
                409,
            )

        if room_changed_while_published:
            repository.snapshot_showtime_seats(conn, valid_show_id, new_room_id)

        ts = valid_now_ms if valid_now_ms is not None else _now_ms()
        repository.insert_audit_event(
            conn,
            actor_id=actor_obj.id,
            action="UPDATE_SHOWTIME",
            target_type="SHOWTIME",
            target_id=valid_show_id,
            result="SUCCESS",
            details={
                "film_id": new_film_id,
                "room_id": new_room_id,
                "start_at": new_start_at,
                "end_at": new_end_at,
                "price_vnd": new_price_vnd,
            },
            now_ms=ts,
        )
        return {
            "show_id": valid_show_id,
            "state": show["state"],
            "revision": valid_revision + 1,
            "start_at": new_start_at,
            "end_at": new_end_at,
            "price_vnd": new_price_vnd,
        }

    return _run_in_immediate_tx(conn, _tx)


def publish_showtime(
    conn: sqlite3.Connection,
    actor: Any,
    show_id: int,
    revision: int,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Recheck latest film/room/conflicts and publish a DRAFT showtime with seat snapshot."""
    actor_obj = _require_role(actor, ("SCHEDULER",))
    valid_show_id = _require_positive_int(show_id, "show_id")
    valid_revision = _require_positive_int(revision, "revision")
    valid_now_ms = (
        _require_positive_int(now_ms, "now_ms") if now_ms is not None else None
    )

    def _tx() -> dict[str, Any]:
        show = repository.get_showtime(conn, valid_show_id)
        if show is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy suất chiếu id={valid_show_id}.",
                404,
            )
        if show["revision"] != valid_revision:
            raise ScheduleError(
                "STALE_REVISION",
                "Phiên bản suất chiếu không khớp với dữ liệu hiện tại.",
                409,
                details={
                    "expected_revision": valid_revision,
                    "current_revision": show["revision"],
                },
            )
        if show["state"] != "DRAFT":
            raise ScheduleError(
                "INVALID_INPUT",
                "Chỉ suất chiếu ở trạng thái DRAFT mới có thể công bố.",
                400,
            )

        film = repository.get_film(conn, show["film_id"])
        if film is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy phim id={show['film_id']}.",
                404,
            )
        if film["is_listed"] == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phim đã ngừng hiển thị.",
                400,
            )

        room = repository.get_room(conn, show["room_id"])
        if room is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy phòng chiếu id={show['room_id']}.",
                404,
            )
        if room["is_active"] == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phòng chiếu hiện không hoạt động.",
                400,
            )

        recomputed_end_at = show["start_at"] + film["duration_min"] * 60_000
        conflicts = repository.find_conflicting_showtimes(
            conn,
            show["room_id"],
            show["start_at"],
            recomputed_end_at,
            exclude_show_id=valid_show_id,
            buffer_ms=BUFFER_MS,
        )
        if conflicts:
            raise ScheduleError(
                "SCHEDULE_CONFLICT",
                "Suất chiếu xung đột phòng hoặc vi phạm thời gian đệm 15 phút theo thời lượng phim mới nhất.",
                409,
                details={"conflict_show_ids": [c["id"] for c in conflicts]},
            )

        ts = valid_now_ms if valid_now_ms is not None else _now_ms()
        updated = repository.update_showtime_row(
            conn,
            valid_show_id,
            valid_revision,
            {
                "end_at": recomputed_end_at,
                "state": "PUBLISHED",
                "published_at": ts,
                "film_title": film["title"],
                "room_name": room["name"],
            },
        )
        if updated == 0:
            raise ScheduleError(
                "STALE_REVISION",
                "Phiên bản suất chiếu không khớp với dữ liệu hiện tại.",
                409,
            )

        seat_count = repository.snapshot_showtime_seats(
            conn, valid_show_id, show["room_id"]
        )
        if seat_count == 0:
            raise ScheduleError(
                "INVALID_INPUT",
                "Phòng chiếu không có ghế khả dụng.",
                400,
            )

        repository.insert_audit_event(
            conn,
            actor_id=actor_obj.id,
            action="PUBLISH_SHOWTIME",
            target_type="SHOWTIME",
            target_id=valid_show_id,
            result="SUCCESS",
            details={"seat_count": seat_count, "end_at": recomputed_end_at},
            now_ms=ts,
        )
        return {
            "show_id": valid_show_id,
            "state": "PUBLISHED",
            "revision": valid_revision + 1,
            "seat_count": seat_count,
        }

    return _run_in_immediate_tx(conn, _tx)


def cancel_showtime(
    conn: sqlite3.Connection,
    actor: Any,
    show_id: int,
    revision: int,
    reason: str,
    on_cancel_tickets: Callable[[sqlite3.Connection, int, Actor, str, int], Any] | None = None,
    now_ms: int | None = None,
) -> dict[str, Any]:
    """Cancel a published showtime, enforcing MANAGER role when VALID tickets exist."""
    actor_obj = _require_role(actor, ("SCHEDULER", "MANAGER"))
    valid_show_id = _require_positive_int(show_id, "show_id")
    valid_revision = _require_positive_int(revision, "revision")
    valid_now_ms = (
        _require_positive_int(now_ms, "now_ms") if now_ms is not None else None
    )

    if not isinstance(reason, str) or not reason.strip():
        raise ScheduleError(
            "INVALID_INPUT",
            "Lý do hủy suất chiếu không được để trống.",
            400,
        )
    clean_reason = reason.strip()

    def _tx() -> dict[str, Any]:
        show = repository.get_showtime(conn, valid_show_id)
        if show is None:
            raise ScheduleError(
                "NOT_FOUND",
                f"Không tìm thấy suất chiếu id={valid_show_id}.",
                404,
            )
        if show["revision"] != valid_revision:
            raise ScheduleError(
                "STALE_REVISION",
                "Phiên bản suất chiếu không khớp với dữ liệu hiện tại.",
                409,
                details={
                    "expected_revision": valid_revision,
                    "current_revision": show["revision"],
                },
            )
        if show["state"] != "PUBLISHED":
            raise ScheduleError(
                "INVALID_INPUT",
                "Chỉ suất chiếu đang ở trạng thái PUBLISHED mới có thể hủy.",
                400,
            )

        published_at = int(show["published_at"])
        if valid_now_ms is not None:
            if valid_now_ms < published_at:
                raise ScheduleError(
                    "INVALID_INPUT",
                    "Thời điểm hủy không thể nhỏ hơn thời điểm công bố.",
                    400,
                )
            ts = valid_now_ms
        else:
            ts = max(_now_ms(), published_at)

        valid_tickets = repository.count_valid_tickets(conn, valid_show_id)
        if valid_tickets > 0 and actor_obj.role != "MANAGER":
            raise ScheduleError(
                "FORBIDDEN",
                "Suất chiếu đã có vé VALID, chỉ MANAGER mới được phép hủy.",
                403,
            )

        updated = repository.update_showtime_row(
            conn,
            valid_show_id,
            valid_revision,
            {"state": "CANCELLED", "cancelled_at": ts},
        )
        if updated == 0:
            raise ScheduleError(
                "STALE_REVISION",
                "Phiên bản suất chiếu không khớp với dữ liệu hiện tại.",
                409,
            )

        if on_cancel_tickets is not None:
            on_cancel_tickets(conn, valid_show_id, actor_obj, clean_reason, ts)
        else:
            repository.mark_tickets_needs_refund_or_exchange(conn, valid_show_id, ts)
            repository.close_open_holds_for_showtime(conn, valid_show_id, ts)

        repository.insert_audit_event(
            conn,
            actor_id=actor_obj.id,
            action="CANCEL_SHOWTIME",
            target_type="SHOWTIME",
            target_id=valid_show_id,
            result="SUCCESS",
            details={"reason": clean_reason, "affected_tickets": valid_tickets},
            now_ms=ts,
        )
        return {
            "show_id": valid_show_id,
            "state": "CANCELLED",
            "revision": valid_revision + 1,
            "affected_tickets": valid_tickets,
        }

    return _run_in_immediate_tx(conn, _tx)


def get_published_schedule(
    conn: sqlite3.Connection,
    film_id: int | None = None,
    date_from_ms: int | None = None,
    date_to_ms: int | None = None,
    show_id: int | None = None,
) -> list[dict[str, Any]]:
    """Return published showtimes ordered by start_at ASC for read/booking consumers."""
    valid_film_id = (
        _require_positive_int(film_id, "film_id") if film_id is not None else None
    )
    valid_show_id = (
        _require_positive_int(show_id, "show_id") if show_id is not None else None
    )
    valid_from = _require_optional_int(date_from_ms, "date_from")
    valid_to = _require_optional_int(date_to_ms, "date_to")

    if valid_from is not None and valid_to is not None and valid_from > valid_to:
        raise ScheduleError(
            "INVALID_INPUT",
            "Khoảng thời gian truy vấn không hợp lệ (date_from > date_to).",
            400,
        )

    rows = repository.list_published_showtimes(
        conn,
        film_id=valid_film_id,
        date_from_ms=valid_from,
        date_to_ms=valid_to,
        show_id=valid_show_id,
    )
    return [
        {
            "show_id": row["id"],
            "id": row["id"],
            "film_id": row["film_id"],
            "room_id": row["room_id"],
            "film_title": row["film_title"],
            "room_name": row["room_name"],
            "start_at": row["start_at"],
            "end_at": row["end_at"],
            "price_vnd": row["price_vnd"],
            "state": row["state"],
            "revision": row["revision"],
            "published_at": row["published_at"],
        }
        for row in rows
    ]


def get_showtime_for_booking(
    conn: sqlite3.Connection, show_id: int
) -> dict[str, Any]:
    """Return core showtime attributes needed by the ticket booking module."""
    valid_show_id = _require_positive_int(show_id, "show_id")
    show = repository.get_showtime(conn, valid_show_id)
    if show is None:
        raise ScheduleError(
            "NOT_FOUND",
            f"Không tìm thấy suất chiếu id={valid_show_id}.",
            404,
        )
    return {
        "show_id": show["id"],
        "state": show["state"],
        "start_at": show["start_at"],
        "end_at": show["end_at"],
        "price_vnd": show["price_vnd"],
        "room_id": show["room_id"],
        "film_id": show["film_id"],
    }
