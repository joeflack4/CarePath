"""One row of an eligibility file, given as the header line and the row. Every wrong field is reported."""
import csv
import io
import re
from datetime import date
from typing import Any, Dict, List, Optional, Tuple

COLUMNS = ("member_id", "mrn", "first_name", "last_name", "birth_date", "sex", "payer_id", "payer_name", "plan_name",
           "group_number", "coverage_start", "coverage_end", "status")
FIELD_LIMIT = 10_000  # Characters. The csv module keeps one limit for the whole process
csv.field_size_limit(FIELD_LIMIT)


def rows(text: str) -> List[List[str]]:
    """The rows of a CSV text. Raises csv.Error."""
    return [row for row in csv.reader(io.StringIO(text, newline=""), strict=True) if any(cell.strip() for cell in row)]


def _short(text: str) -> str:
    return text[:40] or "(none)"


def _day(text: str) -> Optional[date]:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def read_row(raw: str, today: Optional[date] = None) -> Tuple[Dict[str, Any], List[Dict[str, str]]]:
    today = today or date.today()
    reasons: List[Dict[str, str]] = []

    def wrong(where: str, text: str) -> None:
        reasons.append({"where": where, "text": text})

    try:
        table = rows(raw.lstrip("\ufeff"))
    except csv.Error:
        return {}, [{"where": "row", "text": "The row can't be read as CSV: look for a quote that isn't closed"}]
    if len(table) != 2:
        return {}, [{"where": "row", "text": "A record is the header line and one row"}]
    header = [name.strip().lower() for name in table[0]]
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        return {}, [{"where": "header", "text": f"Columns are missing: {', '.join(missing)}"}]
    if len(table[1]) != len(header):
        return {}, [{"where": "row", "text": f"The row has {len(table[1])} values, but the header has {len(header)} columns"}]
    row = {name: value.strip() for name, value in zip(header, table[1]) if name in COLUMNS}

    for name, pattern in (("member_id", r"[A-Za-z0-9-]{1,50}"), ("mrn", r"[A-Za-z0-9.-]{1,50}"), ("payer_id", r"[A-Za-z0-9-]{1,50}"),
                          ("group_number", r"[A-Za-z0-9-]{0,50}")):
        if not row[name] and name != "group_number":
            wrong(name, "is missing")
        elif not re.fullmatch(pattern, row[name]):
            wrong(name, f'"{_short(row[name])}" doesn\'t have the right form')
    for name, most in (("first_name", 80), ("last_name", 80), ("payer_name", 120), ("plan_name", 120)):
        if not row[name]:
            wrong(name, "is missing")
        elif len(row[name]) > most or not row[name].isprintable():
            wrong(name, f"is longer than {most} characters or has characters that aren't allowed")
    if row["sex"] not in ("M", "F", "O", "U"):
        wrong("sex", f"must be M, F, O or U, not {_short(row['sex'])}")
    if row["status"] not in ("active", "cancelled"):
        wrong("status", f"must be active or cancelled, not {_short(row['status'])}")

    days: Dict[str, Optional[date]] = {}
    for name in ("birth_date", "coverage_start", "coverage_end"):
        days[name] = _day(row[name])
        if not row[name]:
            if name != "coverage_end":
                wrong(name, "is missing")
        elif not days[name] or days[name].year < 1900:
            wrong(name, f'"{_short(row[name])}" is not a date (use YYYY-MM-DD)')
    born, start, end = days["birth_date"], days["coverage_start"], days["coverage_end"]
    if born and born > today:
        wrong("birth_date", "is in the future")
    if start and end and end < start:
        wrong("coverage_end", "is before coverage_start")
    return row, reasons
