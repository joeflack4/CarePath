"""The feed's database: SQLite in memory, so it starts empty each time the service does."""
import sqlite3
from datetime import datetime, timezone

# Messages kept. Older ones are dropped, with the orders and results they were the last to change.
MAX_MESSAGES = 500

SCHEMA = """
CREATE TABLE messages (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    control_id    TEXT,                -- MSH-10
    message_time  TEXT,                -- MSH-7, when the lab sent it
    received_at   TEXT NOT NULL,
    processing_ms REAL NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('processed', 'rejected', 'duplicate')),
    ack_code      TEXT NOT NULL,       -- AA, AE or AR
    error         TEXT,
    raw           TEXT NOT NULL
);
CREATE UNIQUE INDEX one_processed_per_control_id ON messages (control_id) WHERE status = 'processed';

CREATE TABLE patients (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    mrn         TEXT NOT NULL UNIQUE,
    family_name TEXT,
    given_name  TEXT,
    birth_date  TEXT,
    sex         TEXT
);

CREATE TABLE orders (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    filler_order TEXT NOT NULL UNIQUE, -- OBR-3
    patient_id   INTEGER NOT NULL REFERENCES patients (id),
    message_id   INTEGER NOT NULL REFERENCES messages (id) ON DELETE CASCADE  -- The last to change it
);
CREATE INDEX orders_by_message ON orders (message_id);

CREATE TABLE results (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL REFERENCES orders (id) ON DELETE CASCADE,
    loinc       TEXT NOT NULL,
    value_num   REAL,
    value_text  TEXT,
    unit        TEXT NOT NULL,
    ref_low     REAL NOT NULL,
    ref_high    REAL NOT NULL,
    flag        TEXT,                  -- N, L, H, LL, HH or A
    status      TEXT NOT NULL CHECK (status IN ('F', 'C')),  -- Final or corrected
    version     INTEGER NOT NULL DEFAULT 1,
    observed_at TEXT NOT NULL,
    UNIQUE (order_id, loinc)
);
"""


def open_db() -> sqlite3.Connection:
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA)
    return db


def iso(time: datetime) -> str:
    return time.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def rows(db: sqlite3.Connection, sql: str, *values) -> list[dict]:
    return [dict(row) for row in db.execute(sql, values)]


def list_patients(db: sqlite3.Connection) -> list[dict]:
    return rows(db, """
        SELECT p.*, COUNT(r.id) AS results, COALESCE(SUM(r.flag <> 'N'), 0) AS abnormal
        FROM patients p LEFT JOIN orders o ON o.patient_id = p.id LEFT JOIN results r ON r.order_id = o.id
        GROUP BY p.id ORDER BY p.family_name, p.given_name""")


def feed_report(db: sqlite3.Connection) -> dict:
    """The feed's health, over the stored messages."""
    [totals] = rows(db, """
        SELECT COUNT(*) AS received, COALESCE(SUM(status = 'processed'), 0) AS processed,
               COALESCE(SUM(status = 'rejected'), 0) AS rejected, COALESCE(SUM(status = 'duplicate'), 0) AS duplicate
        FROM messages""")
    [timing] = rows(db, """
        SELECT ROUND(AVG((julianday(received_at) - julianday(message_time)) * 86400), 1) AS average_delay_s,
               ROUND(MAX((julianday(received_at) - julianday(message_time)) * 86400), 1) AS longest_delay_s,
               ROUND(AVG(processing_ms), 2) AS average_processing_ms, MAX(received_at) AS last_received
        FROM messages""")
    return {
        "totals": totals,
        "timing": timing,
        "max_messages": MAX_MESSAGES,
        "rejections": rows(db, """
            SELECT error, ack_code, COUNT(*) AS count, MAX(received_at) AS last_seen FROM messages
            WHERE status = 'rejected' GROUP BY error, ack_code ORDER BY count DESC, last_seen DESC LIMIT 10"""),
        "hourly": rows(db, """
            SELECT strftime('%Y-%m-%dT%H:00:00Z', received_at) AS hour, COUNT(*) AS received,
                   SUM(status = 'processed') AS processed, SUM(status = 'rejected') AS rejected,
                   SUM(status = 'duplicate') AS duplicate
            FROM messages GROUP BY hour ORDER BY hour DESC LIMIT 6"""),
        "recent": rows(db, """
            SELECT id, control_id, received_at, status, ack_code, error FROM messages ORDER BY id DESC LIMIT 10"""),
    }
