"""Puts lab results and growth from the patient summary into plain lines."""
from datetime import date
from typing import Any, Dict

PRETTY_UNITS = {"kg/m2": "kg/m²", "10*3/uL": "thousand per µL"}


def day(iso_date: str) -> str:
    when = date.fromisoformat(iso_date)
    return f"{when:%b} {when.day}, {when.year}"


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
    """One test with its recent results, newest first."""
    parts = []
    for result in reversed(test["results"]):
        if result["value"] is None:
            text = "a text result, not shown here"
        else:
            text = amount(result["value"], result["unit"])
            if compared(result):
                text += f", {compared(result)}"
        parts.append(f"{text} on {day(result['date'])}" + (" (corrected)" if result["corrected"] else ""))
    return f"- {test['test']}: " + "; ".join(parts)


def growth_line(fact: Dict[str, Any]) -> str:
    line = f"- {fact['name']}: {amount(fact['value'], fact['unit'])} on {day(fact['date'])}"
    if fact["percentile"] is not None:
        line += f", percentile {int(fact['percentile'])} for age and sex (CDC 2000)"
    return line
