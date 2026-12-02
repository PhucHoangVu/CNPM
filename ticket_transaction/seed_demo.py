from __future__ import annotations

from db import DEFAULT_DB, connect, initialize


initialize(DEFAULT_DB)
with connect(DEFAULT_DB) as con:
    con.executescript("""
    DELETE FROM audit_events; DELETE FROM ticket_actions; DELETE FROM tickets; DELETE FROM payment_events;
    DELETE FROM seat_holds; DELETE FROM order_items; DELETE FROM booking_orders; DELETE FROM showtime_seats;
    DELETE FROM showtimes; DELETE FROM seats; DELETE FROM rooms; DELETE FROM films; DELETE FROM accounts;
    INSERT INTO accounts(id,username,password_hash,role) VALUES (1,'demo_customer','demo','CUSTOMER');
    INSERT INTO films(id,title,duration_min) VALUES (1,'Demo Film',120);
    INSERT INTO rooms(id,name) VALUES (1,'Room 1');
    INSERT INTO seats(id,room_id,label) VALUES (1,1,'A1'),(2,1,'A2'),(3,1,'A3'),(4,1,'A4');
    INSERT INTO showtimes(id,film_id,room_id,state,start_at,end_at,film_title,room_name,price_vnd,published_at) VALUES (1,1,1,'PUBLISHED',2000000000000,2000007200000,'Demo Film','Room 1',90000,1999990000000);
    INSERT INTO showtime_seats(show_id,seat_id,room_id,seat_label) VALUES
      (1,1,1,'A1'),(1,2,1,'A2'),(1,3,1,'A3'),(1,4,1,'A4');
    """)
print(f"Created demo database: {DEFAULT_DB}")

