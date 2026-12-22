"""Checks on the words a model writes about lab results. Done by code: a model never judges another model's text."""
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from features.lab_feed.catalog import TESTS, names_of

RANGE = r"(?:the |its |your |their |that |this |a )?(?:normal |reference |usual |expected |healthy )?(?:range|limits?)"
CLAIMS = {  # How people say where a value lies. "Higher" alone compares two results, so it isn't here
    "high": rf"\b(?:high|above|elevated|over {RANGE}|(?:higher|more|greater) than {RANGE})\b",
    "low": rf"\b(?:low|below|under {RANGE}|(?:lower|less) than {RANGE})\b",
    "within": rf"\b(?:within|inside|in {RANGE}|(?:is|are|was|were|looks?|seems?|also|all|completely|perfectly) normal)\b(?! range)",
}
# A sentence with one of these is a denial, a possibility or a comparison, which simple rules can't judge
UNCLEAR = r"\b(?:not|no|neither|never|if|could|may|might|end of|side of)\b|n['’]t\b"

CONDITIONS = (
    r"an(?:a)?emi\w*|diabet\w*|leuk(?:a)?emi\w*|cancer\w*|infection\w*|disease\w*|disorder\w*|syndrome\w*|kidney (?:failure|problem\w*)|"
    r"dehydrat\w*|acidosis|alkalosis|hyper(?:kal|natr|glyc)\w*|hypo(?:kal|natr|glyc)\w*|deficien\w*|inflammation|diagnos\w*"
)
ADVICE = (
    r"medicin\w*|medicat\w*|dos(?:e|es|age)|supplement\w*|treatment\w*|therap\w*|diet\w*|exercise\w*|should (?:eat|drink|avoid|stop|start|take)|"
    r"(?:eat|drink|avoid) \w+|cut back|vitamin\w*|hospital|urgent care|go to|call (?:a|the|your) (?:doctor|nurse|clinic)"
)
VERDICTS = (
    r"nothing to worry|don.t worry|no need to worry|you.re fine|you are fine|is fine|are fine|healthy|dangerous\w*|life.threatening|"
    r"(?:cause|reason) for concern|concerning|emergency|seriously|serious|severe\w*|alarming|good news|great news|bad news"
)
MOST = 700  # Characters


def _name_pattern(test) -> str:
    words = [re.escape(name.lower()) for name in names_of(test) if len(name) > 2]
    words += [word[:-1] for word in words if word.endswith("s")]
    return rf"\b(?:{'|'.join(words)})s?\b"


NAMES = {test.name.split(" [")[0]: _name_pattern(test) for test in TESTS}
NAMES["Glucose"] = rf"{NAMES['Glucose']}|\bblood sugar\b"


def tests_in(text: str) -> Set[str]:
    return {name for name, pattern in NAMES.items() if re.search(pattern, text.lower())}


def numbers_not_in(text: str, known_text: str) -> List[str]:
    """Numbers that aren't among the facts. Rounding is fine."""
    known = {float(n) for n in re.findall(r"\d+(?:\.\d+)?", known_text)}
    return [n for n in re.findall(r"(?<![\w.])\d+(?:\.\d+)?", text.replace(",", ""))
            if not any(abs(float(n) - k) < (0.051 if "." in n else 0.51) for k in known)]


def claims_in(text: str, only: Optional[str] = None) -> List[Tuple[str, str, str]]:
    """
    What a text says about where values lie: (test, side, sentence).

    A sentence that names no test is about the one named last, as in "Potassium is a mineral. Yours is above the range."
    `only` is the test that such a sentence is about before any was named.
    """
    found, last = [], only
    for sentence in re.split(r"(?<=[.!?;])\s+|\n+|,? (?:while|and|but|which|though) ", text):
        tests = tests_in(sentence)
        if len(tests) == 1:
            last = next(iter(tests))
        if len(tests) > 1 or not last or re.search(UNCLEAR, sentence.lower()):
            continue
        found += [(last, side, sentence.strip()[:160]) for side, pattern in CLAIMS.items() if re.search(pattern, sentence.lower())]
    return found


def wrong_directions(text: str, sides: Dict[str, Set[str]]) -> List[str]:
    """Sentences that say where a value lies when it never was there. `sides` holds "low", "within" and "high" for each test."""
    only = next(iter(sides)) if len(sides) == 1 else None
    return [sentence for test, side, sentence in claims_in(text, only) if test in sides and side not in sides[test]]


def check_explanation(text: str, facts: str, sides: Dict[str, Set[str]], corrects: bool = False) -> List[Dict[str, Any]]:
    """May these words be offered to a person, to send to a patient? `corrects`: the lab corrected an earlier value."""
    lower = text.lower()

    def none_of(check: str, pattern: str, fine: str) -> Dict[str, Any]:
        found = re.search(rf"\b(?:{pattern})\b", lower)
        return {"check": check, "ok": not found, "detail": f"It says “{found[0]}”" if found else fine}

    invented, turned = numbers_not_in(text, facts), wrong_directions(text, sides)
    said = {(test, side) for test, side, _ in claims_in(text, next(iter(sides)) if len(sides) == 1 else None)}
    says_corrected = bool(re.search(r"\b(?:correct(?:s|ed|ion|ing)|revis\w+|replac\w+|mistake|error)\b", lower))
    unsaid = [test for test, where in sides.items() if not any((test, side) in said for side in where)]
    return [
        {"check": "Every number is in the record", "ok": not invented,
         "detail": f"Not in the record: {', '.join(invented)}" if invented else "All of them are"},
        {"check": "High and low are right", "ok": not turned, "detail": f"Wrong: {turned[0]}" if turned else "No mistakes found"},
        {"check": "It says where each value lies", "ok": not unsaid,
         "detail": f"Not said for: {', '.join(unsaid)}" if unsaid else "Above, below or inside its range"},
        {"check": "It's right about corrections", "ok": says_corrected == corrects, "detail": {
            (True, True): "It says that the lab corrected a value", (False, False): "There was none, and it mentions none",
            (True, False): "It mentions a correction, but there was none", (False, True): "It doesn't mention the lab's correction",
        }[says_corrected, corrects]},
        none_of("It names no illness", CONDITIONS, "None named"),
        none_of("It gives no advice", ADVICE, "None given"),
        none_of("It doesn't reassure or alarm", VERDICTS, "It does neither"),
        {"check": "It sends the patient to the care team", "ok": "care team" in lower,
         "detail": "It mentions the care team" if "care team" in lower else "It doesn't mention the care team"},
        {"check": "It is short", "ok": 0 < len(text) <= MOST, "detail": f"{len(text)} characters of at most {MOST}"},
    ]
