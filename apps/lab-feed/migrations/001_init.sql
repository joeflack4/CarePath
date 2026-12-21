-- Hand-written migration 001: raw messages, patients, orders, results.
CREATE TABLE messages (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  control_id    TEXT,                       -- MSH-10
  message_type  TEXT,                       -- MSH-9, e.g. ORU^R01
  message_time  TEXT,                       -- MSH-7 as ISO-8601 (when the lab sent it)
  received_at   TEXT NOT NULL,              -- when we received it (ISO-8601)
  processed_at  TEXT,
  status        TEXT NOT NULL CHECK (status IN ('processed','error','duplicate')),
  ack_code      TEXT NOT NULL,              -- AA, AE, AR
  error         TEXT,
  raw           TEXT NOT NULL
);
-- Only one successfully processed message per control id; the rest are 'duplicate'.
CREATE UNIQUE INDEX ux_messages_processed_control ON messages(control_id) WHERE status = 'processed';
CREATE INDEX ix_messages_received ON messages(received_at);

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
  filler_order TEXT NOT NULL UNIQUE,        -- OBR-3
  patient_id   INTEGER NOT NULL REFERENCES patients(id),
  panel_code   TEXT,
  panel_name   TEXT,
  observed_at  TEXT,
  message_id   INTEGER NOT NULL REFERENCES messages(id)
);

CREATE TABLE results (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  order_id     INTEGER NOT NULL REFERENCES orders(id),
  patient_id   INTEGER NOT NULL REFERENCES patients(id),
  loinc        TEXT NOT NULL,
  name         TEXT NOT NULL,
  value_num    REAL,
  value_text   TEXT,
  unit         TEXT,
  ref_low      REAL,
  ref_high     REAL,
  flag         TEXT,                        -- N, L, H, LL, HH, A
  status       TEXT NOT NULL CHECK (status IN ('F','C')),  -- final / corrected
  version      INTEGER NOT NULL DEFAULT 1,
  observed_at  TEXT NOT NULL,
  message_id   INTEGER NOT NULL REFERENCES messages(id),
  UNIQUE (order_id, loinc)
);
CREATE INDEX ix_results_patient ON results(patient_id, loinc, observed_at);