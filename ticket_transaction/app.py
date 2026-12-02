from __future__ import annotations

import os
from flask import Flask, jsonify, request

from db import DEFAULT_DB, connect, initialize
from ticket_service import TicketError, TicketService


def create_app(database: str | None = None) -> Flask:
    app = Flask(__name__)
    db_path = database or os.environ.get("CINEMA_DB", str(DEFAULT_DB))
    initialize(db_path)

    def service() -> TicketService:
        return TicketService(connect(db_path))

    @app.errorhandler(TicketError)
    def ticket_error(error: TicketError):
        return jsonify({"error": error.code, "message": error.message}), error.status

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/shows/<int:show_id>/seats")
    def seats(show_id: int):
        current = request.args.get("now", type=int)
        return jsonify({"show_id": show_id, "seats": service().seat_map(show_id, current)})

    @app.post("/api/orders/hold")
    def hold():
        body = request.get_json(force=True)
        result = service().hold_order(body.get("show_id"), body.get("seat_ids", []), body.get("channel"), body.get("actor_id"), body.get("now"))
        return jsonify(result), 201

    @app.post("/api/orders/<order_code>/pay")
    def pay(order_code: str):
        body = request.get_json(force=True)
        result = service().pay_order(order_code, body.get("transaction_code"), body.get("payment_result"), body.get("now"))
        return jsonify(result)

    @app.get("/api/orders/<order_code>")
    def order(order_code: str):
        return jsonify(service().order_detail(order_code))

    return app


if __name__ == "__main__":
    create_app().run(host="127.0.0.1", port=5000, debug=True)

