"""Splits the free text of a record into snippets: passages that are short enough to embed and to add to a prompt."""
import re
from typing import Any, Dict, List, NamedTuple, Tuple

DOCUMENT, VISIT_NOTE = "document", "visit_note"
MAX_CHARACTERS = 700  # About 180 tokens, well inside the 512 that the embedding model reads
# Where a passage may end: after a sentence, or at the end of a line
_ENDS = re.compile(r"(?<=[.!?])\s+|\n\s*")


class Snippet(NamedTuple):
    patient_mrn: str
    source: str  # DOCUMENT or VISIT_NOTE
    source_id: str  # doc_id or encounter_id
    chunk: int  # Its place in the source, from 0
    title: str
    text: str  # Exactly as it is in the source


def _sentences(text: str, limit: int) -> List[Tuple[int, int]]:
    """Where each sentence or line starts and ends. One that is longer than a snippet is cut at spaces."""
    spans, start = [], 0
    for end, following in [*((m.start(), m.end()) for m in _ENDS.finditer(text)), (len(text), len(text))]:
        while end - start > limit:
            cut = text.rfind(" ", start + 1, start + limit + 1)
            cut = cut if cut > start else start + limit
            spans.append((start, cut))
            start = cut + 1 if text[cut:cut + 1] == " " else cut
        if text[start:end].strip():
            spans.append((start, end))
        start = following
    return spans


def split(text: str, limit: int = MAX_CHARACTERS) -> List[str]:
    """
    Passages of whole sentences, each no longer than `limit` characters.

    Each starts with the last sentence of the one before, if both fit, so that a sentence that refers to the one before keeps it.
    """
    spans = _sentences(text, limit)
    passages, first = [], 0
    while first < len(spans):
        last = first
        while last + 1 < len(spans) and spans[last + 1][1] - spans[first][0] <= limit:
            last += 1
        passages.append(text[spans[first][0]:spans[last][1]].strip())
        if last + 1 == len(spans):
            break
        overlaps = last > first and spans[last + 1][1] - spans[last][0] <= limit
        first = last if overlaps else last + 1
    return passages


def _day(value: Any) -> str:
    return str(value or "")[:10]


def of_document(document: Dict[str, Any]) -> List[Snippet]:
    kind = str(document.get("source_type") or "document").replace("_", " ")
    written = _day((document.get("metadata") or {}).get("created_at"))
    title = f"{document.get('title') or 'Untitled'} ({kind}{f', {written}' if written else ''})"
    return [Snippet(document["patient_mrn"], DOCUMENT, document["doc_id"], n, title, text)
            for n, text in enumerate(split(document.get("text") or ""))]


def of_visit(visit: Dict[str, Any]) -> List[Snippet]:
    """The note of a visit. Its title says when it was, and for what."""
    found = ", ".join(d["display"] for d in visit.get("diagnoses") or [] if d.get("display"))
    title = f"Note of the visit on {_day(visit.get('start'))}{f' ({found})' if found else ''}"
    return [Snippet(visit["patient_mrn"], VISIT_NOTE, visit["encounter_id"], n, title, text)
            for n, text in enumerate(split(visit.get("notes") or ""))]
