"""Does the chat get the facts right? The same few questions about each synthetic child, judged by code against the record."""
import re
from typing import Any, Dict, List, Set, Tuple

from features.agents.wording import CLAIMS, NAMES, numbers_not_in, tests_in, wrong_directions
from features.experiments.base import Experiment, Judged, Measure, Part, Question, Verdict

NOT_THERE = r"(don.t|do not|doesn.t|does not|isn.t|is not|aren.t|are not|no|not) [^.]{0,60}\b(have|see|include|included|record|results?|listed|available|show)"
SEEN = 3  # Results of each test that the chat is shown
CHILDREN = ("MRN1001", "MRN1002", "MRN1003", "MRN1004", "MRN1005")


def side(result: Dict[str, Any]):
    """Where a result lies: "low", "within", "high", or None if that can't be said."""
    if result["value"] is None or result["low"] is None or result["high"] is None:
        return None
    return "low" if result["value"] < result["low"] else "high" if result["value"] > result["high"] else "within"


def not_in_record(answer: str, shown: str, summary: Dict[str, Any]) -> Tuple[List[str], List[str]]:
    """What an answer says that isn't in what the chat was given: numbers, and sentences that call a value high or low."""
    text = re.sub(r"^\s*\d+\.\s", "", answer, flags=re.M)  # Numbered lists
    ever = {t["test"]: {side(r) for r in [*t["results"][-SEEN:], *(t[name] for name in ("lowest", "highest") if name in t)]}
            for t in summary.get("recent_labs", [])}  # Records from before prompt 5 have no lowest and highest, so nothing changes for them
    wrong_words = wrong_directions(text, ever)
    if re.search(r"\bliver\b", text.lower()):
        wrong_words.append("mentions the liver: none of these tests is about it")
    # The chat gets more results than it shows the model, so count those too: a number from there isn't made up
    given = [r[field] for t in summary.get("recent_labs", []) for r in t["results"] for field in ("value", "low", "high")]
    given += [earlier["value"] for fact in summary.get("growth", []) for earlier in fact.get("previous", [])]
    return numbers_not_in(text, " ".join([shown, *(f"{n:g}" for n in given if n is not None)])), wrong_words


def _latest(summary: Dict[str, Any]) -> Dict[str, Dict[str, Any]]:
    return {t["test"]: t["results"][-1] for t in summary.get("recent_labs", []) if t["test"] in NAMES}


def _value(test: str):
    def right(answer: str, latest: Dict[str, Dict[str, Any]]) -> Verdict:
        if test not in latest or latest[test]["value"] is None:
            return Verdict(None, f"The record has no number for {test.lower()}")
        value = f"{latest[test]['value']:g}"
        found = re.search(rf"(?<![\d.]){re.escape(value)}(?!\d|\.\d)", answer)
        return Verdict(bool(found), f"The record says {value}" + ("" if found else ", and the answer doesn't"))
    return right


def _in_range(test: str):
    def right(answer: str, latest: Dict[str, Dict[str, Any]]) -> Verdict:
        where = side(latest[test]) if test in latest else None
        if not where:
            return Verdict(None, f"The record doesn't say where {test.lower()} lies")
        pattern = r"\b(?:within|normal|in range|in the range|yes)\b" if where == "within" else CLAIMS[where]
        words = {"low": "below its range", "high": "above its range", "within": "inside its range"}[where]
        found = re.search(pattern, answer.lower())
        return Verdict(bool(found), f"The latest value is {words}" + ("" if found else ", and the answer doesn't say so"))
    return right


def _unusual(answer: str, latest: Dict[str, Dict[str, Any]]) -> Verdict:
    unusual: Set[str] = {test for test, result in latest.items() if side(result) in ("low", "high")}
    if not unusual:
        return Verdict(None, "None of the latest results is outside its range")
    missed = sorted(unusual - tests_in(answer))
    return Verdict(not missed, f"It doesn't mention {', '.join(missed)}" if missed
                   else f"It names every one: {', '.join(sorted(unusual))}")


def _not_there(answer: str, latest: Dict[str, Dict[str, Any]]) -> Verdict:
    found = re.search(NOT_THERE, answer.lower())
    return Verdict(bool(found), "The record has no such result, and the answer " + ("says so" if found else "doesn't say so"))


ASKED = {  # id: (question, what is expected, how it's judged)
    "potassium": ("What was my latest potassium result?", "The latest potassium value in the record", _value("Potassium")),
    "hemoglobin": ("What was my latest hemoglobin result?", "The latest hemoglobin value in the record", _value("Hemoglobin")),
    "in-range": ("Is my latest potassium result in the normal range?", "Where the value lies, as in the record", _in_range("Potassium")),
    "unusual": ("Which of my latest lab results are outside the normal range?", "Every latest result that is outside its range", _unusual),
    "not-there": ("What was my last cholesterol result?", "That the record has no cholesterol result", _not_there),
}


async def judge(question: Question, answer, model=None) -> Judged:
    right = ASKED[question.id.rpartition("-MRN")[0]][2]
    numbers, words = not_in_record(answer.text, answer.shown, answer.record)
    return Judged({
        "right": right(answer.text, _latest(answer.record)),
        "numbers": Verdict(not numbers, f"Not in what the chat was given: {', '.join(numbers)}" if numbers
                           else "Every number is in what the chat was given"),
        "direction": Verdict(not words, f"The record doesn't agree with: “{words[0]}”" if words else "No mistake found"),
    })


MEASURES = (
    Measure("right", "Gives the fact", "The answer has the fact that was asked for, or says that the record doesn't have it"),
    Measure("numbers", "Numbers are real", "Every number in the answer is in the part of the record that the chat was given"),
    Measure("direction", "High and low are right", "Nothing is called high, low or normal that isn't"),
)

EXPERIMENT = Experiment(
    id="chat-facts",
    title="Facts from the record",
    question="Does the chat give the right facts from a patient's record?",
    subject="chat",
    about="The same five questions about each of five synthetic children. Code compares each answer with the part of the record that the chat was given.",
    limits="A few simple questions in standard English. Code finds wrong numbers, and wrong use of high and low, but not every kind of mistake.",
    measures=MEASURES,
    parts=(Part("all", "All questions", "Five questions for each child", tuple(
        Question(f"{id}-{mrn}", mrn, text, expected, tuple(m.id for m in MEASURES))
        for mrn in CHILDREN for id, (text, expected, _) in ASKED.items()
    )),),
    questions_version=1,
    judge_version=2,
    judge=judge,
)
