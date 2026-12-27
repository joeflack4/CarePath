"""Checks an answer against the passages it was written from. Code, not a model."""
import re
from typing import Any, Dict, List, NamedTuple

NOT_FOUND = "NOT_IN_DOCUMENTS"
MOST_SENTENCES, LONGEST = 5, 450  # Characters of a sentence
_MARKERS = re.compile(r"((?:\s*\[\d{1,3}\])+)\s*([.!?]*)")
_WORDS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve")
_NUMBER_WORD = re.compile(rf"(?<!no )\b({'|'.join(_WORDS)})\b(?! (?:of|another)\b)", re.IGNORECASE)
_DIGITS = re.compile(r"\d+(?:,\d{3})*(?:\.\d+)?")
_URL = re.compile(r"https?://|www\.|\b[\w-]+\.(?:gov|org|com|net|edu)\b", re.IGNORECASE)
# A second sentence before the number. Not after an abbreviation such as "U.S.", "e.g." or "Dr."
_SECOND = re.compile(r"(?<!\b[A-Za-z])(?<!\bDr)(?<!\bvs)(?<!\bNo)[.!?]\s+(?=[A-Z])")


class Sentence(NamedTuple):
    text: str
    passages: List[int]


def numbers(text: str) -> set:
    """The numbers in a text, as digits: "1,000" is 1000, "12-week" is 12, "five" is 5."""
    found = {match.replace(",", "") for match in _DIGITS.findall(text)}
    return found | {str(_WORDS.index(word.lower()) + 1) for word in _NUMBER_WORD.findall(text)}


def sentences(answer: str) -> tuple:
    """(the sentences with their numbers, the text after the last number). A sentence ends with [n], with its full stop before or after."""
    found, start = [], 0
    for marker in _MARKERS.finditer(answer):
        text = answer[start:marker.start()].strip()
        start = marker.end()
        cited = list(dict.fromkeys(int(n) for n in re.findall(r"\d+", marker.group(1))))
        if not text and found:
            found[-1].passages.extend(n for n in cited if n not in found[-1].passages)
            continue
        if text and text[-1] not in ".!?":
            text += marker.group(2)[:1] or "."
        found.append(Sentence(text, cited))
    return found, answer[start:].strip()


def check(answer: str, passages: List[Dict[str, Any]]) -> tuple:
    """(sentences, problems). `passages` are those the writer got, each with its number `n`."""
    given = {p["n"]: p for p in passages}
    found, rest = sentences(answer)
    problems = []
    if not found:
        return [], ["No sentence ends with a passage number such as [1]."]
    if rest.strip(" .!?*-"):
        problems.append("There is text after the last passage number. Every sentence must end with one.")
    if len(found) > MOST_SENTENCES:
        problems.append(f"There are more than {MOST_SENTENCES} sentences.")
    if _URL.search(answer):
        problems.append("An answer may not have a web address.")
    for place, sentence in enumerate(found, 1):
        if not sentence.text or _SECOND.search(sentence.text):
            problems.append(f"Sentence {place}: each sentence needs its own passage number.")
        if len(sentence.text) > LONGEST:
            problems.append(f"Sentence {place} is too long.")
        if unknown := [n for n in sentence.passages if n not in given]:
            problems.append(f"Sentence {place} names passage {unknown[0]}, which was not given.")
        source = " ".join(str(given[n].get(key) or "") for n in sentence.passages if n in given
                          for key in ("text", "title", "section", "number"))
        for number in sorted(numbers(sentence.text) - numbers(source)):
            problems.append(f"Sentence {place}: the number {number} is not in the passages that it names.")
    return found, problems
