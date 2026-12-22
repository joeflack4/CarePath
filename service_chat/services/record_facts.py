"""Puts lab results, growth, doctors and appointments from the patient summary into plain lines."""
from datetime import date, datetime
from typing import Any, Dict

PRETTY_UNITS = {"kg/m2": "kg/m²", "10*3/uL": "thousand per µL"}

PROMPT_TESTS, PROMPT_RESULTS, PROMPT_VISITS, PROMPT_DAYS = 15, 3, 3, 6  # The most that goes into a prompt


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


def lab_line(test: Dict[str, Any]) -> str:
    """One test with its newest results first. Kept short, because the live model is paid for by length."""
    results = test["results"][-PROMPT_RESULTS:]
    latest = results[-1]
    parts = []
    for result in reversed(results):
        if result["value"] is None:
            text = "a text result, not shown here"
        else:
            text = amount(result["value"], result["unit"])
            side = compared(result).split(" ")[0]
            if side in ("above", "below"):
                text += f" ({side} range)"
        parts.append(f"{text} on {day(result['date'])}" + (" (corrected)" if result["corrected"] else ""))
    limits = "" if latest["low"] is None else f" (range {latest['low']:g} to {latest['high']:g})"
    # Several results can share a date, so say which is the latest instead of leaving the model to work it out
    text = f"- {test['test']}{limits}: latest result {parts[0]}"
    return text + (f". Earlier, newest first: {'; '.join(parts[1:])}" if len(parts) > 1 else "")


def growth_line(fact: Dict[str, Any]) -> str:
    line = f"- {fact['name']}: {amount(fact['value'], fact['unit'])} on {day(fact['date'])}"
    if fact["percentile"] is not None:
        line += f", percentile {int(fact['percentile'])} for age and sex (CDC 2000)"
    return line


def doctor_line(doctor: Dict[str, Any]) -> str:
    """A doctor who was seen, with the newest visits."""
    days, count = doctor["visits"], len(doctor["visits"])
    some = f"the last {PROMPT_DAYS} on" if count > PROMPT_DAYS else "on"
    return (f"- {doctor['doctor']}, {doctor['specialty']}, {doctor['place']}: {count} visit{'s' if count != 1 else ''}, "
            f"{some} {'; '.join(day(d) for d in days[:PROMPT_DAYS])}")


def appointment_line(appointment: Dict[str, Any]) -> str:
    a = appointment
    return f"- {moment(a['at'])}: {a['reason']} with {a['doctor']}, {a['specialty']}, {a['place']}"
