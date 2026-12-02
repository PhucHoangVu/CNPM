from __future__ import annotations

import sqlite3
import time
from typing import Any

from . import repository
from .exceptions import TicketLookupError


def _now_ms() -> int:
    return int(time.time() * 1000)


def _strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _optional_positive_int(value: Any, name: str) -> int | None:
    if value is None:
        return None
    if not _strict_int(value) or value <= 0:
        raise TicketLookupError("INVALID_INPUT", f"{name} phải là số nguyên dương.")
    return value


def _require_cashier(actor: Any) -> int:
    if actor is None:
        raise TicketLookupError("UNAUTHORIZED", "Yêu cầu đăng nhập.", 401)
    if isinstance(actor, dict):
        actor_id, role, active = actor.get("id"), actor.get("role"), actor.get("is_active", 1)
    else:
        actor_id = getattr(actor, "id", None)
        role = getattr(actor, "role", None)
        active = getattr(actor, "is_active", 1)
    if not _strict_int(actor_id) or actor_id <= 0 or not isinstance(role, str):
        raise TicketLookupError("UNAUTHORIZED", "Thông tin tài khoản không hợp lệ.", 401)
    if active == 0 or role != "CASHIER":
        raise TicketLookupError("FORBIDDEN", "Chỉ thu ngân được phép tra cứu và in lại vé.", 403)
    return actor_id


def _run_tx(conn: sqlite3.Connection, operation):
    if conn.row_factory is not sqlite3.Row:
        conn.row_factory = sqlite3.Row
    started = not conn.in_transaction
    if started:
        conn.execute("BEGIN IMMEDIATE")
    try:
        result = operation()
        if started:
            conn.execute("COMMIT")
        return result
    except sqlite3.IntegrityError as exc:
        if started and conn.in_transaction:
            conn.execute("ROLLBACK")
        raise TicketLookupError(
            "DATA_CONFLICT", "Dữ liệu bị xung đột; vui lòng kiểm tra lại.", 409
        ) from exc
    except Exception:
        if started and conn.in_transaction:
            conn.execute("ROLLBACK")
        raise


def get_published_showtimes(
    conn: sqlite3.Connection,
    film_id: int | None = None,
    date_from_ms: int | None = None,
    date_to_ms: int | None = None,
    show_id: int | None = None,
) -> list[dict[str, Any]]:
    valid_film = _optional_positive_int(film_id, "film_id")
    valid_show = _optional_positive_int(show_id, "show_id")
    if date_from_ms is not None and not _strict_int(date_from_ms):
        raise TicketLookupError("INVALID_INPUT", "date_from phải là số nguyên mili giây.")
    if date_to_ms is not None and not _strict_int(date_to_ms):
        raise TicketLookupError("INVALID_INPUT", "date_to phải là số nguyên mili giây.")
    if date_from_ms is not None and date_to_ms is not None and date_from_ms > date_to_ms:
        raise TicketLookupError("INVALID_INPUT", "date_from không được lớn hơn date_to.")
    return repository.list_published_showtimes(
        conn, valid_film, date_from_ms, date_to_ms, valid_show
    )


def lookup_tickets(
    conn: sqlite3.Connection,
    actor: Any,
    ticket_code: str | None = None,
    transaction_code: str | None = None,
) -> list[dict[str, Any]]:
    _require_cashier(actor)
    ticket_code = ticket_code.strip() if isinstance(ticket_code, str) else None
    transaction_code = transaction_code.strip() if isinstance(transaction_code, str) else None
    if bool(ticket_code) == bool(transaction_code):
        raise TicketLookupError(
            "INVALID_INPUT", "Cần cung cấp đúng một trong ticket_code hoặc transaction_code."
        )
    if ticket_code:
        row = repository.find_ticket_by_code(conn, ticket_code)
        return [dict(row)] if row is not None else []
    return repository.find_tickets_by_transaction_code(conn, transaction_code)


def reprint_ticket(
    conn: sqlite3.Connection,
    actor: Any,
    ticket_code: str,
    request_code: str,
    printer_success: bool = True,
    now_ms: int | None = None,
) -> dict[str, Any]:
    actor_id = _require_cashier(actor)
    if not isinstance(ticket_code, str) or not ticket_code.strip():
        raise TicketLookupError("INVALID_INPUT", "ticket_code không được để trống.")
    if not isinstance(request_code, str) or not request_code.strip():
        raise TicketLookupError("INVALID_INPUT", "request_code không được để trống.")
    if not isinstance(printer_success, bool):
        raise TicketLookupError("INVALID_INPUT", "printer_success phải là boolean.")
    if now_ms is not None and (not _strict_int(now_ms) or now_ms <= 0):
        raise TicketLookupError("INVALID_INPUT", "now_ms phải là số nguyên dương.")

    code = ticket_code.strip()
    request = request_code.strip()
    timestamp = _now_ms() if now_ms is None else now_ms

    def _tx():
        previous = repository.get_reprint_audit_by_request_code(conn, request)
        if previous is not None:
            if (
                previous["action"] == "REPRINT_TICKET"
                and previous["entity_type"] == "TICKET"
                and previous["entity_code"] == code
                and previous["outcome"] == "SUCCESS"
            ):
                current_ticket = repository.find_ticket_by_code(conn, code)
                return {
                    "ticket_code": code,
                    "reprint_count": previous["reprint_count"],
                    "printed_at": current_ticket["printed_at"] if current_ticket else None,
                    "status": "SUCCESS",
                    "idempotent_replay": True,
                }
            raise TicketLookupError(
                "REQUEST_CODE_CONFLICT",
                "request_code đã được sử dụng cho thao tác khác.",
                409,
            )

        ticket = repository.find_ticket_by_code(conn, code)
        if ticket is None:
            raise TicketLookupError("TICKET_NOT_FOUND", "Không tìm thấy mã vé.", 404)
        if ticket["status"] != "VALID":
            raise TicketLookupError(
                "TICKET_NOT_REPRINTABLE",
                f"Vé hiện ở trạng thái {ticket['status']}, không đủ điều kiện in lại.",
                409,
            )
        if not printer_success:
            raise TicketLookupError(
                "PRINT_FAILED",
                "Máy in mô phỏng báo lỗi; vé và số lần in được giữ nguyên.",
                503,
            )

        count = repository.update_ticket_after_reprint(conn, ticket["id"], timestamp)
        repository.insert_reprint_audit(
            conn, actor_id, code, request, timestamp, count
        )
        return {
            "ticket_code": code,
            "original_order_code": ticket["original_order_code"],
            "transaction_code": ticket["transaction_code"],
            "price_vnd": ticket["price_vnd"],
            "reprint_count": count,
            "printed_at": ticket["printed_at"] or timestamp,
            "status": "SUCCESS",
            "idempotent_replay": False,
        }

    return _run_tx(conn, _tx)
