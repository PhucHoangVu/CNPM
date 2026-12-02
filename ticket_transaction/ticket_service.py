"""Seat holds and simulated ticket sales against the group's SQLite schema."""
import sqlite3
import time
import uuid
from contextlib import contextmanager


class TicketError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


def now_ms():
    return time.time_ns() // 1_000_000


def make_code(prefix):
    return f"{prefix}-{uuid.uuid4().hex.upper()}"


class TicketService:
    def __init__(self, connection):
        self.connection = connection

    @contextmanager
    def _write(self):
        self.connection.execute("BEGIN IMMEDIATE")
        with self.connection:
            yield

    def _expire(self, at):
        self.connection.execute("""
            DELETE FROM seat_holds WHERE order_id IN
            (SELECT id FROM booking_orders WHERE state='HELD' AND expires_at<=?)
        """, (at,))
        self.connection.execute("""
            UPDATE booking_orders SET state='EXPIRED' WHERE state='HELD' AND expires_at<=?
        """, (at,))

    def _blocked(self, show_id, seats):
        placeholders = ','.join('?' for _ in seats)
        return self.connection.execute(f"""
            SELECT seat_id FROM seat_holds WHERE show_id=? AND seat_id IN ({placeholders})
            UNION ALL SELECT seat_id FROM tickets
            WHERE show_id=? AND status='VALID' AND seat_id IN ({placeholders}) LIMIT 1
        """, (show_id, *seats, show_id, *seats)).fetchone() is not None

    def _audit(self, actor, action, code, outcome, at, source):
        self.connection.execute("""
            INSERT INTO audit_events(happened_at,actor_id,source,action,entity_type,entity_code,outcome)
            VALUES(?,?,?,?,'ORDER',?,?)
        """, (at, actor, source, action, code, outcome))

    def hold_order(self, show_id, seat_ids, channel, actor_id, current=None):
        at = now_ms() if current is None else current
        if channel not in ('COUNTER', 'ONLINE'):
            raise TicketError('INVALID_CHANNEL', 'Kênh bán không hợp lệ')
        if (not isinstance(seat_ids, (list, tuple)) or not 1 <= len(seat_ids) <= 8
                or any(type(s) is not int for s in seat_ids) or len(set(seat_ids)) != len(seat_ids)):
            raise TicketError('INVALID_SEAT_COUNT', 'Chọn từ 1 đến 8 ghế khác nhau')
        with self._write():
            self._expire(at)
            show = self.connection.execute("SELECT * FROM showtimes WHERE id=?", (show_id,)).fetchone()
            if not show or show['state'] != 'PUBLISHED':
                raise TicketError('SHOW_UNAVAILABLE', 'Suất chưa mở bán', 409)
            marks = ','.join('?' for _ in seat_ids)
            count = self.connection.execute(
                f"SELECT count(*) FROM showtime_seats WHERE show_id=? AND seat_id IN ({marks})",
                (show_id, *seat_ids)).fetchone()[0]
            if count != len(seat_ids):
                raise TicketError('INVALID_SEAT', 'Có ghế ngoài suất chiếu', 409)
            if self._blocked(show_id, seat_ids):
                raise TicketError('SEAT_UNAVAILABLE', 'Có ghế đang giữ hoặc đã bán', 409)
            code = make_code('ORD')
            deadline = at + (300000 if channel == 'COUNTER' else 600000)
            order_id = self.connection.execute("""
                INSERT INTO booking_orders(code,show_id,actor_id,channel,state,held_at,expires_at)
                VALUES(?,?,?,?,'HELD',?,?)
            """, (code, show_id, actor_id, channel, at, deadline)).lastrowid
            for position, seat in enumerate(seat_ids, 1):
                self.connection.execute('INSERT INTO order_items(order_id,show_id,seat_id,position,price_vnd) VALUES(?,?,?,?,?)',
                                        (order_id, show_id, seat, position, show['price_vnd']))
                self.connection.execute('INSERT INTO seat_holds(show_id,seat_id,order_id) VALUES(?,?,?)',
                                        (show_id, seat, order_id))
            self._audit(actor_id, 'HOLD_ORDER', code, 'HELD', at, 'USER')
            return dict(order_code=code, status='HELD', held_at=at, expires_at=deadline,
                        amount_vnd=show['price_vnd'] * len(seat_ids))

    def get_order(self, code):
        order = self.connection.execute('SELECT * FROM booking_orders WHERE code=?', (code,)).fetchone()
        if not order:
            raise TicketError('ORDER_NOT_FOUND', 'Không tìm thấy đơn', 404)
        return order

    def _result(self, order, outcome, at):
        tickets = []
        if outcome == 'APPROVED':
            tickets = [r[0] for r in self.connection.execute('SELECT code FROM tickets WHERE order_id=? ORDER BY id', (order['id'],))]
        result = dict(order_code=order['code'], outcome=outcome, status='PAID' if outcome == 'APPROVED' else outcome, tickets=tickets)
        if outcome == 'DECLINED':
            result.update(expires_at=order['expires_at'], remaining_ms=max(0, order['expires_at'] - at))
        return result

    def pay_order(self, order_code, transaction_code, payment_result, current=None):
        at = now_ms() if current is None else current
        if not isinstance(transaction_code, str) or not transaction_code.strip() or payment_result not in ('SUCCESS','FAILED'):
            raise TicketError('INVALID_PAYMENT', 'Mã hoặc kết quả thanh toán không hợp lệ')
        with self._write():
            order = self.get_order(order_code)
            event = self.connection.execute('SELECT * FROM payment_events WHERE transaction_code=?', (transaction_code,)).fetchone()
            if event:
                if event['order_id'] != order['id']:
                    raise TicketError('TRANSACTION_ORDER_MISMATCH', 'Mã giao dịch thuộc đơn khác', 409)
                return self._result(order, event['outcome'], event['received_at'])
            if order['state'] in ('PAID','REFUND_REQUIRED'):
                raise TicketError('ORDER_FINALIZED', 'Đơn đã có kết quả thanh toán', 409)
            self._expire(at)
            items = self.connection.execute('SELECT * FROM order_items WHERE order_id=? ORDER BY position', (order['id'],)).fetchall()
            show = self.connection.execute('SELECT state FROM showtimes WHERE id=?', (order['show_id'],)).fetchone()
            expired = at >= order['expires_at']
            if expired and order['channel'] == 'COUNTER':
                outcome = 'REJECTED_EXPIRED'
            elif payment_result == 'FAILED':
                outcome = 'DECLINED'
            elif show['state'] != 'PUBLISHED' or order['state'] == 'VOID':
                outcome = 'REFUND_REQUIRED'
            elif expired:
                seats = [item['seat_id'] for item in items]
                outcome = 'REFUND_REQUIRED' if self._blocked(order['show_id'], seats) else 'APPROVED'
            else:
                held = self.connection.execute('SELECT COUNT(*) FROM seat_holds WHERE order_id=?', (order['id'],)).fetchone()[0]
                outcome = 'APPROVED' if held == len(items) and order['state'] == 'HELD' else 'REFUND_REQUIRED'
            if outcome in ('APPROVED','REFUND_REQUIRED'):
                self.connection.execute('DELETE FROM seat_holds WHERE order_id=?', (order['id'],))
                state = 'PAID' if outcome == 'APPROVED' else outcome
                self.connection.execute('UPDATE booking_orders SET state=? WHERE id=?', (state, order['id']))
            if outcome == 'APPROVED':
                for item in items:
                    self.connection.execute("""
                        INSERT INTO tickets(code,order_id,original_order_id,show_id,seat_id,price_vnd,status,issued_at)
                        VALUES(?,?,?,?,?,?,'VALID',?)
                    """, (make_code('TKT'), order['id'], order['id'], order['show_id'], item['seat_id'], item['price_vnd'], at))
            amount = sum(i['price_vnd'] for i in items) if outcome in ('REFUND_REQUIRED','APPROVED') else 0
            self.connection.execute("""
                INSERT INTO payment_events(transaction_code,order_id,outcome,received_at,amount_vnd) VALUES(?,?,?,?,?)
            """, (transaction_code, order['id'], outcome, at, amount))
            self._audit(order['actor_id'], 'PAYMENT', order_code, outcome, at, 'PAYMENT_SIM')
            return self._result(order, outcome, at)

    def order_detail(self, code, current=None):
        with self._write():
            self._expire(now_ms() if current is None else current)
            order = self.get_order(code)
            rows = self.connection.execute('SELECT code,seat_id,status,price_vnd FROM tickets WHERE order_id=?', (order['id'],))
            return dict(order_code=code, status=order['state'], expires_at=order['expires_at'], tickets=[dict(r) for r in rows])

    def seat_map(self, show_id, current=None):
        with self._write():
            self._expire(now_ms() if current is None else current)
            rows = self.connection.execute("""
                SELECT ss.seat_id, ss.seat_label, o.expires_at,
                       CASE WHEN t.id IS NOT NULL THEN 'SOLD' WHEN h.order_id IS NOT NULL THEN 'HELD' ELSE 'AVAILABLE' END AS state
                FROM showtime_seats ss LEFT JOIN seat_holds h USING(show_id,seat_id)
                LEFT JOIN booking_orders o ON o.id=h.order_id
                LEFT JOIN tickets t ON t.show_id=ss.show_id AND t.seat_id=ss.seat_id AND t.status='VALID'
                WHERE ss.show_id=? ORDER BY ss.seat_label
            """, (show_id,))
            return [dict(row) for row in rows]


