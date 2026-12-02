from __future__ import annotations

import sqlite3
from typing import Any

from flask import Blueprint, current_app, g, jsonify, request, session
from werkzeug.exceptions import BadRequest

from .exceptions import TicketLookupError
from . import service


ticket_lookup_bp = Blueprint("ticket_lookup", __name__, url_prefix="/api/lookup")


def open_db_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


def _current_actor() -> Any:
    provider = current_app.config.get("CURRENT_ACTOR_PROVIDER")
    if callable(provider):
        return provider()
    if getattr(g, "current_actor", None) is not None:
        return g.current_actor
    if "actor_id" in session and "actor_role" in session:
        return {
            "id": session["actor_id"],
            "role": session["actor_role"],
            "is_active": session.get("actor_is_active", 1),
        }
    return None


def _connection() -> sqlite3.Connection:
    provider = current_app.config.get("TICKET_LOOKUP_DB_CONN_PROVIDER")
    if callable(provider):
        conn = provider()
        if conn.row_factory is not sqlite3.Row:
            conn.row_factory = sqlite3.Row
        return conn
    conn = g.get("ticket_lookup_db_conn")
    if conn is None:
        db_path = current_app.config.get("DATABASE") or current_app.config.get("DB_PATH")
        if not db_path:
            raise RuntimeError("Cần cấu hình DATABASE hoặc DB_PATH cho ticket_lookup.")
        conn = open_db_connection(str(db_path))
        g.ticket_lookup_db_conn = conn
        g._ticket_lookup_owns_conn = True
    return conn


@ticket_lookup_bp.teardown_app_request
def _close_connection(exc: BaseException | None = None):
    _ = exc
    conn = g.pop("ticket_lookup_db_conn", None)
    owns = g.pop("_ticket_lookup_owns_conn", False)
    if conn is not None and owns:
        conn.close()


@ticket_lookup_bp.errorhandler(TicketLookupError)
def _handle_error(error: TicketLookupError):
    return jsonify({"error": error.code, "message": error.message}), error.http_status


def _optional_int(name: str) -> int | None:
    raw = request.args.get(name)
    if raw is None or raw == "":
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise TicketLookupError("INVALID_INPUT", f"{name} phải là số nguyên.") from exc


@ticket_lookup_bp.get("/showtimes")
def published_showtimes():
    items = service.get_published_showtimes(
        _connection(),
        film_id=_optional_int("film_id"),
        date_from_ms=_optional_int("date_from"),
        date_to_ms=_optional_int("date_to"),
        show_id=_optional_int("show_id"),
    )
    return jsonify({"showtimes": items})


@ticket_lookup_bp.get("/tickets")
def lookup_tickets():
    items = service.lookup_tickets(
        _connection(),
        _current_actor(),
        ticket_code=request.args.get("ticket_code"),
        transaction_code=request.args.get("transaction_code"),
    )
    return jsonify({"tickets": items})


@ticket_lookup_bp.post("/tickets/reprint")
def reprint_ticket():
    try:
        payload = request.get_json(force=False, silent=False)
    except BadRequest as exc:
        raise TicketLookupError("INVALID_INPUT", "JSON không hợp lệ.") from exc
    if not isinstance(payload, dict):
        raise TicketLookupError("INVALID_INPUT", "Payload phải là JSON object.")
    result = service.reprint_ticket(
        _connection(),
        _current_actor(),
        ticket_code=payload.get("ticket_code"),
        request_code=payload.get("request_code"),
        printer_success=payload.get("printer_success", True),
        now_ms=payload.get("now_ms"),
    )
    return jsonify(result)
