"""Answers for mock mode about labs, growth, doctors and appointments: fixed wording, filled in from the patient's record.

Nothing here is generated, and none of it is medical advice. The chat page shows answers as Markdown.
"""
import re
from typing import Any, Dict, List, Optional, Sequence

from service_chat.services.record_facts import amount, compared, day, moment

INTRO = "Demo answer: fixed wording filled in from this patient's record. No AI model wrote it."
ADVICE = "This describes the record and isn't medical advice. The care team can explain what it means for this patient."

LAB_WORDS = re.compile(r"\b(labs?|lab results?|blood (?:tests?|work|count)|test results?|panel|reference range)\b", re.I)
GROWTH_WORDS = {
    "height": re.compile(r"\b(height|tall(?:er)?)\b", re.I),
    "weight": re.compile(r"\b(weight|weigh(?:s|ed)?)\b", re.I),
    "bmi": re.compile(r"\b(bmi|body mass index)\b", re.I),
}
DOCTOR_WORDS = re.compile(r"\b(?:doctors?|who (?:did|have) (?:i|we|he|she) see[n]?|pediatrician|physician)\b", re.I)
APPOINTMENT_WORDS = re.compile(r"\b(?:appointments?|appts?|next visit|upcoming|booked|scheduled)\b", re.I)
GROWTH_ANY = re.compile(r"\b(growth|growing|grown|percentiles?)\b", re.I)


def demo_answer(query: str, summary: Dict[str, Any], earlier: Sequence[str] = ()) -> Optional[str]:
    """
    An answer about labs, growth, doctors or appointments, or None if the question isn't about them.

    A follow-up such as "and now?" is about the same as the last question that was.
    """
    for question in (query, *reversed(earlier)):
        answer = _answer(question, summary)
        if answer:
            return answer
    return None


def _answer(query: str, summary: Dict[str, Any]) -> Optional[str]:
    labs, growth = summary.get("recent_labs") or [], summary.get("growth") or []
    named = [test for test in labs if re.search(rf"\b{re.escape(test['test'])}\b", query, re.I)]
    measures = [measure for measure, words in GROWTH_WORDS.items() if words.search(query)]
    about_labs = bool(named or LAB_WORDS.search(query))
    about_growth = bool(measures or GROWTH_ANY.search(query))

    parts: List[str] = []
    if about_labs:
        parts.append("\n\n".join(_one_test(test) for test in named) if named else _all_labs(labs))
    if about_growth:
        parts.append(_growth(growth, measures))
    if DOCTOR_WORDS.search(query):
        parts.append(_doctors(summary.get("doctors_seen") or []))
    if APPOINTMENT_WORDS.search(query):
        parts.append(_appointments(summary.get("appointments") or []))
    return "\n\n".join([INTRO, *parts, ADVICE]) if parts else None


def _doctors(doctors: List[Dict[str, Any]]) -> str:
    if not doctors:
        return "This record names no doctors."
    return "Doctors seen:\n" + "\n".join(
        f"- {d['doctor']}, {d['specialty']}, {d['place']}: latest visit on {day(d['visits'][0])}" for d in doctors)


def _appointments(appointments: List[Dict[str, Any]]) -> str:
    if not appointments:
        return "Nothing is booked."
    return "Upcoming appointments:\n" + "\n".join(
        f"- {moment(a['at'])}: {a['reason']} with {a['doctor']}, {a['place']}" for a in appointments)


def _one_test(test: Dict[str, Any]) -> str:
    *earlier, latest = test["results"]
    name = test["test"]
    if latest["value"] is None:
        text = f"The latest {name} result, on {day(latest['date'])}, is a text note from the lab instead of a number. " \
               "You can read it on the patient page."
    else:
        text = f"The latest {name} result is {amount(latest['value'], latest['unit'])}, on {day(latest['date'])}."
        if compared(latest):
            text += f" That is {compared(latest)}."
    if latest["corrected"]:
        text += " The lab corrected this result after first sending a different one."
    numbers = [f"{amount(r['value'], r['unit'])} on {day(r['date'])}" for r in reversed(earlier) if r["value"] is not None]
    if numbers:
        text += f"\n\nEarlier results: {'; '.join(numbers)}."
    return text


def _all_labs(labs: List[Dict[str, Any]]) -> str:
    if not labs:
        return "There are no lab results in this record."
    latest = [(test["test"], test["results"][-1]) for test in labs]
    ranged = [(name, r) for name, r in latest if compared(r)]
    outside = [(name, r) for name, r in ranged if "within" not in compared(r)]
    newest = max(r["date"] for _, r in latest)
    text = f"This record has results for {len(labs)} lab test{'s' if len(labs) != 1 else ''}. " \
           f"The newest are from {day(newest)}."
    if outside:
        lines = [f"- {name}: {amount(r['value'], r['unit'])} on {day(r['date'])}, {compared(r)}" for name, r in outside]
        text += "\n\nLatest results outside their reference range:\n" + "\n".join(lines)
        others = len(ranged) - len(outside)
        if others:
            text += f"\n\nThe latest results of the other {others} tests with a range are within it."
    elif ranged:
        text += " The latest result of every test with a reference range is within it."
    else:
        text += "\n\n" + "\n".join(
            f"- {name}: {amount(r['value'], r['unit'])} on {day(r['date'])}" for name, r in latest if r["value"] is not None
        )
    return text


def _growth(growth: List[Dict[str, Any]], measures: List[str]) -> str:
    facts = [fact for fact in growth if not measures or fact["measure"] in measures]
    if not facts:
        return "There are no matching growth measurements in this record."
    lines = []
    for fact in facts:
        line = f"{fact['name']} was {amount(fact['value'], fact['unit'])} on {day(fact['date'])}."
        if fact["summary"]:
            line += f" That is {fact['summary']['text'].split(': ', 1)[1]}"
        if fact["previous"]:
            before = fact["previous"][-1]
            line += f" Before that it was {amount(before['value'], fact['unit'])} on {day(before['date'])}."
        lines.append(line)
    if any(fact["percentile"] is not None for fact in facts):
        lines.append("Percentiles compare a child with others of the same age and sex, using the CDC 2000 growth charts.")
    return "\n\n".join(lines)
