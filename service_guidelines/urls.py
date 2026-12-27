"""A link that opens the source at the passage, with a text fragment (#:~:text=start,end) that browsers scroll to and mark."""
import re
from urllib.parse import quote

WORDS = 5  # Of the sentence's start and of its end
_ENDS = re.compile(r"(?<=[.!?])\s+")


def _encoded(words) -> str:
    return quote(" ".join(words), safe="").replace("-", "%2D")  # "-" and "," have a meaning in a fragment


def with_fragment(url: str, text: str) -> str:
    """The url with a fragment for one sentence of the passage, or as it is when no sentence will do."""
    best = None
    for line in text.split("\n"):  # A fragment doesn't reach across paragraphs or table rows
        if "|" in line or "\t" in line:
            continue
        for sentence in _ENDS.split(line.strip()):
            words = sentence.split()
            if len(words) >= 2 * WORDS:
                best = f"{_encoded(words[:WORDS])},{_encoded(words[-WORDS:])}"
                break
            if len(words) >= 4 and best is None:
                best = _encoded(words)
        if best and "," in best:
            break
    if not best:
        return url
    return f"{url}{'' if '#' in url else '#'}:~:text={best}"
