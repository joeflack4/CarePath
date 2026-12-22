"""The help pages the agent can search, and a small keyword search over their sections."""
import math
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, NamedTuple

TOP = 3
COMMON = set("a an and are as at be by can do for from has have how i in is it its not of on or that the this to was what when "
             "which why with".split())


class Passage(NamedTuple):
    id: str
    page: str
    heading: str
    text: str


def _passages() -> List[Passage]:
    found = []
    for path in sorted(Path(__file__).parent.glob("*.md")):
        title, *sections = re.split(r"^## ", path.read_text(encoding="utf-8"), flags=re.M)
        for number, section in enumerate(sections, 1):
            heading, _, text = section.partition("\n")
            found.append(Passage(f"{path.stem}#{number}", title.strip("# \n"), heading.strip(), text.strip()))
    return found


PASSAGES = _passages()


def _words(text: str) -> List[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [word[:-1] if len(word) > 3 and word.endswith("s") else word for word in words if word not in COMMON]


_COUNTS = [Counter(_words(f"{p.page} {p.heading} {p.heading} {p.text}")) for p in PASSAGES]
_IN = Counter(word for counts in _COUNTS for word in counts)
_AVERAGE = sum(sum(counts.values()) for counts in _COUNTS) / len(_COUNTS)


def search(query: str) -> List[Dict[str, str]]:
    """The best sections for a query, by the BM25 formula. Nothing if no word matches."""
    scored = []
    for passage, counts in zip(PASSAGES, _COUNTS):
        length = sum(counts.values()) / _AVERAGE
        score = sum(
            math.log(1 + (len(PASSAGES) - _IN[word] + 0.5) / (_IN[word] + 0.5))
            * counts[word] * 2.5 / (counts[word] + 1.5 * (0.25 + 0.75 * length))
            for word in set(_words(query)) if counts[word]
        )
        if score:
            scored.append((score, passage))
    scored.sort(key=lambda pair: -pair[0])
    return [passage._asdict() for _, passage in scored[:TOP]]
