-- PSE.G104 | Kiến trúc và thiết kế v1.0 | SQLite
-- Khởi tạo trên tệp CSDL mới. Mỗi kết nối ứng dụng phải bật foreign_keys.
-- Timestamp: Unix epoch mili giây UTC. Số tiền: VND, kiểu INTEGER.
-- Trình tự giao dịch nghiệp vụ nằm tại mục 4.5–4.7 của hồ sơ thiết kế.
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;

BEGIN IMMEDIATE;

CREATE TABLE accounts (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('ADMIN', 'SCHEDULER', 'MANAGER', 'CASHIER', 'CUSTOMER')),
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
) STRICT;

CREATE TABLE films (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL CHECK (length(trim(title)) > 0),
    duration_min INTEGER NOT NULL CHECK (duration_min > 0),
    is_listed INTEGER NOT NULL DEFAULT 1 CHECK (is_listed IN (0, 1))
) STRICT;

CREATE TABLE rooms (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL COLLATE NOCASE UNIQUE,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
) STRICT;

CREATE TABLE seats (
    id INTEGER PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    label TEXT NOT NULL COLLATE NOCASE,
    is_enabled INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0, 1)),
    UNIQUE (room_id, label),
    UNIQUE (id, room_id)
) STRICT;

CREATE TABLE showtimes (
    id INTEGER PRIMARY KEY,
    film_id INTEGER NOT NULL REFERENCES films(id),
    room_id INTEGER NOT NULL REFERENCES rooms(id),
    start_at INTEGER NOT NULL,
    end_at INTEGER NOT NULL CHECK (end_at > start_at),
    state TEXT NOT NULL DEFAULT 'DRAFT' CHECK (state IN ('DRAFT', 'PUBLISHED', 'CANCELLED')),
    film_title TEXT NOT NULL,
    room_name TEXT NOT NULL,
    price_vnd INTEGER NOT NULL CHECK (price_vnd >= 0),
    revision INTEGER NOT NULL DEFAULT 1 CHECK (revision > 0),
    published_at INTEGER,
    cancelled_at INTEGER,
    UNIQUE (id, room_id),
    CHECK (
        (state = 'DRAFT' AND published_at IS NULL AND cancelled_at IS NULL) OR
        (state = 'PUBLISHED' AND published_at IS NOT NULL AND cancelled_at IS NULL) OR
        (state = 'CANCELLED' AND published_at IS NOT NULL AND cancelled_at >= published_at
            AND cancelled_at IS NOT NULL)
    )
) STRICT;

-- Equal to a 15-minute cleaning buffer is allowed.
CREATE INDEX showtimes_room_active ON showtimes (room_id, start_at, end_at)
    WHERE state IN ('DRAFT', 'PUBLISHED');
CREATE INDEX showtimes_published_date ON showtimes (start_at, film_id)
    WHERE state = 'PUBLISHED';
CREATE INDEX showtimes_film_start ON showtimes (film_id, start_at);

CREATE TRIGGER showtimes_check_slot_insert
BEFORE INSERT ON showtimes
WHEN NEW.state IN ('DRAFT', 'PUBLISHED')
BEGIN
    SELECT RAISE(ABORT, 'SCHEDULE_CONFLICT')
    WHERE EXISTS (
        SELECT 1 FROM showtimes AS s
        WHERE s.room_id = NEW.room_id AND s.state IN ('DRAFT', 'PUBLISHED')
          AND s.start_at < NEW.end_at + 900000
          AND NEW.start_at < s.end_at + 900000
    );
END;

CREATE TRIGGER showtimes_check_slot_update
BEFORE UPDATE OF room_id, start_at, end_at, state ON showtimes
WHEN NEW.state IN ('DRAFT', 'PUBLISHED')
BEGIN
    SELECT RAISE(ABORT, 'SCHEDULE_CONFLICT')
    WHERE EXISTS (
        SELECT 1 FROM showtimes AS s
        WHERE s.id <> OLD.id AND s.room_id = NEW.room_id
          AND s.state IN ('DRAFT', 'PUBLISHED')
          AND s.start_at < NEW.end_at + 900000
          AND NEW.start_at < s.end_at + 900000
    );
END;

-- Snapshot the available seats when publishing the show.
CREATE TABLE showtime_seats (
    show_id INTEGER NOT NULL,
    seat_id INTEGER NOT NULL,
    room_id INTEGER NOT NULL,
    seat_label TEXT NOT NULL,
    PRIMARY KEY (show_id, seat_id),
    UNIQUE (show_id, seat_label),
    FOREIGN KEY (show_id, room_id) REFERENCES showtimes(id, room_id),
    FOREIGN KEY (seat_id, room_id) REFERENCES seats(id, room_id)
) STRICT;

CREATE TABLE booking_orders (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    show_id INTEGER NOT NULL REFERENCES showtimes(id),
    actor_id INTEGER NOT NULL REFERENCES accounts(id),
    channel TEXT NOT NULL CHECK (channel IN ('COUNTER', 'ONLINE')),
    kind TEXT NOT NULL DEFAULT 'SALE' CHECK (kind IN ('SALE', 'EXCHANGE')),
    state TEXT NOT NULL
        CHECK (state IN ('HELD', 'EXPIRED', 'PAID', 'REFUND_REQUIRED', 'VOID')),
    held_at INTEGER NOT NULL,
    expires_at INTEGER NOT NULL,
    UNIQUE (id, show_id),
    CHECK (kind <> 'EXCHANGE' OR channel = 'ONLINE'),
    CHECK (
        (channel = 'COUNTER' AND expires_at = held_at + 300000) OR
        (channel = 'ONLINE' AND expires_at = held_at + 600000)
    )
) STRICT;

CREATE INDEX booking_orders_expiry ON booking_orders (expires_at, id) WHERE state = 'HELD';
CREATE INDEX booking_orders_show_state ON booking_orders (show_id, state);

-- Historical selection, retained after expiry or cancellation.
CREATE TABLE order_items (
    order_id INTEGER NOT NULL,
    show_id INTEGER NOT NULL,
    seat_id INTEGER NOT NULL,
    position INTEGER NOT NULL CHECK (position BETWEEN 1 AND 8),
    price_vnd INTEGER NOT NULL CHECK (price_vnd >= 0),
    PRIMARY KEY (order_id, show_id, seat_id),
    UNIQUE (order_id, position),
    FOREIGN KEY (order_id, show_id) REFERENCES booking_orders(id, show_id),
    FOREIGN KEY (show_id, seat_id) REFERENCES showtime_seats(show_id, seat_id)
) STRICT;

-- Only active claims are stored here. Expiry belongs to the order.
CREATE TABLE seat_holds (
    show_id INTEGER NOT NULL,
    seat_id INTEGER NOT NULL,
    order_id INTEGER NOT NULL,
    PRIMARY KEY (show_id, seat_id),
    FOREIGN KEY (order_id, show_id, seat_id)
        REFERENCES order_items(order_id, show_id, seat_id)
) STRICT;

CREATE INDEX seat_holds_order ON seat_holds (order_id);

CREATE TABLE payment_events (
    id INTEGER PRIMARY KEY,
    transaction_code TEXT NOT NULL UNIQUE,
    order_id INTEGER NOT NULL REFERENCES booking_orders(id),
    outcome TEXT NOT NULL CHECK (
        outcome IN ('APPROVED', 'DECLINED', 'REFUND_REQUIRED', 'REJECTED_EXPIRED')
    ),
    received_at INTEGER NOT NULL,
    amount_vnd INTEGER NOT NULL CHECK (amount_vnd >= 0)
) STRICT;

-- A confirmed charge is unique even if separate codes arrive for the same order.
CREATE UNIQUE INDEX payment_one_charge_per_order ON payment_events (order_id)
    WHERE outcome IN ('APPROVED', 'REFUND_REQUIRED');
CREATE INDEX payment_events_order ON payment_events (order_id);

CREATE TABLE tickets (
    id INTEGER PRIMARY KEY,
    code TEXT NOT NULL UNIQUE,
    order_id INTEGER NOT NULL,
    original_order_id INTEGER NOT NULL REFERENCES booking_orders(id),
    show_id INTEGER NOT NULL,
    seat_id INTEGER NOT NULL,
    replaces_ticket_id INTEGER UNIQUE REFERENCES tickets(id),
    price_vnd INTEGER NOT NULL CHECK (price_vnd >= 0),
    status TEXT NOT NULL CHECK (
        status IN ('VALID', 'NEEDS_REFUND_OR_EXCHANGE', 'REFUNDED', 'EXCHANGED')
    ),
    issued_at INTEGER NOT NULL,
    invalidated_at INTEGER,
    printed_at INTEGER,
    checked_in_at INTEGER,
    reprint_count INTEGER NOT NULL DEFAULT 0 CHECK (reprint_count >= 0),
    UNIQUE (order_id, show_id, seat_id),
    FOREIGN KEY (order_id, show_id, seat_id) REFERENCES order_items(order_id, show_id, seat_id),
    CHECK ((status = 'VALID' AND invalidated_at IS NULL) OR
           (status <> 'VALID' AND invalidated_at IS NOT NULL AND invalidated_at >= issued_at)),
    CHECK (printed_at IS NULL OR printed_at >= issued_at),
    CHECK (checked_in_at IS NULL OR checked_in_at >= issued_at),
    CHECK ((replaces_ticket_id IS NULL AND original_order_id = order_id) OR
           (replaces_ticket_id IS NOT NULL AND original_order_id <> order_id
               AND replaces_ticket_id <> id))
) STRICT;

CREATE UNIQUE INDEX tickets_one_valid_per_seat ON tickets (show_id, seat_id)
    WHERE status = 'VALID';
CREATE INDEX tickets_by_original_order ON tickets (original_order_id);
CREATE INDEX tickets_report_period ON tickets (show_id, issued_at, invalidated_at);

CREATE TRIGGER seat_holds_need_available_seat
BEFORE INSERT ON seat_holds
BEGIN
    SELECT RAISE(ABORT, 'SEAT_ALREADY_SOLD')
    WHERE EXISTS (
        SELECT 1 FROM tickets
        WHERE show_id = NEW.show_id AND seat_id = NEW.seat_id AND status = 'VALID'
    );
END;

CREATE TRIGGER tickets_require_released_hold
BEFORE INSERT ON tickets
WHEN NEW.status = 'VALID'
BEGIN
    SELECT RAISE(ABORT, 'SEAT_STILL_HELD')
    WHERE EXISTS (
        SELECT 1 FROM seat_holds WHERE show_id = NEW.show_id AND seat_id = NEW.seat_id
    );
END;

CREATE TABLE ticket_actions (
    id INTEGER PRIMARY KEY,
    request_code TEXT NOT NULL UNIQUE,
    ticket_id INTEGER NOT NULL REFERENCES tickets(id),
    replacement_id INTEGER UNIQUE REFERENCES tickets(id),
    actor_id INTEGER NOT NULL REFERENCES accounts(id),
    kind TEXT NOT NULL CHECK (kind IN ('REFUND', 'EXCHANGE')),
    outcome TEXT NOT NULL CHECK (outcome IN ('COMPLETED', 'REJECTED')),
    happened_at INTEGER NOT NULL,
    reason TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    refund_vnd INTEGER CHECK (refund_vnd IS NULL OR refund_vnd >= 0),
    refund_receipt TEXT UNIQUE,
    CHECK (
        (outcome = 'REJECTED' AND replacement_id IS NULL AND refund_vnd IS NULL
            AND refund_receipt IS NULL) OR
        (outcome = 'COMPLETED' AND kind = 'REFUND' AND replacement_id IS NULL
            AND refund_vnd IS NOT NULL AND refund_receipt IS NOT NULL) OR
        (outcome = 'COMPLETED' AND kind = 'EXCHANGE' AND replacement_id IS NOT NULL
            AND replacement_id <> ticket_id AND refund_vnd IS NULL AND refund_receipt IS NULL)
    )
) STRICT;

CREATE UNIQUE INDEX ticket_actions_one_completion ON ticket_actions (ticket_id)
    WHERE outcome = 'COMPLETED';
CREATE INDEX ticket_actions_history ON ticket_actions (ticket_id, happened_at);

CREATE TABLE audit_events (
    id INTEGER PRIMARY KEY,
    happened_at INTEGER NOT NULL,
    actor_id INTEGER REFERENCES accounts(id),
    source TEXT NOT NULL CHECK (source IN ('USER', 'PAYMENT_SIM', 'SYSTEM')),
    action TEXT NOT NULL,
    entity_type TEXT NOT NULL,
    entity_code TEXT NOT NULL,
    outcome TEXT NOT NULL,
    request_code TEXT UNIQUE,
    reprint_count INTEGER CHECK (reprint_count IS NULL OR reprint_count >= 0),
    CHECK (source <> 'USER' OR actor_id IS NOT NULL)
) STRICT;

CREATE INDEX audit_events_entity ON audit_events (entity_type, entity_code, happened_at);

PRAGMA user_version = 1;
COMMIT;
