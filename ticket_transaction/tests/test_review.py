import unittest
from unittest.mock import patch

import test_ticket_service as fixtures
from app import create_app


class ReviewTests(unittest.TestCase):
    tearDown = fixtures.TicketTransactionTests.tearDown

    def setUp(self):
        fixtures.TicketTransactionTests.setUp(self)
        self.con.executemany("INSERT INTO accounts(id,username,password_hash,role) VALUES(?,?,'demo',?)",
                             [(2,'cashier','CASHIER'), (3,'customer2','CUSTOMER')])
        self.app = create_app(str(self.path))
        self.app.config.update(TESTING=True, SECRET_KEY='test-fixture-only')
        self.client = self.app.test_client()
        self.clock = patch('app.now_ms', return_value=1000).start()
        self.addCleanup(patch.stopall)

    def login(self, actor):
        with self.client.session_transaction() as sess:
            sess['actor_id'] = actor

    def hold(self, seats=(1,2), channel='ONLINE'):
        return self.client.post('/api/orders/hold', json=dict(show_id=1, seat_ids=list(seats), channel=channel))

    def pay(self, order, tx='p', result='SUCCESS'):
        return self.client.post(f'/api/orders/{order}/pay', json=dict(transaction_code=tx, payment_result=result))

    def scalar(self, sql):
        return self.con.execute(sql).fetchone()[0]

    def snapshot(self):
        return list(self.con.iterdump())

    def test_cancelled_show_late_confirmation_and_replay(self):
        self.login(1)
        order = self.hold().json['order_code']
        self.con.execute("UPDATE showtimes SET state='CANCELLED', cancelled_at=1000000")
        self.con.execute("UPDATE booking_orders SET state='VOID'")
        self.con.execute("DELETE FROM seat_holds")
        self.clock.return_value = 601000
        result = self.pay(order).json
        self.assertEqual(result['outcome'], 'REFUND_REQUIRED')
        self.assertEqual(self.scalar('SELECT state FROM booking_orders'), 'REFUND_REQUIRED')
        saved = self.snapshot()
        self.assertEqual(self.pay(order).json, result)
        self.assertEqual(self.snapshot(), saved)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM tickets'), 0)

    def test_server_clock_and_session_fields(self):
        self.login(1)
        order = self.client.post('/api/orders/hold', json=dict(show_id=1,seat_ids=[1],channel='ONLINE',actor_id=2,now=0)).json
        self.assertEqual((order['held_at'],order['expires_at']), (1000,601000))
        self.assertEqual(self.scalar('SELECT actor_id FROM booking_orders'),1)
        held = self.client.get('/api/shows/1/seats?now=999999').json['seats'][0]
        self.assertEqual((held['state'],held['expires_at']), ('HELD',601000))
        self.clock.return_value = 600000  # 599 seconds after hold
        response = self.pay(order['order_code']).json
        self.assertEqual(response['outcome'], 'APPROVED')
        self.assertEqual(self.scalar('SELECT received_at FROM payment_events'), 600000)

    def test_exact_600_all_seats_available(self):
        self.login(1)
        order = self.hold().json['order_code']
        self.clock.return_value = 601000
        result = self.pay(order).json
        self.assertEqual((result['outcome'],len(result['tickets'])), ('APPROVED',2))
        before = self.snapshot()
        self.assertEqual(self.pay(order).json, result)
        self.assertEqual(self.snapshot(), before)

    def test_exact_600_one_seat_lost(self):
        self.login(1)
        order = self.hold().json['order_code']
        self.clock.return_value = 601000
        self.assertEqual(self.hold([2]).status_code, 201)
        self.assertEqual(self.pay(order).json['outcome'],'REFUND_REQUIRED')
        self.assertEqual(self.scalar('SELECT count(*) FROM tickets'),0)
        self.assertEqual(self.scalar('SELECT count(*) FROM seat_holds'),1)

    def test_session_and_object_permissions_leave_database_intact(self):
        self.login(1)
        order = self.hold().json['order_code']
        with self.client.session_transaction() as sess:
            sess.clear()
        before = self.snapshot()
        self.assertEqual(self.hold([3]).status_code,401)
        self.assertEqual(self.pay(order).status_code,401)
        self.assertEqual(self.client.get('/api/orders/'+order).status_code,401)
        self.login(3)
        self.assertEqual(self.pay(order).status_code,403)
        self.assertEqual(self.client.get('/api/orders/'+order).status_code,403)
        self.assertEqual(self.hold([3],'COUNTER').status_code,403)
        self.assertEqual(self.snapshot(),before)

    def test_transaction_code_bound_to_order(self):
        self.login(1)
        first = self.hold([1]).json['order_code']
        second = self.hold([2]).json['order_code']
        self.assertEqual(self.pay(first).json['outcome'],'APPROVED')
        before = self.snapshot()
        self.assertEqual(self.pay(second).status_code,409)
        self.assertEqual(self.snapshot(),before)

    def test_expired_counter_has_zero_receipts_and_replays(self):
        self.login(2)
        order = self.hold(channel='COUNTER').json['order_code']
        self.clock.return_value = 301000
        result = self.pay(order).json
        self.assertEqual(result['outcome'],'REJECTED_EXPIRED')
        for table in ('seat_holds','tickets'):
            self.assertEqual(self.scalar('SELECT COUNT(*) FROM '+table),0)
        self.assertEqual(self.scalar('SELECT amount_vnd FROM payment_events'),0)
        before = self.snapshot()
        self.assertEqual(self.pay(order).json,result)
        self.assertEqual(self.snapshot(),before)

    def test_declined_preserves_deadline_and_original_response(self):
        self.login(1)
        order = self.hold().json['order_code']
        self.clock.return_value = 3000
        declined = self.pay(order,'declined','FAILED').json
        self.assertEqual((declined['outcome'],declined['expires_at'],declined['remaining_ms']),('DECLINED',601000,598000))
        self.assertEqual(self.scalar('SELECT count(*) FROM seat_holds'),2)
        self.clock.return_value = 4000
        self.assertEqual(self.pay(order,'approved').json['outcome'],'APPROVED')
        self.assertEqual(self.pay(order,'declined','FAILED').json,declined)
