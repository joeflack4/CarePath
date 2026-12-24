"""Turns ORU^R01 messages into Observations in the shared patient record, and answers each one."""
import hashlib
import re
import time
import uuid
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Any, Dict, List, Mapping, NamedTuple, Optional

from features.lab_feed.catalog import BY_LOINC, PANEL_NAMES, PANELS, Test
from features.lab_feed.hl7 import Hl7Error, Message, Segment, format_time, parse_time
from features.patient_record.record import LAB_FEED, LABS, PatientRecord, taken_back
from features.patient_record.resources import FLAGS, iso, observation, patient
from service_db_api.db.base import DuplicateRecordError

MESSAGES = "hl7_messages"
KEEP_RAW = 4000  # Characters of each message kept in the log

SEED, LIVE = "seed", "live"
LOCAL = "L"  # The coding system of a code the lab made up itself


class Rejected(Exception):
    """AE: something in the content is wrong. AR: this isn't a message we handle at all."""

    def __init__(self, code: str, reason: str):
        super().__init__(reason)
        self.code = code


class Result(NamedTuple):
    set_id: str
    test: Test
    value: Optional[float]
    text: Optional[str]
    low: float
    high: float
    flag: Optional[str]
    corrected: bool
    at: str


class Report(NamedTuple):
    """What a valid message says."""

    control_id: str
    mrn: str
    family: str
    given: str
    birth_date: Optional[str]
    sex: str
    order: str
    panel: Optional[str]
    results: List[Result]


class Outcome(NamedTuple):
    status: str  # processed, error or duplicate
    ack_code: str
    ack: str
    error: Optional[str] = None


def build_ack(code: str, control_id: str = "", error: Optional[str] = None, message: Optional[Message] = None) -> str:
    header = message.first("MSH") if message else None
    to = f"{header.field(3)}|{header.field(4)}" if header else "|"
    text = re.sub(r"[|^~\\&\r\n]", " ", error or "")[:120]
    lines = [
        f"MSH|^~\\&|LABFEED|DEMO|{to}|{format_time(datetime.now(timezone.utc))}||ACK^R01|"
        f"{uuid.uuid4().hex[:20]}|P|2.5.1",
        f"MSA|{code}|{control_id}" + (f"|{text}" if text else ""),
    ]
    if text:
        lines.append(f"ERR||{'MSH' if code == 'AR' else 'OBX'}|207|E|||{text}")
    return "\r".join(lines)


def _named_patient(message: Message) -> str:
    """The patient a message says it's about, or ""."""
    pid = message.first("PID")
    ids = message.repeats(pid.field(3)) if pid else []
    chosen = next((i for i in ids if message.component(i, 5) == "MR"), ids[0] if ids else "")
    return message.component(chosen, 1)


def _order_number(message: Message) -> Optional[str]:
    """The order a message says it's about, also when it's rejected."""
    obr = message.first("OBR")
    number = obr and (message.component(obr.field(3), 1) or message.component(obr.field(2), 1))
    return number[:80] if number else None


def _is_mrn(text: str) -> bool:
    return re.fullmatch(r"[A-Za-z0-9.-]{1,50}", text) is not None


def _short(text: str) -> str:
    """Outside text, cut to fit in a reason."""
    return text[:40] or "(none)"


def _number(text: str) -> Optional[float]:
    return float(text) if re.fullmatch(r"[+-]?(\d+\.?\d*|\.\d+)", text.strip()) else None


def _read_result(
    message: Message, obx: Segment, order_time: Optional[datetime], matches: Mapping[str, str]
) -> Result:
    set_id = _short(obx.field(1))

    def reject(reason: str) -> Rejected:
        return Rejected("AE", f"OBX-{set_id}: {reason}")

    code, system = message.component(obx.field(3), 1), message.component(obx.field(3), 3)
    if system not in ("", "LN", LOCAL):
        raise reject(f"unsupported coding system {_short(system)}")
    test = BY_LOINC.get(matches.get(code, "") if system == LOCAL else code)
    if not test:
        raise reject(f"unknown test code {_short(code)}")
    status = obx.field(11)
    if status not in ("F", "C"):
        raise reject(f"result status {_short(status)} is not supported (use F or C)")

    kind, raw = obx.field(2), message.unescape(obx.field(5))
    value = text = None
    if kind == "NM":
        value = _number(raw)
        if value is None:
            raise reject(f'value "{_short(raw)}" is not numeric')
    elif kind == "ST":
        text = raw[:200]
    else:
        raise reject(f"unsupported value type {_short(kind)}")

    unit = message.component(obx.field(6), 1) or test.unit
    if unit != test.unit:
        raise reject(f"unit {_short(unit)} does not match expected {test.unit} for {test.loinc}")
    limits = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*-\s*(-?\d+(?:\.\d+)?)\s*", message.unescape(obx.field(7)))
    low, high = (float(limits[1]), float(limits[2])) if limits else (test.low, test.high)

    flag = obx.field(8) or None
    if flag and flag not in FLAGS:
        raise reject(f"unknown abnormal flag {_short(flag)}")
    if not flag and value is not None:
        flag = "L" if value < low else "H" if value > high else "N"

    at = parse_time(obx.field(14)) or order_time
    if not at:
        raise reject("no observation time (OBX-14 or OBR-7)")
    return Result(set_id, test, value, text, low, high, flag, status == "C", iso(at))


def read_report(message: Message, matches: Mapping[str, str] = MappingProxyType({})) -> Report:
    """
    Check a whole message before anything is stored. Raises Rejected.

    `matches` gives the standard code for a lab's own ones. Without a match, a lab's own code is unknown.
    """
    msh = message.first("MSH")
    kind = msh.field(9)
    if (message.component(kind, 1), message.component(kind, 2)) != ("ORU", "R01"):
        raise Rejected("AR", f"Unsupported message type {_short(kind)}")
    control_id = msh.field(10)
    if not control_id or len(control_id) > 199:
        raise Rejected("AR", "MSH-10 message control id is missing or too long")
    if not msh.field(12).startswith("2."):
        raise Rejected("AR", f"Unsupported HL7 version {_short(msh.field(12))}")

    pid = message.first("PID")
    if not pid:
        raise Rejected("AE", "PID segment is missing")
    mrn = _named_patient(message)
    if not mrn:
        raise Rejected("AE", "PID-3 patient identifier is missing")
    if not _is_mrn(mrn):
        raise Rejected("AE", "PID-3 patient identifier has characters that aren't allowed")
    name = next(iter(message.repeats(pid.field(5))), "")
    born = parse_time(pid.field(7))

    obr = message.first("OBR")
    if not obr:
        raise Rejected("AE", "OBR segment is missing")
    order = message.component(obr.field(3), 1) or message.component(obr.field(2), 1)
    if not order:
        raise Rejected("AE", "OBR-3 filler order number is missing")
    panel_code = message.component(obr.field(4), 1)
    panel = next((PANEL_NAMES[key] for key, (code, _) in PANELS.items() if code == panel_code), None)
    order_time = parse_time(obr.field(7)) or parse_time(obr.field(14))

    results = [_read_result(message, obx, order_time, matches) for obx in message.all("OBX")]
    if not results:
        raise Rejected("AE", "No OBX result segments")
    codes = [result.test.loinc for result in results]
    repeated = next((code for code in codes if codes.count(code) > 1), None)
    if repeated:
        raise Rejected("AE", f"{repeated} appears more than once in the message")
    return Report(
        control_id, mrn, message.component(name, 1)[:80], message.component(name, 2)[:80],
        born.date().isoformat() if born else None, pid.field(8)[:1], order[:80], panel, results,
    )


class Ingest:
    """
    Processes messages one at a time per order and per control id, across every copy of the app.

    The locks and the checks before the first write mean that a rejected message changes nothing but the log.
    If the store fails halfway, the sender gets AE and sends again: results this same message already stored
    are recognised and skipped.
    """

    def __init__(
        self, record: PatientRecord, max_messages: int = 300, matches: Mapping[str, str] = MappingProxyType({})
    ):
        self._record = record
        self._store = record.store
        self._max_messages = max_messages
        self._matches = matches
        self.source = LIVE  # SEED while the synthetic feed loads

    async def process(self, raw: str) -> Outcome:
        started, received = time.perf_counter(), datetime.now(timezone.utc)
        message = report = None
        try:
            message = Message(raw)
            report = read_report(message, self._matches)
            async with self._record.lock([f"control:{report.control_id}", f"order:{report.order}"]):
                if await self._store.find_one(MESSAGES, {"message_key": report.control_id}):
                    status, code, error = "duplicate", "AA", None
                else:
                    await self._store_report(report)
                    status, code, error = "processed", "AA", None
                # Logged under the lock, so a duplicate can't slip in before the log knows this message
                await self._log(message, raw, received, started, status, code, error, report)
        except (Hl7Error, Rejected) as problem:
            status, code, error = "error", getattr(problem, "code", "AR"), str(problem)
            await self._log(message, raw, received, started, status, code, error, report)
        header = message.first("MSH") if message else None
        ack = build_ack(code, header.field(10) if header else "", error, message)
        return Outcome(status, code, ack, error)

    async def _store_report(self, report: Report) -> None:
        known = await self._record.patient(report.mrn)
        if known and report.birth_date and known.get("birthDate") not in (None, report.birth_date):
            raise Rejected("AE", f"Birth date does not match the record of patient {report.mrn}")
        existing = {r["resource"]["code"]["coding"][0]["code"]: r for r in await self._record.order(report.order)}
        if any(r["mrn"] != report.mrn for r in existing.values()):
            raise Rejected("AE", f"Order {_short(report.order)} belongs to a different patient")

        changes = []
        for result in report.results:
            current = existing.get(result.test.loinc)
            if current and current["message_key"] == report.control_id:
                continue  # Stored by an earlier, interrupted try of this message
            if current and not result.corrected and not taken_back(current):  # A result that was taken back may come again
                raise Rejected("AE", f"OBX-{result.set_id}: {result.test.loinc} is already final for order "
                                     f"{_short(report.order)}; send status C to correct it")
            changes.append((result, current))

        # Everything is checked. Only writes from here on.
        if not known:
            await self._record.add_patient(
                patient(report.mrn, report.family, report.given, report.birth_date, report.sex), LAB_FEED
            )
        for result, current in changes:
            key = hashlib.sha256(f"{report.order}|{result.test.loinc}".encode()).hexdigest()[:24]
            resource = observation(
                f"lab-{key}", report.mrn, LABS, result.test.loinc, result.test.name, result.at,
                result.value, result.test.unit, result.text, result.flag, result.low, result.high,
                status="corrected" if result.corrected else "final",
            )
            if current:
                await self._record.correct(current, resource, message_key=report.control_id)
            else:
                await self._record.add(
                    resource, LABS, order=report.order, panel=report.panel, message_key=report.control_id
                )

    async def _log(self, message, raw, received, started, status, code, error, report) -> None:
        header = message.first("MSH") if message else None
        named = _named_patient(message) if message else ""
        sent = parse_time(header.field(7)) if header else None
        entry: Dict[str, Any] = {
            # Unique. Only a processed message takes its control id, which is how duplicates are found.
            "message_key": report.control_id if status == "processed" else f"{status}:{uuid.uuid4().hex}",
            "control_id": header.field(10)[:199] if header else None,
            "order_number": _order_number(message) if message else None,
            "message_type": header.field(9)[:40] if header else None,
            "mrn": named if _is_mrn(named) else None,  # Also for rejected ones, so a patient sees their own
            "received_at": received.isoformat(timespec="microseconds"),
            "delay_s": max(round((received - sent).total_seconds(), 1), 0) if sent else None,
            "processing_ms": round((time.perf_counter() - started) * 1000, 1),
            "status": status,
            "ack_code": code,
            "error": error,
            "source": self.source,
            "raw": raw[:KEEP_RAW],
        }
        try:
            await self._store.insert(MESSAGES, entry)
        except DuplicateRecordError:  # Only if our lock ran out. The results were already recognised as stored.
            await self._store.insert(MESSAGES, {**entry, "message_key": f"duplicate:{uuid.uuid4().hex}",
                                                "status": "duplicate"})
        if self.source == LIVE:
            await self._drop_oldest()

    async def _drop_oldest(self) -> None:
        """Keep the log, and the results that live messages added, from growing without end."""
        for old in await self._store.find(
            MESSAGES, {"source": LIVE}, sort_desc="received_at", skip=self._max_messages
        ):
            while await self._store.delete_one("fhir_observations", {"message_key": old["message_key"]}):
                pass
            await self._store.delete_one(MESSAGES, {"message_key": old["message_key"]})
