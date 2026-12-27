"""Keeps what identifies a patient out of the logs. Not a de-identification of free text: a name in a sentence isn't recognised."""
import logging
import re
from typing import Any

HIDDEN = "[hidden]"

# Fields of a log entry that are left out whatever they hold
PRIVATE_FIELDS = {
    "patient_mrn", "mrn", "patient", "patient_name", "name", "first_name", "last_name", "family", "given", "date_of_birth", "dob",
    "birth_date", "email", "phone", "address", "query", "question", "response", "answer", "text", "content", "messages", "notes",
}
_PATTERNS = [
    (re.compile(r"(/help/search\?[^\s\"']*?(?<=[?&])q=)[^&\s\"']+"), rf"\1{HIDDEN}"),  # What somebody typed
    (re.compile(r"(/(?:patients?|Patient)/)[^/?\s\"']+"), rf"\1{HIDDEN}"),  # Also a record number of a kind we don't know
    (re.compile(r"\b((?:patient|patient_mrn|mrn|subject)=)[^&\s\"']+", re.IGNORECASE), rf"\1{HIDDEN}"),
    (re.compile(r"\b(?:MRN-?|P)\d{3,}\b"), HIDDEN),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), HIDDEN),
    (re.compile(r"(?<![\w.-])(?:\+1[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])"), HIDDEN),  # A phone number
    (re.compile(r"(?i)\b((?:dob|born|birth[ _]?date|date of birth)\W{1,4})\d{4}-\d{2}-\d{2}"), rf"\1{HIDDEN}"),
]


def clean(text: str) -> str:
    """Hide record numbers, addresses, phone numbers and dates of birth."""
    for pattern, instead in _PATTERNS:
        text = pattern.sub(instead, text)
    return text


def scrub(value: Any) -> Any:
    """The same data, without the private fields and with every other text cleaned."""
    if isinstance(value, dict):
        return {key: HIDDEN if key in PRIVATE_FIELDS and item is not None else scrub(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(item) for item in value]
    return clean(value) if isinstance(value, str) else value


class PrivateFormatter(logging.Formatter):
    """Cleans every line, whoever wrote it: ours, a library's, a traceback, or a path in the access log."""

    def format(self, record: logging.LogRecord) -> str:
        return clean(super().format(record))
