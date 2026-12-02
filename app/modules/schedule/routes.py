from __future__ import annotations

import sqlite3
from typing import Any

from flask import Blueprint, current_app, g, jsonify, request, session
from werkzeug.exceptions import BadRequest

from . import service
from .exceptions import ScheduleError
from .service import Actor

schedule_bp = Blueprint("schedule", __name__, url_prefix="/api/showtimes")


def open_db_connection(db_path: str) -> sqlite3.Connection:
    """Open a SQLite connection configured per PSE.G104 architecture rules."""
    conn = sqlite3.connect(db_path, isolation_level=None, timeout=5.0)
    conn.row_factory = sqlite3.Row
    # Set busy_timeout before journal_mode = WAL to prevent lock errors on concurrent open.
    conn.execute("PRAGMA busy_timeout = 5000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA journal_mode = WAL;")
    return conn


def get_current_actor() -> Any:
    """Resolve the current authenticated actor from app config, g, or Flask session."""
    provider = current_app.config.get("CURRENT_ACTOR_PROVIDER")
    if callable(provider):
        return provider()

    if hasattr(g, "current_actor") and g.current_actor is not None:
        return g.current_actor

    if "actor_id" in session and "actor_role" in session:
        return Actor(
            id=session["actor_id"],
            role=session["actor_role"],
            username=str(session.get("actor_username", "")),
            is_active=int(session.get("actor_is_active", 1)),
        )

    return None


def get_db_connection() -> sqlite3.Connection:
    """Retrieve a SQLite connection for the active request."""
    provider = current_app.config.get("SCHEDULE_DB_CONN_PROVIDER")
    if callable(provider):
        conn = provider()
        if conn.row_factory is not sqlite3.Row:
            conn.row_factory = sqlite3.Row
        return conn

    conn = g.get("schedule_db_conn")
    if conn is None:
        db_path = current_app.config.get("DATABASE") or current_app.config.get(
            "DB_PATH"
        )
        if not db_path:
            raise RuntimeError("Missing DATABASE or DB_PATH in Flask app config.")
        conn = open_db_connection(str(db_path))
        g.schedule_db_conn = conn
        g._schedule_owns_db_conn = True
    return conn


@schedule_bp.teardown_app_request
def _close_schedule_db_connection(exc: BaseException | None = None) -> None:
    _ = exc
    conn = g.pop("schedule_db_conn", None)
    owns_conn = g.pop("_schedule_owns_db_conn", False)
    if conn is not None and owns_conn:
        conn.close()


@schedule_bp.errorhandler(ScheduleError)
def _handle_schedule_error(err: ScheduleError) -> tuple[Any, int]:
    return (
        jsonify(
            {
                "error": err.code,
                "message": err.message,
                "details": err.details,
            }
        ),
        err.http_status,
    )


def _require_authenticated_actor() -> Any:
    actor = get_current_actor()
    if actor is None:
        raise ScheduleError(
            "UNAUTHORIZED",
            "Yêu cầu đăng nhập để thực hiện thao tác.",
            401,
        )
    return actor


def _read_json_object() -> dict[str, Any]:
    if not request.data:
        return {}
    try:
        payload = request.get_json(force=False, silent=False)
    except BadRequest as exc:
        raise ScheduleError(
            "INVALID_INPUT",
            "Payload JSON không hợp lệ.",
            400,
        ) from exc

    if payload is None:
        return {}
    if not isinstance(payload, dict):
        raise ScheduleError(
            "INVALID_INPUT",
            "Payload JSON phải là đối tượng (object).",
            400,
        )
    return payload


def _parse_optional_query_int(raw_value: str | None, field_name: str) -> int | None:
    if raw_value is None or raw_value == "":
        return None
    stripped = raw_value.strip()
    if not (
        stripped.isdigit()
        or (len(stripped) > 1 and stripped[0] in ("+", "-") and stripped[1:].isdigit())
    ):
        raise ScheduleError(
            "INVALID_INPUT",
            f"Tham số {field_name} phải là số nguyên.",
            400,
        )
    return int(stripped)


@schedule_bp.route("", methods=["POST"])
def create_showtime_route() -> tuple[Any, int]:
    """Create a DRAFT showtime from JSON {film_id, room_id, start_at, price_vnd}."""
    actor = _require_authenticated_actor()
    data = _read_json_object()
    conn = get_db_connection()
    result = service.create_showtime(
        conn,
        actor=actor,
        film_id=data.get("film_id"),
        room_id=data.get("room_id"),
        start_at=data.get("start_at"),
        price_vnd=data.get("price_vnd"),
    )
    return jsonify(result), 201


@schedule_bp.route("/<int:show_id>", methods=["PUT"])
def update_showtime_route(show_id: int) -> tuple[Any, int]:
    """Update a showtime from JSON {revision, film_id?, room_id?, start_at?, price_vnd?}."""
    actor = _require_authenticated_actor()
    data = _read_json_object()
    conn = get_db_connection()
    result = service.update_showtime(
        conn,
        actor=actor,
        show_id=show_id,
        revision=data.get("revision"),
        film_id=data.get("film_id"),
        room_id=data.get("room_id"),
        start_at=data.get("start_at"),
        price_vnd=data.get("price_vnd"),
    )
    return jsonify(result), 200


@schedule_bp.route("/<int:show_id>/publish", methods=["POST"])
def publish_showtime_route(show_id: int) -> tuple[Any, int]:
    """Publish a DRAFT showtime from JSON {revision}."""
    actor = _require_authenticated_actor()
    data = _read_json_object()
    conn = get_db_connection()
    result = service.publish_showtime(
        conn,
        actor=actor,
        show_id=show_id,
        revision=data.get("revision"),
    )
    return jsonify(result), 200


@schedule_bp.route("/<int:show_id>/cancel", methods=["POST"])
def cancel_showtime_route(show_id: int) -> tuple[Any, int]:
    """Cancel a PUBLISHED showtime from JSON {revision, reason}."""
    actor = _require_authenticated_actor()
    data = _read_json_object()
    conn = get_db_connection()
    result = service.cancel_showtime(
        conn,
        actor=actor,
        show_id=show_id,
        revision=data.get("revision"),
        reason=data.get("reason"),
    )
    return jsonify(result), 200


@schedule_bp.route("/published", methods=["GET"])
def list_published_showtimes_route() -> tuple[Any, int]:
    """Query published showtimes filtered by film_id, date_from, date_to, show_id."""
    film_id = _parse_optional_query_int(request.args.get("film_id"), "film_id")
    date_from = _parse_optional_query_int(request.args.get("date_from"), "date_from")
    date_to = _parse_optional_query_int(request.args.get("date_to"), "date_to")
    show_id = _parse_optional_query_int(request.args.get("show_id"), "show_id")
    conn = get_db_connection()
    items = service.get_published_schedule(
        conn,
        film_id=film_id,
        date_from_ms=date_from,
        date_to_ms=date_to,
        show_id=show_id,
    )
    return jsonify({"showtimes": items}), 200
