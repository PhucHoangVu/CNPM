import os

from flask import Blueprint, Flask, current_app, g, jsonify, request, session

if __package__:
    from .db import DEFAULT_DB, connect, initialize
    from .ticket_service import TicketError, TicketService, now_ms
else:
    from db import DEFAULT_DB, connect, initialize
    from ticket_service import TicketError, TicketService, now_ms


ticket_bp = Blueprint("ticket_transaction", __name__)


@ticket_bp.before_request
def stamp_request():
    g.ticket_received_at = now_ms()


def service():
    if "ticket_db" not in g:
        path = current_app.config.get("DATABASE") or current_app.config["DB_PATH"]
        g.ticket_db = connect(path)
    return TicketService(g.ticket_db)


@ticket_bp.teardown_request
def close_connection(error):
    connection = g.pop("ticket_db", None)
    if connection is not None:
        connection.close()


def account(svc):
    provider = current_app.config.get("CURRENT_ACTOR_PROVIDER")
    actor = provider() if provider else g.get("current_actor")
    if actor is None and not provider:
        actor_id = session.get("actor_id")
    else:
        actor_id = actor["id"] if actor is not None else None
    if actor_id is None:
        raise TicketError("UNAUTHENTICATED", "Cần đăng nhập", 401)
    row = svc.connection.execute("SELECT id,role,is_active FROM accounts WHERE id=?", (actor_id,)).fetchone()
    if not row or not row["is_active"]:
        raise TicketError("FORBIDDEN", "Tài khoản không hoạt động", 403)
    return row


def authorize(actor, channel, owner=None):
    roles = {"ONLINE": "CUSTOMER", "COUNTER": "CASHIER"}
    if channel not in roles:
        raise TicketError("INVALID_CHANNEL", "Kênh không hợp lệ")
    if actor["role"] != roles[channel] or (owner is not None and actor["id"] != owner):
        raise TicketError("FORBIDDEN", "Không có quyền thao tác với đơn", 403)


def order_service(code):
    svc = service()
    actor = account(svc)
    order = svc.get_order(code)
    authorize(actor, order["channel"], order["actor_id"])
    return svc


def payload():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise TicketError("INVALID_INPUT", "Cần đối tượng JSON")
    return body


@ticket_bp.errorhandler(TicketError)
def ticket_error(error):
    return jsonify(error=error.code, message=error.message), error.status


@ticket_bp.get("/api/shows/<int:show_id>/seats")
def seats(show_id):
    return jsonify(show_id=show_id, seats=service().seat_map(show_id, g.ticket_received_at))


@ticket_bp.post("/api/orders/hold")
def hold():
    svc = service()
    actor = account(svc)
    body = payload()
    authorize(actor, body.get("channel"))
    if type(body.get("show_id")) is not int:
        raise TicketError("INVALID_SHOW", "Thiếu hoặc sai mã suất")
    return jsonify(svc.hold_order(body["show_id"], body.get("seat_ids"), body["channel"], actor["id"], g.ticket_received_at)), 201


@ticket_bp.post("/api/orders/<code>/pay")
def pay(code):
    svc = order_service(code)
    body = payload()
    return jsonify(svc.pay_order(code, body.get("transaction_code"), body.get("payment_result"), g.ticket_received_at))


@ticket_bp.get("/api/orders/<code>")
def detail(code):
    return jsonify(order_service(code).order_detail(code, g.ticket_received_at))


def create_app(database=None):
    app = Flask(__name__)
    app.config["DATABASE"] = database or os.environ.get("CINEMA_DB", str(DEFAULT_DB))
    app.config["SECRET_KEY"] = os.environ.get("FLASK_SECRET_KEY")
    initialize(app.config["DATABASE"])
    app.register_blueprint(ticket_bp)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    return app


if __name__ == "__main__":
    create_app().run()

