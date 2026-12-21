"""Stores one ORU^R01 message and writes its acknowledgement."""
import re
import sqlite3
import time
from datetime import datetime, timezone
from typing import NamedTuple, Optional
from uuid import uuid4

from features.lab_feed.catalog import FLAGS, TESTS
from features.lab_feed.hl7 import Hl7Error, Message, Segment, format_time, parse_time
from features.lab_feed.store import MAX_MESSAGES, iso

NUMBER = r"[+-]?\d+(?:\.\d+)?"


class Rejected(Exception):
    """AE: something in the message is wrong. AR: we don't take this kind of message."""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code


class Result(NamedTuple):
    set_id: str
    loinc: str
    value_num: Optional[float]
    value_text: Optional[str]
    unit: str
    low: float
    high: float
    flag: Optional[str]
    status: str
    observed_at: str


def build_ack(code: str, control_id: str = "", error: Optional[str] = None, msh: Optional[Segment] = None) -> str:
    sender = f"{msh.field(3)}|{msh.field(4)}" if msh else "|"
    now = format_time(datetime.now(timezone.utc))
    lines = [
        f"MSH|^~\\&|LABFEED|DEMO|{sender}|{now}||ACK^R01|ACK{uuid4().hex[:16]}|P|2.5.1",
        f"MSA|{code}|{control_id}",
    ]
    if error:
        text = re.sub(r"[|^~\\&\r\n]", " ", error)[:120]
        lines[1] += f"|{text}"
        lines.append(f"ERR||{'MSH' if code == 'AR' else 'OBX'}|207|E|||{text}")
    return "\r".join(lines)


def _read_result(obx: Segment, order_time: Optional[datetime]) -> Result:
    set_id = obx.field(1)

    def reject(reason: str):
        raise Rejected("AE", f"OBX-{set_id}: {reason}")

    loinc, system = obx.component(3, 1), obx.component(3, 3)
    if system not in ("", "LN"):
        reject(f"unsupported coding system {system}")
    test = TESTS.get(loinc)
    if not test:
        reject(f"unknown test code {loinc or '(none)'}")
    status = obx.field(11)
    if status not in ("F", "C"):
        reject(f"result status {status or '(none)'} is not supported (use F or C)")

    value_type, value = obx.field(2), obx.text(5)
    if value_type not in ("NM", "ST"):
        reject(f"unsupported value type {value_type or '(none)'}")
    number = None
    if value_type == "NM":
        if not re.fullmatch(NUMBER, value.strip()):
            reject(f'value "{value}" is not numeric')
        number = float(value)
    unit = obx.component(6) or test.unit
    if unit != test.unit:
        reject(f"unit {unit} does not match expected {test.unit} for {loinc}")

    reference = re.fullmatch(rf"\s*({NUMBER})\s*-\s*({NUMBER})\s*", obx.text(7))
    low, high = (float(reference[1]), float(reference[2])) if reference else (test.low, test.high)
    flag = obx.field(8) or None
    if flag and flag not in FLAGS:
        reject(f"unknown abnormal flag {flag}")
    if not flag and number is not None:
        flag = "L" if number < low else "H" if number > high else "N"
    observed = parse_time(obx.field(14)) or order_time
    if not observed:
        reject("no observation time (OBX-14 or OBR-7)")
    return Result(
        set_id, loinc, number, value if value_type == "ST" else None, unit, low, high, flag, status, iso(observed)
    )


def _store(db: sqlite3.Connection, message: Message, message_id: int) -> None:
    """Read the patient, order and results, and save them."""
    pid, obr = message.first("PID"), message.first("OBR")
    if not pid:
        raise Rejected("AE", "PID segment is missing")
    ids = pid.repeats(3)
    chosen = next((i for i in ids if message.component(i, 5) == "MR"), ids[0] if ids else "")
    mrn = message.component(chosen, 1)
    if not mrn:
        raise Rejected("AE", "PID-3 patient identifier is missing")
    if not obr:
        raise Rejected("AE", "OBR segment is missing")
    filler = obr.component(3) or obr.component(2)
    if not filler:
        raise Rejected("AE", "OBR-3 filler order number is missing")
    order_time = parse_time(obr.field(7)) or parse_time(obr.field(14))
    results = [_read_result(obx, order_time) for obx in message.all("OBX")]
    if not results:
        raise Rejected("AE", "No OBX result segments")

    born = parse_time(pid.field(7))
    [(patient_id,)] = db.execute(
        """INSERT INTO patients (mrn, family_name, given_name, birth_date, sex) VALUES (?, ?, ?, ?, ?)
           ON CONFLICT (mrn) DO UPDATE SET family_name = excluded.family_name, given_name = excluded.given_name,
             birth_date = excluded.birth_date, sex = excluded.sex RETURNING id""",
        (mrn, pid.component(5, 1), pid.component(5, 2), born and born.date().isoformat(), pid.field(8)),
    )
    [(order_id, order_patient)] = db.execute(
        """INSERT INTO orders (filler_order, patient_id, message_id) VALUES (?, ?, ?)
           ON CONFLICT (filler_order) DO UPDATE SET message_id = excluded.message_id RETURNING id, patient_id""",
        (filler, patient_id, message_id),
    )
    if order_patient != patient_id:
        raise Rejected("AE", f"Order {filler} belongs to a different patient")

    for result in results:
        exists = db.execute(
            "SELECT 1 FROM results WHERE order_id = ? AND loinc = ?", (order_id, result.loinc)
        ).fetchone()
        if exists and result.status == "F":
            raise Rejected("AE", f"OBX-{result.set_id}: {result.loinc} is already final for order {filler}; "
                                 "send status C to correct it")
        db.execute(
            """INSERT INTO results
                 (order_id, loinc, value_num, value_text, unit, ref_low, ref_high, flag, status, observed_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (order_id, loinc) DO UPDATE SET value_num = excluded.value_num,
                 value_text = excluded.value_text, unit = excluded.unit, ref_low = excluded.ref_low,
                 ref_high = excluded.ref_high, flag = excluded.flag, status = excluded.status,
                 observed_at = excluded.observed_at, version = version + 1""",
            (order_id, *result[1:]),
        )


def process_message(db: sqlite3.Connection, raw: str) -> str:
    """Store a message and return its acknowledgement. A rejected one only adds to the message log."""
    started = time.perf_counter()
    received_at = iso(datetime.now(timezone.utc))
    control_id, sent, msh = "", None, None

    def log(status: str, ack_code: str, error: Optional[str] = None) -> int:
        return db.execute(
            """INSERT INTO messages (control_id, message_time, received_at, processing_ms, status, ack_code, error, raw)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (control_id or None, sent and iso(sent), received_at, (time.perf_counter() - started) * 1000,
             status, ack_code, error, raw),
        ).lastrowid

    try:
        try:
            message = Message(raw)
        except Hl7Error as error:
            raise Rejected("AR", str(error)) from None
        msh = message.first("MSH")
        control_id, sent = msh.field(10), parse_time(msh.field(7))
        if (msh.component(9, 1), msh.component(9, 2)) != ("ORU", "R01"):
            raise Rejected("AR", f"Unsupported message type {msh.field(9) or '(none)'}")
        if not control_id:
            raise Rejected("AR", "MSH-10 message control id is missing")
        if not msh.field(12).startswith("2."):
            raise Rejected("AR", f"Unsupported HL7 version {msh.field(12) or '(none)'}")

        with db:  # All of the message is stored, or none of it
            first = db.execute(
                "SELECT id FROM messages WHERE control_id = ? AND status = 'processed'", (control_id,)
            ).fetchone()
            if first:
                log("duplicate", "AA", f"Duplicate of message {first['id']}")
            else:
                message_id = log("processed", "AA")
                _store(db, message, message_id)
                db.execute(
                    "UPDATE messages SET processing_ms = ? WHERE id = ?",
                    ((time.perf_counter() - started) * 1000, message_id),
                )
        ack = build_ack("AA", control_id, msh=msh)
    except Rejected as rejection:
        with db:
            log("rejected", rejection.code, str(rejection))
        ack = build_ack(rejection.code, control_id, str(rejection), msh)

    with db:
        db.execute("DELETE FROM messages WHERE id <= (SELECT MAX(id) FROM messages) - ?", (MAX_MESSAGES,))
    return ack
