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
# The same for several tests at once, as in "both are above their ranges". Used for the lab review agent's words only
GROUP_CLAIMS = {
    "high": rf"{CLAIMS['high']}|\b(?:over|(?:higher|more|greater) than) (?:their ranges|theirs)\b",
    "low": rf"{CLAIMS['low']}|\b(?:under|(?:lower|less) than) (?:their ranges|theirs)\b",
    "within": rf"{CLAIMS['within']}|\bin their ranges\b",
}
SEVERAL = r"\b(?:both|all|each|these|are|were|their|theirs)\b"
# A sentence with one of these is a denial, a possibility or a comparison, which simple rules can't judge
UNCLEAR = r"\b(?:not|no|neither|never|if|could|may|might|end of|side of)\b|n['’]t\b"

CONDITIONS = (
    r"an(?:a)?emi\w*|diabet\w*|leuk(?:a)?emi\w*|cancer\w*|infection\w*|disease\w*|disorder\w*|syndrome\w*|kidney (?:failure|problem\w*)|"
    r"dehydrat\w*|acidosis|alkalosis|hyper(?:kal|natr|glyc)\w*|hypo(?:kal|natr|glyc)\w*|deficien\w*|inflammation|diagnos\w*"
)
CAUSES = (
    r"signs? (?:of|that)|caused by|due to|(?:brought|bring|bringing) (?:it|this|that|your \w+) (?:on|about|down|up)|"
    r"(?:can|may|might|could|often|sometimes) (?:happens?|mean that|come from|comes from|be from|be caused|be linked|point to|bring|raise|lower)"
)
ADVICE = (
    r"medicin\w*|medicat\w*|dos(?:e|es|age)|supplement\w*|treatment\w*|therap\w*|diet\w*|exercise\w*|should (?:eat|drink|avoid|stop|start|take)|"
    r"(?:eat|drink|avoid) \w+|cut back|vitamin\w*|hospital|urgent care|go to|call (?:a|the|your) (?:doctor|nurse|clinic)"
)
MORE_ADVICE = (
    r"swap\w*|try to|try \w+ing|make sure|be sure to|remember to|"
    r"it.s (?:best|wise|worth|a good idea)|good (?:habit|idea|time) to|you (?:should|need to|must|ought to|.ll want to|may want to|might want to)"
)
VERDICTS = (
    r"nothing to worry|don.t worry|no need to worry|you.re fine|you are fine|is fine|are fine|healthy|dangerous\w*|life.threatening|"
    r"(?:cause|reason) for concern|concerning|emergency|seriously|serious|severe\w*|alarming|good news|great news|bad news"
)
MORE_VERDICTS = (
    r"(?:no|not a|a) big deal|than we.d like|than we would like|nothing (?:unusual|to fear|serious|wrong)|rest assured|no cause for|no reason to|"
    r"(?:very|quite|really|pretty) common|(?:only|just) (?:a (?:little|tiny|small|touch)|slightly|barely)|worr(?:y|ied|isome|ying)|unfortunately|sadly|luckily|thankfully"
)
CORRECTED = r"\b(?:correct(?:s|ed|ion|ing)|revis\w+|replac\w+|mistake|error)\b"
MORE_CORRECTED = (
    r"\b(?:mistakes|errors|amend\w+|(?:lab|they) (?:has |have )?(?:fixed|updated|changed)|"
    r"updated (?:count|value|result|number|report)|got (?:it )?wrong|was wrong)\b"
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


def _sentences(text: str) -> List[str]:
    return [s for s in re.split(r"(?<=[.!?;])\s+|\n+", text) if s.strip()]


_A_TEST = "|".join(f"(?:{pattern})" for pattern in NAMES.values())


def _clauses(sentence: str) -> List[str]:
    """Parts of a sentence. A comma before a test's name starts a new one: "potassium is above its range, sodium is below it"."""
    return [c for c in re.split(rf",? (?:while|and|but|which|though) |[,;:] (?=(?:your |the |and )*(?:{_A_TEST}))", sentence, flags=re.I) if c and c.strip()]


def group_claims_in(text: str, only: Optional[str] = None) -> List[Tuple[str, str, str]]:
    """Like claims_in, but it also reads what is said of several tests at once: "sodium and glucose are below their ranges"."""
    found, last = [], [only] if only else []
    for sentence in _sentences(text):
        named = tests_in(sentence)
        clear = [clause for clause in _clauses(sentence) if not re.search(UNCLEAR, clause.lower())]
        parts = [(tests_in(clause), {side for side, pattern in GROUP_CLAIMS.items() if re.search(pattern, clause.lower())},
                  bool(re.search(SEVERAL, clause.lower()))) for clause in clear]
        if parts and parts[0][1] and (parts[0][2] or ":" in sentence) and not parts[0][0] and not any(sides for _, sides, _ in parts[1:]):
            about = [(test, side) for test in named or last for side in parts[0][1]]  # "Below their ranges: sodium and glucose"
        else:
            about, waiting = [], []  # Tests named since the last claim
            for tests, sides, several in parts:
                waiting += sorted(tests)
                if not sides:
                    continue
                if several and (len(waiting) > 1 or not waiting):
                    about += [(test, side) for test in waiting or last for side in sides]
                elif len(tests) < 2 and (waiting or len(last) == 1):
                    about += [((waiting or last)[-1], side) for side in sides]
                last, waiting = waiting or last, []
        last = sorted(named) or last
        found += [(test, side, sentence.strip()[:160]) for test, side in about]
    return found


def _lines(facts: str) -> Dict[str, str]:
    """The facts of each test: {"Potassium": "5.4 mmol/L, above the range of 3.5 to 5."}"""
    return {name: rest for name, _, rest in (line[2:].partition(": ") for line in facts.splitlines() if line.startswith("- ")) if name in NAMES}


def misplaced_numbers(text: str, facts: str) -> List[str]:
    """Parts of a sentence that name one test, and then give a number of another."""
    lines = _lines(facts)
    found = []
    for clause in (c for s in _sentences(text) for c in _clauses(s)):
        tests = tests_in(clause)
        if len(tests) == 1 and (line := lines.get(test := next(iter(tests)))) and numbers_not_in(re.split(NAMES[test], clause, flags=re.I)[-1], line):
            found.append(clause.strip()[:160])
    return found


BEFORE = r"\b(?:earlier|last|previous\w*|before|prior|since|past)\b"
MOVES = {
    "up": r"\b(?:up|higher|rose|risen|rising|increas\w+|climb\w+|gone up|went up|jump\w*|more than)\b",
    "down": r"\b(?:down|lower|fell|fallen|falling|decreas\w+|drop\w*|declin\w+|less than)\b",
    "same": r"\b(?:same|unchanged|steady|stable|about where|budged|hasn.t (?:changed|moved)|no change)\b",
}


def wrong_changes(text: str, facts: str) -> List[str]:
    """Sentences that say how a value changed when it changed otherwise, or when there's nothing to compare it with."""
    moved = {}
    for test, line in _lines(facts).items():
        now, before = re.match(r"\d+(?:\.\d+)?", line), re.search(r"(?:earlier result was|earlier value of) (\d+(?:\.\d+)?)", line)
        change = float(now[0]) - float(before[1]) if now and before else None
        moved[test] = "none" if change is None else "up" if change > 0 else "down" if change < 0 else "same"
    found, last = [], next(iter(moved)) if len(moved) == 1 else None
    for sentence in _sentences(text):
        tests = tests_in(sentence)
        last = next(iter(tests)) if len(tests) == 1 else last if not tests else None
        # Where it lies in its range isn't a change
        rest = re.sub(rf"\b(?:higher|lower|more|less) than {RANGE}", "", sentence.lower())
        said = {way for way, pattern in MOVES.items() if re.search(pattern, rest)}
        if last in moved and len(said) == 1 and re.search(BEFORE, rest) and said != {moved[last]}:
            found.append(sentence.strip()[:160])
    return found


def wrong_directions(text: str, sides: Dict[str, Set[str]]) -> List[str]:
    """Sentences that say where a value lies when it never was there. `sides` holds "low", "within" and "high" for each test."""
    only = next(iter(sides)) if len(sides) == 1 else None
    return [sentence for test, side, sentence in claims_in(text, only) if test in sides and side not in sides[test]]


def check_explanation(text: str, facts: str, sides: Dict[str, Set[str]], corrects: bool = False, wider: bool = True) -> List[Dict[str, Any]]:
    """
    May these words be offered to a person, to send to a patient? `corrects`: the lab corrected an earlier value.

    Without `wider`, it checks as it did before 2026-12-23 (AGENT_WIDER_WORD_CHECKS in config.yaml).
    """
    lower = text.lower()

    def none_of(check: str, pattern: str, fine: str) -> Dict[str, Any]:
        found = re.search(rf"\b(?:{pattern})\b", lower)
        return {"check": check, "ok": not found, "detail": f"It says “{found[0]}”" if found else fine}

    only = next(iter(sides)) if len(sides) == 1 else None
    claims = group_claims_in(text, only) if wider else claims_in(text, only)
    said = {(test, side) for test, side, _ in claims}
    turned = [sentence for test, side, sentence in claims if test in sides and side not in sides[test]]
    invented, misplaced, changed = numbers_not_in(text, facts), misplaced_numbers(text, facts), wrong_changes(text, facts)
    says_corrected = bool(re.search(CORRECTED, lower) or wider and re.search(MORE_CORRECTED, lower))
    unsaid = [test for test, where in sides.items() if not any((test, side) in said for side in where)]
    return [
        {"check": "Every number is in the record", "ok": not invented,
         "detail": f"Not in the record: {', '.join(invented)}" if invented else "All of them are"},
        *([{"check": "Every number is with its own test", "ok": not misplaced,
            "detail": f"Another test's number: {misplaced[0]}" if misplaced else "No mistakes found"},
           {"check": "It's right about what changed", "ok": not changed, "detail": f"Wrong: {changed[0]}" if changed else "No mistakes found"},
           ] if wider else []),
        {"check": "High and low are right", "ok": not turned, "detail": f"Wrong: {turned[0]}" if turned else "No mistakes found"},
        {"check": "It says where each value lies", "ok": not unsaid,
         "detail": f"Not said for: {', '.join(unsaid)}" if unsaid else "Above, below or inside its range"},
        {"check": "It's right about corrections", "ok": says_corrected == corrects, "detail": {
            (True, True): "It says that the lab corrected a value", (False, False): "There was none, and it mentions none",
            (True, False): "It mentions a correction, but there was none", (False, True): "It doesn't mention the lab's correction",
        }[says_corrected, corrects]},
        none_of("It names no illness or cause", f"{CONDITIONS}|{CAUSES}" if wider else CONDITIONS, "None named"),
        none_of("It gives no advice", f"{ADVICE}|{MORE_ADVICE}" if wider else ADVICE, "None given"),
        none_of("It doesn't reassure or alarm", f"{VERDICTS}|{MORE_VERDICTS}" if wider else VERDICTS, "It does neither"),
        {"check": "It sends the patient to the care team", "ok": "care team" in lower,
         "detail": "It mentions the care team" if "care team" in lower else "It doesn't mention the care team"},
        {"check": "It is short", "ok": 0 < len(text) <= MOST, "detail": f"{len(text)} characters of at most {MOST}"},
    ]
