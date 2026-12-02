from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from db import connect, initialize
from ticket_service import TicketError, TicketService


class TicketTransactionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "test.db"
        initialize(self.path)
        self.con = connect(self.path)
        self.con.executescript("""
        INSERT INTO accounts(id,username,password_hash,role) VALUES (1,'u','x','CUSTOMER');
        INSERT INTO films(id,title,duration_min) VALUES (1,'Film',100);
        INSERT INTO rooms(id,name) VALUES (1,'R1');
        INSERT INTO seats(id,room_id,label) VALUES (1,1,'A1'),(2,1,'A2'),(3,1,'A3');
        INSERT INTO showtimes(id,film_id,room_id,state,start_at,end_at,film_title,room_name,price_vnd,published_at) VALUES (1,1,1,'PUBLISHED',1000000,2000000,'Film','R1',90000,999999);
        INSERT INTO showtime_seats(show_id,seat_id,room_id,seat_label) VALUES (1,1,1,'A1'),(1,2,1,'A2'),(1,3,1,'A3');
        """)
        self.svc = TicketService(self.con)

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def test_hold_and_payment_issue_one_ticket_per_seat(self):
        order = self.svc.hold_order(1, [1, 2], 'ONLINE', 1, current=1000)
        result = self.svc.pay_order(order['order_code'], 'TXN-01', 'SUCCESS', current=2000)
        self.assertEqual(result['status'], 'PAID')
        self.assertEqual(len(result['tickets']), 2)
        retry = self.svc.pay_order(order['order_code'], 'TXN-01', 'SUCCESS', current=3000)
        self.assertEqual(retry, result)

    def test_atomic_rejection_does_not_hold_partial_order(self):
        self.svc.hold_order(1, [1], 'ONLINE', 1, current=1000)
        with self.assertRaises(TicketError) as error:
            self.svc.hold_order(1, [1, 2], 'ONLINE', 1, current=2000)
        self.assertEqual(error.exception.code, 'SEAT_UNAVAILABLE')
        free = self.svc.seat_map(1, current=2000)
        self.assertEqual(next(x for x in free if x['seat_id'] == 2)['state'], 'AVAILABLE')

    def test_online_late_payment_rechecks_complete_order(self):
        first = self.svc.hold_order(1, [1, 2], 'ONLINE', 1, current=1000)
        second = self.svc.hold_order(1, [1], 'ONLINE', 1, current=601001)
        result = self.svc.pay_order(first['order_code'], 'TXN-LATE', 'SUCCESS', current=601001)
        self.assertEqual(second['status'], 'HELD')
        self.assertEqual(result['status'], 'REFUND_REQUIRED')

    def test_counter_hold_expires_at_300_seconds(self):
        order = self.svc.hold_order(1, [3], 'COUNTER', 1, current=1000)
        self.assertEqual(order['expires_at'], 301000)
        result = self.svc.pay_order(order['order_code'], 'TXN-COUNTER', 'SUCCESS', current=301000)
        self.assertEqual(result['status'], 'REJECTED_EXPIRED')


if __name__ == '__main__':
    unittest.main()

