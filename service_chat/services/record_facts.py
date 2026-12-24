"""Puts lab results, growth, visits, doctors and appointments from the patient summary into plain lines."""
from datetime import date, datetime
from typing import Any, Dict, List

PRETTY_UNITS = {"kg/m2": "kg/m²", "10*3/uL": "thousand per µL"}

PROMPT_TESTS, PROMPT_RESULTS, PROMPT_VISITS, PROMPT_DAYS = 15, 3, 3, 6  # The most that goes into a prompt
PROMPT_PAST = 25  # The same for the short lines of all visits, and of earlier heights and weights


def day(iso_date: str) -> str:
    when = date.fromisoformat(iso_date)
    return f"{when:%b} {when.day}, {when.year}"


def moment(local_time: str) -> str:
    """A clinic's own time, such as "Tuesday, Jan 5, 2027 at 3:30 PM"."""
    when = datetime.fromisoformat(local_time)
    return f"{when:%A}, {day(local_time[:10])} at {when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


def amount(value: float, unit: str) -> str:
    unit = PRETTY_UNITS.get(unit, unit)
    return f"{value:g}{'' if unit == '%' else ' '}{unit}"


def compared(result: Dict[str, Any]) -> str:
    """How a result sits against its reference range, or "" without one."""
    if result["value"] is None or result["low"] is None or result["high"] is None:
        return ""
    side = "below" if result["value"] < result["low"] else "above" if result["value"] > result["high"] else "within"
    return f"{side} the reference range of {result['low']:g} to {result['high']:g}"


def _outside(result: Dict[str, Any]) -> str:
    side = compared(result).split(" ")[0]
    return f" ({side} range)" if side in ("above", "below") else ""


def lab_line(test: Dict[str, Any]) -> str:
    """One test with its newest results first. Kept short, because the live model is paid for by length."""
    results = test["results"][-PROMPT_RESULTS:]
    latest = results[-1]
    parts = []
    for result in reversed(results):
        if result["value"] is None:
            text = "a text result, not shown here"
        else:
            text = amount(result["value"], result["unit"]) + _outside(result)
        parts.append(f"{text} on {day(result['date'])}" + (" (corrected)" if result["corrected"] else ""))
    limits = "" if latest["low"] is None else f" (range {latest['low']:g} to {latest['high']:g})"
    # Several results can share a date, so say which is the latest instead of leaving the model to work it out
    text = f"- {test['test']}{limits}: latest result {parts[0]}"
    text += f". Earlier, newest first: {'; '.join(parts[1:])}" if len(parts) > 1 else ""
    if test.get("in_record", 0) > PROMPT_RESULTS and "lowest" in test:
        text += f". Of all {test['in_record']}: " + ", ".join(
            f"{name} {test[name]['value']:g}{_outside(test[name])} on {day(test[name]['date'])}" for name in ("lowest", "highest"))
    return text


def out_of_range_line(labs: List[Dict[str, Any]]) -> str:
    """Which of the latest results are out of range, so that the model needn't count them. "" if none has a range."""
    latest = [(test["test"], test["results"][-1]) for test in labs]
    sides = [(name, result, compared(result).split(" ")[0]) for name, result in latest if compared(result)]
    if not sides:
        return ""
    out = [f"{name} {result['value']:g} ({side})" for name, result, side in sides if side != "within"]
    listed = "; ".join(out[:PROMPT_TESTS]) + (f"; and {len(out) - PROMPT_TESTS} more" if len(out) > PROMPT_TESTS else "")
    return f"Of the latest result of each test, {len(out) or 'none'} of {len(sides)} {'is' if len(out) < 2 else 'are'} out of range" + (f": {listed}" if out else "") + "."


def growth_line(fact: Dict[str, Any]) -> str:
    line = f"- {fact['name']}: {amount(fact['value'], fact['unit'])} on {day(fact['date'])}"
    if fact["percentile"] is not None:
        line += f", percentile {int(fact['percentile'])} for age and sex (CDC 2000)"
    return line


def labs_left_out(labs: List[Dict[str, Any]]) -> str:
    """Says which results the prompt doesn't list, or "" if it lists them all."""
    older = [t["test"] for t in labs[:PROMPT_TESTS] if t.get("in_record", len(t["results"])) > PROMPT_RESULTS]
    notes = []
    if older:
        which = "every test" if len(older) == len(labs) > 1 else ", ".join(older)
        notes.append(f"Only the newest {PROMPT_RESULTS} results of a test are listed here. The record has older ones of {which}. The lowest and highest are of all of them.")
    if len(labs) > PROMPT_TESTS:
        notes.append(f"{len(labs) - PROMPT_TESTS} more tests aren't listed here.")
    return " ".join(notes)


def _newest_and_first(rows: List[Any], what: str) -> tuple:
    """At most PROMPT_PAST of these, and how the list begins. The very first one always stays, as people compare with it."""
    if len(rows) <= PROMPT_PAST:
        return rows, f"All {what}, newest first"
    return [*rows[:PROMPT_PAST - 1], rows[-1]], f"Of {len(rows)} {what}, only the newest {PROMPT_PAST - 1} and the very first, newest first"


def visit_lines(visits: List[Dict[str, str]]) -> str:
    """The days of all visits, by kind."""
    shown, title = _newest_and_first(visits, "visits")
    kinds: Dict[str, List[str]] = {}
    for visit in shown:
        kinds.setdefault(visit["kind"], []).append(day(visit["date"]))
    return "\n".join([f"{title}:", *(f"- {kind}: {'; '.join(days)}" for kind, days in kinds.items())])


def past_growth_line(days: List[Dict[str, Any]]) -> str:
    """Heights and weights before the latest ones."""
    shown, title = _newest_and_first(days[1:], "earlier heights and weights")
    if not shown:
        return "There are no earlier heights or weights in the record."
    units = {"height": "cm", "weight": "kg"}
    listed = "; ".join(f"{day(d['date'])}: " + ", ".join(amount(d[m], unit) for m, unit in units.items() if m in d) for d in shown)
    return f"{title}: {listed}. Earlier BMIs aren't listed here."


def doctor_line(doctor: Dict[str, Any]) -> str:
    """A doctor who was seen, with the newest visits."""
    days, count = doctor["visits"], len(doctor["visits"])
    some = f"the last {PROMPT_DAYS} on" if count > PROMPT_DAYS else "on"
    return (f"- {doctor['doctor']}, {doctor['specialty']}, {doctor['place']}: {count} visit{'s' if count != 1 else ''}, "
            f"{some} {'; '.join(day(d) for d in days[:PROMPT_DAYS])}")


def appointment_line(appointment: Dict[str, Any]) -> str:
    a = appointment
    return f"- {moment(a['at'])}: {a['reason']} with {a['doctor']}, {a['specialty']}, {a['place']}"
