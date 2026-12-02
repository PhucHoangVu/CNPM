from __future__ import annotations
import sqlite3, time, uuid
from dataclasses import dataclass
from typing import Iterable

class TicketError(Exception):
    def __init__(self, code, message, status=400):
        super().__init__(message); self.code, self.message, self.status = code, message, status

def now_ms(): return int(time.time()*1000)
def make_code(prefix): return f"{prefix}-{uuid.uuid4().hex[:12].upper()}"

@dataclass
class TicketService:
    connection: sqlite3.Connection
    def _begin(self): self.connection.execute("BEGIN IMMEDIATE")
    def _expire(self, current):
        rows=self.connection.execute("SELECT id FROM booking_orders WHERE state='HELD' AND expires_at<=?",(current,)).fetchall()
        ids=[r["id"] for r in rows]
        if ids:
            marks=",".join("?" for _ in ids)
            self.connection.execute(f"DELETE FROM seat_holds WHERE order_id IN ({marks})",ids)
            self.connection.execute(f"UPDATE booking_orders SET state='EXPIRED' WHERE id IN ({marks})",ids)
    def _audit(self, actor, action, order, outcome, current, source="USER"):
        self.connection.execute("INSERT INTO audit_events(happened_at,actor_id,source,action,entity_type,entity_code,outcome) VALUES(?,?,?,?,?,?,?)",(current,actor,source,action,"ORDER",order,outcome))
    def hold_order(self, show_id:int, seat_ids:Iterable[int], channel:str, actor_id:int, current:int|None=None):
        seats=list(seat_ids); current=now_ms() if current is None else current
        if channel not in ("COUNTER","ONLINE"): raise TicketError("INVALID_CHANNEL","Kênh bán phải là COUNTER hoặc ONLINE")
        if actor_id is None: raise TicketError("ACTOR_REQUIRED","Phải có mã người thực hiện")
        if not 1<=len(seats)<=8 or len(set(seats))!=len(seats): raise TicketError("INVALID_SEAT_COUNT","Một đơn phải chọn từ 1 đến 8 ghế không trùng")
        try:
            self._begin(); self._expire(current)
            show=self.connection.execute("SELECT state,price_vnd FROM showtimes WHERE id=?",(show_id,)).fetchone()
            if not show or show["state"]!="PUBLISHED": raise TicketError("SHOW_UNAVAILABLE","Suất chiếu không tồn tại hoặc chưa công bố",409)
            marks=",".join("?" for _ in seats)
            if len(self.connection.execute(f"SELECT seat_id FROM showtime_seats WHERE show_id=? AND seat_id IN ({marks})",[show_id,*seats]).fetchall())!=len(seats): raise TicketError("INVALID_SEAT","Có ghế không thuộc suất chiếu",409)
            blocked=self.connection.execute(f"SELECT seat_id FROM seat_holds WHERE show_id=? AND seat_id IN ({marks}) UNION SELECT seat_id FROM tickets WHERE show_id=? AND seat_id IN ({marks}) AND status='VALID'",[show_id,*seats,show_id,*seats]).fetchone()
            if blocked: raise TicketError("SEAT_UNAVAILABLE","Có ghế đang được giữ hoặc đã bán; đơn bị từ chối toàn bộ",409)
            exp=current+(300000 if channel=="COUNTER" else 600000); order_code=make_code("ORD")
            order_id=self.connection.execute("INSERT INTO booking_orders(code,show_id,actor_id,channel,kind,state,held_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",(order_code,show_id,actor_id,channel,"SALE","HELD",current,exp)).lastrowid
            for pos,seat in enumerate(seats,1):
                self.connection.execute("INSERT INTO order_items(order_id,show_id,seat_id,position,price_vnd) VALUES(?,?,?,?,?)",(order_id,show_id,seat,pos,show["price_vnd"]))
                self.connection.execute("INSERT INTO seat_holds(show_id,seat_id,order_id) VALUES(?,?,?)",(show_id,seat,order_id))
            self._audit(actor_id,"HOLD_ORDER",order_code,"HELD",current); self.connection.commit()
            return {"order_code":order_code,"status":"HELD","expires_at":exp,"amount_vnd":show["price_vnd"]*len(seats)}
        except TicketError: self.connection.rollback(); raise
        except sqlite3.IntegrityError as e: self.connection.rollback(); raise TicketError("SEAT_UNAVAILABLE","Ghế vừa được giao dịch khác giữ hoặc bán",409) from e
    def _pay_event(self, order, tx, outcome, current):
        amount=self.connection.execute("SELECT COALESCE(SUM(price_vnd),0) n FROM order_items WHERE order_id=?",(order["id"],)).fetchone()["n"]
        self.connection.execute("INSERT INTO payment_events(transaction_code,order_id,outcome,received_at,amount_vnd) VALUES(?,?,?,?,?)",(tx,order["id"],outcome,current,amount))
    def _result(self, order, status, tickets=(), reason=None):
        x={"order_code":order["code"],"status":status,"tickets":list(tickets)}
        if reason: x["reason"]=reason
        return x
    def _refund(self, order, tx, current, reason):
        self.connection.execute("DELETE FROM seat_holds WHERE order_id=?",(order["id"],)); self.connection.execute("UPDATE booking_orders SET state='REFUND_REQUIRED' WHERE id=?",(order["id"],))
        self._pay_event(order,tx,"REFUND_REQUIRED",current); self._audit(order["actor_id"],"PAYMENT_LATE",order["code"],"REFUND_REQUIRED",current,"PAYMENT_SIM"); self.connection.commit()
        return self._result(order,"REFUND_REQUIRED",reason=reason)
    def pay_order(self, order_code, transaction_code, payment_result, current=None):
        current=now_ms() if current is None else current
        if not transaction_code or payment_result not in ("SUCCESS","FAILED"): raise TicketError("INVALID_PAYMENT","Cần transaction_code và payment_result SUCCESS hoặc FAILED")
        try:
            self._begin(); order=self.connection.execute("SELECT * FROM booking_orders WHERE code=?",(order_code,)).fetchone()
            if not order: raise TicketError("ORDER_NOT_FOUND","Không tìm thấy đơn",404)
            old=self.connection.execute("SELECT outcome FROM payment_events WHERE transaction_code=?",(transaction_code,)).fetchone()
            if old:
                ts=[r["code"] for r in self.connection.execute("SELECT code FROM tickets WHERE order_id=? ORDER BY id",(order["id"],)).fetchall()]
                self.connection.commit(); return self._result(order,{"APPROVED":"PAID","DECLINED":"PAYMENT_DECLINED","REFUND_REQUIRED":"REFUND_REQUIRED","REJECTED_EXPIRED":"REFUND_REQUIRED"}[old["outcome"]],ts)
            if payment_result=="FAILED":
                self._pay_event(order,transaction_code,"DECLINED",current); self._audit(order["actor_id"],"PAYMENT",order_code,"DECLINED",current,"PAYMENT_SIM"); self.connection.commit(); return self._result(order,"PAYMENT_DECLINED")
            items=self.connection.execute("SELECT seat_id,price_vnd FROM order_items WHERE order_id=? ORDER BY position",(order["id"],)).fetchall()
            late=order["channel"]=="ONLINE" and current>=order["expires_at"]
            if not late:
                n=self.connection.execute("SELECT COUNT(*) n FROM seat_holds WHERE order_id=?",(order["id"],)).fetchone()["n"]
                if order["state"]!="HELD" or current>=order["expires_at"] or n!=len(items): return self._refund(order,transaction_code,current,"HOLD_EXPIRED")
            else:
                self._expire(current); ids=[x["seat_id"] for x in items]; marks=",".join("?" for _ in ids)
                bad=self.connection.execute(f"SELECT seat_id FROM seat_holds WHERE show_id=? AND seat_id IN ({marks}) UNION SELECT seat_id FROM tickets WHERE show_id=? AND seat_id IN ({marks}) AND status='VALID'",[order["show_id"],*ids,order["show_id"],*ids]).fetchone()
                if bad: return self._refund(order,transaction_code,current,"SEAT_LOST_AFTER_TIMEOUT")
            self.connection.execute("DELETE FROM seat_holds WHERE order_id=?",(order["id"],)); codes=[]
            for item in items:
                ticket=make_code("TKT"); self.connection.execute("INSERT INTO tickets(code,order_id,original_order_id,show_id,seat_id,price_vnd,status,issued_at) VALUES(?,?,?,?,?,?,?,?)",(ticket,order["id"],order["id"],order["show_id"],item["seat_id"],item["price_vnd"],"VALID",current)); codes.append(ticket)
            self.connection.execute("UPDATE booking_orders SET state='PAID' WHERE id=?",(order["id"],)); self._pay_event(order,transaction_code,"APPROVED",current); self._audit(order["actor_id"],"PAYMENT",order_code,"PAID",current,"PAYMENT_SIM"); self.connection.commit()
            return self._result(order,"PAID",codes)
        except TicketError: self.connection.rollback(); raise
        except sqlite3.IntegrityError as e: self.connection.rollback(); raise TicketError("SEAT_UNAVAILABLE","Ghế đã được giao dịch khác mua",409) from e
    def order_detail(self, order_code):
        o=self.connection.execute("SELECT * FROM booking_orders WHERE code=?",(order_code,)).fetchone()
        if not o: raise TicketError("ORDER_NOT_FOUND","Không tìm thấy đơn",404)
        ts=self.connection.execute("SELECT code,seat_id,status,price_vnd FROM tickets WHERE order_id=?",(o["id"],)).fetchall()
        return {"order_code":o["code"],"status":o["state"],"expires_at":o["expires_at"],"tickets":[dict(x) for x in ts]}
    def seat_map(self, show_id, current=None):
        current=now_ms() if current is None else current; self._begin(); self._expire(current)
        rows=self.connection.execute("SELECT ss.seat_id,ss.seat_label,CASE WHEN t.id IS NOT NULL THEN 'SOLD' WHEN h.order_id IS NOT NULL THEN 'HELD' ELSE 'AVAILABLE' END state FROM showtime_seats ss LEFT JOIN seat_holds h ON h.show_id=ss.show_id AND h.seat_id=ss.seat_id LEFT JOIN tickets t ON t.show_id=ss.show_id AND t.seat_id=ss.seat_id AND t.status='VALID' WHERE ss.show_id=? ORDER BY ss.seat_label",(show_id,)).fetchall()
        self.connection.commit(); return [dict(x) for x in rows]


