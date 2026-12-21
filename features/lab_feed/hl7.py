"""A small HL7 v2 reader: segments, fields, repeats, components, escapes and times."""
import re
from datetime import datetime, timedelta, timezone
from typing import Optional


class Hl7Error(ValueError):
    """The text isn't an HL7 v2 message."""


class Segment:
    """One line of a message. Fields are numbered from 1, as in the HL7 standard."""

    def __init__(self, line: str, message: "Message") -> None:
        self.name, *fields = line.split(message.field_separator)
        # MSH-1 is the field separator itself
        self._fields = [message.field_separator, *fields] if self.name == "MSH" else fields
        self._message = message

    def field(self, number: int) -> str:
        """A whole field, still escaped."""
        return self._fields[number - 1] if number <= len(self._fields) else ""

    def repeats(self, number: int) -> list[str]:
        value = self.field(number)
        return value.split(self._message.repeat_separator) if value else []

    def component(self, field: int, number: int = 1) -> str:
        """One component of a field's first repeat, unescaped."""
        return self._message.component((self.repeats(field) or [""])[0], number)

    def text(self, number: int) -> str:
        """A whole field, unescaped."""
        return self._message.unescape(self.field(number))


class Message:
    def __init__(self, raw: str) -> None:
        text = raw.removeprefix("\ufeff").strip()
        if not text.startswith("MSH") or len(text) < 8:
            raise Hl7Error("Message does not start with an MSH segment")
        self.field_separator = text[3]
        encoding = text[4:].split(self.field_separator, 1)[0]
        if len(encoding) < 4:
            raise Hl7Error("MSH-2 encoding characters are missing")
        self.component_separator, self.repeat_separator, self._escape, self._subcomponent = encoding[:4]
        self._segments = [Segment(line, self) for line in re.split(r"[\r\n]+", text)]

    def all(self, name: str) -> list[Segment]:
        return [segment for segment in self._segments if segment.name == name]

    def first(self, name: str) -> Optional[Segment]:
        return next(iter(self.all(name)), None)

    def component(self, value: str, number: int) -> str:
        parts = value.split(self.component_separator)
        return self.unescape(parts[number - 1]) if number <= len(parts) else ""

    def unescape(self, value: str) -> str:
        named = {
            "F": self.field_separator, "S": self.component_separator, "R": self.repeat_separator,
            "E": self._escape, "T": self._subcomponent, ".br": "\n",
        }

        def replace(match: re.Match) -> str:
            code = match[1]
            return named[code] if code in named else bytes.fromhex(code[1:]).decode("latin-1")

        mark = re.escape(self._escape)
        return re.sub(rf"{mark}([FSRET]|\.br|X(?:[0-9A-Fa-f]{{2}})+){mark}", replace, value)


def parse_time(value: str) -> Optional[datetime]:
    """An HL7 time, YYYY[MM[DD[HH[MM[SS[.S]]]]]][+/-ZZZZ], in UTC. No offset means UTC."""
    match = re.fullmatch(r"(\d{4})(\d\d)?(\d\d)?(\d\d)?(\d\d)?(\d\d)?(?:\.\d+)?(?:([+-])(\d\d)(\d\d))?", value.strip())
    if not match:
        return None
    year, month, day, hour, minute, second, sign, offset_hours, offset_minutes = match.groups()
    try:
        time = datetime(
            int(year), int(month or 1), int(day or 1), int(hour or 0), int(minute or 0), int(second or 0),
            tzinfo=timezone.utc,
        )
        offset = timedelta(hours=int(offset_hours or 0), minutes=int(offset_minutes or 0))
        return time + offset if sign == "-" else time - offset
    except (ValueError, OverflowError):
        return None


def format_time(time: datetime) -> str:
    return time.astimezone(timezone.utc).strftime("%Y%m%d%H%M%S")


def escape(text: str) -> str:
    """Escape text for a message with the usual separators."""
    codes = {"\\": "\\E\\", "|": "\\F\\", "^": "\\S\\", "&": "\\T\\", "~": "\\R\\"}
    return "".join(codes.get(character, character) for character in text)
