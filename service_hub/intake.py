"""Tells what kind of text a file is and cuts it into records."""
import csv
import re
from typing import List, Optional

from features.lab_feed.hl7 import Message
from service_hub import eligibility, x12

KINDS = ("hl7", "eligibility", "claim")
MAX_RECORD_CHARS = 50_000


class IntakeError(ValueError):
    """A file that isn't taken. `status` is the HTTP answer."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def clean(text: str) -> str:
    """Text that Postgres can keep: no NUL and no half of a surrogate pair."""
    return text.replace("\x00", "\ufffd").encode("utf-8", "replace").decode("utf-8")


def clean_all(value):
    """The same, for every text in parsed data."""
    if isinstance(value, dict):
        return {clean(key): clean_all(item) for key, item in value.items()}
    if isinstance(value, list):
        return [clean_all(item) for item in value]
    return clean(value) if isinstance(value, str) else value


def _start(text: str) -> str:
    return text.lstrip("\ufeff\x0b \t\r\n")


def detect(text: str) -> Optional[str]:
    start = _start(text)
    if start.startswith("MSH"):
        return "hl7"
    if start.startswith("ISA"):
        return "claim"
    header = re.split(r"[\r\n]", start[:2000], maxsplit=1)[0].lower()
    return "eligibility" if "member_id" in header and "payer_id" in header else None


def _messages(text: str) -> List[str]:
    found: List[List[str]] = []
    for line in re.split(r"\r\n|\r|\n", text.replace("\x0b", "").replace("\x1c", "")):
        if not line.strip():
            continue
        if not found or line.lstrip("\ufeff ").startswith("MSH"):
            found.append([])
        found[-1].append(line)
    return ["\n".join(lines) for lines in found]


def _rows(text: str) -> List[str]:
    lines = [line + "\n" for line in text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    reader = csv.reader(lines, strict=True)
    header, records, done = "", [], 0
    try:
        for row in reader:
            piece, done = "".join(lines[done:reader.line_num]).rstrip("\n"), reader.line_num
            if not any(cell.strip() for cell in row):
                continue
            if header:
                records.append(f"{header}\n{piece}")
            else:
                header = piece
    except csv.Error:
        raise IntakeError(422, "The file can't be read as CSV: look for a quote that isn't closed, or a value that is far too long") from None
    return records


def _claims(text: str) -> List[str]:
    """Each transaction with its own envelope. An interchange that isn't built as expected stays whole, for validation to say why."""
    try:
        whole = x12.read(text)
    except x12.X12Error:
        return [text.strip()]
    interchanges: List[List[x12.Segment]] = []
    for segment in whole.segments:
        if segment[0] == "ISA" or not interchanges:
            interchanges.append([])
        interchanges[-1].append(segment)

    records = []
    for segments in interchanges:
        isa, iea = segments[0], segments[-1]
        groups, group, transaction, expected = [], None, None, True
        for segment in segments[1:-1]:
            name = segment[0]
            if name == "GS" and group is None:
                group = {"gs": segment, "transactions": []}
            elif name == "ST" and group is not None and transaction is None:
                transaction = [segment]
            elif transaction is not None and name not in ("ST", "GS", "GE"):
                transaction.append(segment)
                if name == "SE":
                    group["transactions"].append(transaction)
                    transaction = None
            elif name == "GE" and group is not None and transaction is None and group["transactions"]:
                groups.append({**group, "ge": segment})
                group = None
            else:
                expected = False
        if not expected or iea[0] != "IEA" or group is not None or not groups:
            records.append(whole.text(segments))
            continue

        def one(segment: x12.Segment, count: int) -> x12.Segment:
            """The envelope's count of 1, unless the file's own count was wrong."""
            said = segment[1] if len(segment) > 1 else ""
            right = said.isdigit() and int(said) == count
            return [segment[0], "1" if right else said if said != "1" else str(count), *segment[2:]]

        for found in groups:
            for transaction in found["transactions"]:
                records.append(whole.text([isa, found["gs"], *transaction, one(found["ge"], len(found["transactions"])), one(iea, len(groups))]))
    return records


def split(kind: str, text: str, max_records: int) -> List[str]:
    if kind not in KINDS:
        raise IntakeError(422, "The kind must be hl7, eligibility or claim")
    records = {"hl7": _messages, "eligibility": _rows, "claim": _claims}[kind](clean(text))
    if not records:
        raise IntakeError(422, "There are no records in the file")
    if len(records) > max_records:
        raise IntakeError(413, f"A file can have at most {max_records} records")
    if any(len(record) > MAX_RECORD_CHARS for record in records):
        raise IntakeError(413, f"A record can have at most {MAX_RECORD_CHARS} characters")
    return records


def patient_of(kind: str, raw: str) -> str:
    """The MRN a record names, for Kafka's key, so that one patient's records stay in order. "" if it can't be told."""
    try:
        if kind == "hl7":
            message = Message(raw)
            pid = message.first("PID")
            found = message.component(next(iter(message.repeats(pid.field(3))), ""), 1) if pid else ""
        elif kind == "claim":
            found = next((s[2] for s in x12.read(raw).segments if s[:2] == ["REF", "EA"] and len(s) > 2), "")
        else:
            header, row = eligibility.rows(raw)[:2]
            found = dict(zip(header, row)).get("mrn", "")
    except Exception:  # Only a hint: validation says what's wrong
        return ""
    return found if re.fullmatch(r"[A-Za-z0-9.-]{1,50}", found) else ""
