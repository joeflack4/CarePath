"""A small HL7 v2 reader: segments, fields, repeats, components, escapes and times."""
import re
from datetime import datetime, timedelta, timezone
from typing import List, Optional


class Hl7Error(ValueError):
    """Raised when text isn't an HL7 v2 message."""


class Segment:
    def __init__(self, name: str, fields: List[str]):
        self.name = name
        self._fields = fields

    def field(self, number: int) -> str:
        """A field by its HL7 number, or "" if it's absent."""
        return self._fields[number - 1] if number <= len(self._fields) else ""


class Message:
    def __init__(self, raw: str):
        text = raw.lstrip("\ufeff").strip()
        if not text.startswith("MSH") or len(text) < 8:
            raise Hl7Error("Message does not start with an MSH segment")
        separator = text[3]
        encoding = re.split(r"[\r\n]", text[4:])[0].split(separator)[0]
        if len(encoding) < 4:
            raise Hl7Error("MSH-2 encoding characters are missing")
        self.separator = separator
        self.component_mark, self.repeat_mark, self.escape_mark, self.subcomponent_mark = encoding[:4]
        self.segments = []
        for line in filter(None, re.split(r"\r\n|\r|\n", text)):
            name, *fields = line.split(separator)
            # MSH-1 is the separator itself, so MSH fields are numbered one higher
            self.segments.append(Segment(name, [separator, *fields] if name == "MSH" else fields))

    def all(self, name: str) -> List[Segment]:
        return [segment for segment in self.segments if segment.name == name]

    def first(self, name: str) -> Optional[Segment]:
        return next(iter(self.all(name)), None)

    def repeats(self, value: str) -> List[str]:
        return value.split(self.repeat_mark) if value else []

    def component(self, value: str, number: int) -> str:
        """A component by its HL7 number, with escapes resolved."""
        parts = value.split(self.component_mark)
        return self.unescape(parts[number - 1]) if number <= len(parts) else ""

    def unescape(self, value: str) -> str:
        if self.escape_mark not in value:
            return value
        marks = {"F": self.separator, "S": self.component_mark, "R": self.repeat_mark,
                 "E": self.escape_mark, "T": self.subcomponent_mark, ".br": "\n"}

        def resolve(match: re.Match) -> str:
            code = match[1]
            return marks[code] if code in marks else bytes.fromhex(code[1:]).decode("latin-1")

        mark = re.escape(self.escape_mark)
        return re.sub(rf"{mark}([FSRET]|\.br|X(?:[0-9A-Fa-f]{{2}})+){mark}", resolve, value)


_TIME = re.compile(r"(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:\.\d+)?([+-])?((?<=[+-])\d{4})?")


def parse_time(text: str) -> Optional[datetime]:
    """An HL7 time (YYYY[MM[DD[HH[MM[SS]]]]][+/-ZZZZ]) in UTC, or None. Without an offset it is taken as UTC."""
    match = _TIME.fullmatch(text.strip())
    if not match or bool(match[7]) != bool(match[8]):
        return None
    year, month, day, hour, minute, second = (int(part) if part else None for part in match.groups()[:6])
    try:
        moment = datetime(year, month or 1, day or 1, hour or 0, minute or 0, second or 0, tzinfo=timezone.utc)
        if match[8]:
            offset = timedelta(hours=int(match[8][:2]), minutes=int(match[8][2:]))
            moment += offset if match[7] == "-" else -offset
        return moment
    except (ValueError, OverflowError):
        return None


def format_time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")
