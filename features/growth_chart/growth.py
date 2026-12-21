"""CDC 2000 growth percentiles (ages 2 to 20), and reading growth measurements from FHIR. Not for clinical use."""
import csv
import math
from bisect import bisect_right
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

MEASURES = {"height": "statage.csv", "weight": "wtage.csv", "bmi": "bmiagerev.csv"}
LOINC_MEASURES = {"8302-2": "height", "29463-7": "weight", "39156-5": "bmi"}
UNITS = {"height": "cm", "weight": "kg", "bmi": "kg/m2"}
NAMES = {"height": "Height", "weight": "Weight", "bmi": "BMI"}

MIN_AGE, MAX_AGE = 2, 20
DAYS_PER_YEAR = 365.2425

# Percentile to z-score, as used for the CDC files' own percentile columns
Z_SCORES = {3: -1.880793608, 5: -1.644853627, 10: -1.281551566, 25: -0.67448975, 50: 0.0, 75: 0.67448975,
            85: 1.036433389, 90: 1.281551566, 95: 1.644853627, 97: 1.880793608}
CURVES = (3, 10, 25, 50, 75, 90, 97)

# Limits after conversion. Babies are real records, even though these charts start at 2.
PLAUSIBLE = {"height": (30, 230), "weight": (0.5, 300), "bmi": (8, 70)}
TO_STANDARD = {
    "height": {"cm": 1, "m": 100, "[in_i]": 2.54, "[in_us]": 2.54},
    "weight": {"kg": 1, "g": 0.001, "[lb_av]": 0.45359237},
    "bmi": {"kg/m2": 1},
}


class Lms(NamedTuple):
    l: float  # noqa: E741
    m: float
    s: float


def _load(name: str) -> Dict[str, List[Tuple[float, Lms]]]:
    rows: Dict[str, List[Tuple[float, Lms]]] = {"male": [], "female": []}
    with open(Path(__file__).parent / "cdc" / name, newline="") as file:
        for row in csv.DictReader(file):
            if row["Sex"] in ("1", "2"):  # One file repeats its header halfway
                sex = "male" if row["Sex"] == "1" else "female"
                rows[sex].append((float(row["Agemos"]), Lms(*(float(row[key]) for key in "LMS"))))
    return rows


TABLES = {measure: _load(name) for measure, name in MEASURES.items()}


def lms_at(measure: str, sex: str, age: float) -> Lms:
    """L, M and S at an age in years, interpolated between table rows as the CDC describes."""
    if not MIN_AGE <= age <= MAX_AGE:
        raise ValueError(f"Age {age} is outside {MIN_AGE} to {MAX_AGE}")
    rows = TABLES[measure][sex]
    months = age * 12
    after = min(max(bisect_right(rows, months, key=lambda row: row[0]), 1), len(rows) - 1)
    (low_age, low), (high_age, high) = rows[after - 1], rows[after]
    part = min(max((months - low_age) / (high_age - low_age), 0), 1)
    return Lms(*(a + (b - a) * part for a, b in zip(low, high)))


def z_score(value: float, lms: Lms) -> float:
    if abs(lms.l) < 1e-9:
        return math.log(value / lms.m) / lms.s
    return ((value / lms.m) ** lms.l - 1) / (lms.l * lms.s)


def value_at(z: float, lms: Lms) -> float:
    if abs(lms.l) < 1e-9:
        return lms.m * math.exp(lms.s * z)
    return lms.m * (1 + lms.l * lms.s * z) ** (1 / lms.l)


def percentile(measure: str, sex: str, age: float, value: float) -> float:
    return 50 * (1 + math.erf(z_score(value, lms_at(measure, sex, age)) / math.sqrt(2)))


def curves(measure: str, sex: str, step: float = 0.25) -> List[Dict[str, Any]]:
    """The percentile curves to draw, as [age, value] points."""
    ages = [MIN_AGE + step * n for n in range(round((MAX_AGE - MIN_AGE) / step) + 1)]
    return [
        {"percentile": p, "points": [[a, round(value_at(Z_SCORES[p], lms_at(measure, sex, a)), 2)] for a in ages]}
        for p in CURVES
    ]


def age_at(birth_date: str, when: str) -> float:
    return (date.fromisoformat(when[:10]) - date.fromisoformat(birth_date)).days / DAYS_PER_YEAR


def _reading(measure: str, resource: Dict[str, Any], birth_date: str, sex: str) -> Dict[str, Any]:
    """One measurement ready to plot. Raises ValueError with the reason if the record can't be used."""
    status = resource.get("status")
    if status in ("entered-in-error", "cancelled"):
        raise ValueError(f"marked {status}")
    quantity = resource.get("valueQuantity") or {}
    raw, when = quantity.get("value"), resource.get("effectiveDateTime")
    if not isinstance(raw, (int, float)) or isinstance(raw, bool) or not isinstance(when, str):
        raise ValueError("missing value or date")
    try:
        datetime.fromisoformat(when)
        age = age_at(birth_date, when)
    except ValueError:
        raise ValueError("missing value or date") from None
    unit = quantity.get("code") or quantity.get("unit") or ""
    factor = TO_STANDARD[measure].get(unit)
    if factor is None:
        raise ValueError("unknown unit")
    value = raw * factor
    low, high = PLAUSIBLE[measure]
    if not low <= value <= high:
        raise ValueError(f"{NAMES[measure]} is not plausible")
    return {
        "id": resource.get("id"),
        "date": when[:10],
        "age": round(age, 3),
        "value": round(value, 2),
        "percentile": round(percentile(measure, sex, age, value), 2) if MIN_AGE <= age <= MAX_AGE else None,
        "converted_from": None if factor == 1 else unit,
    }


def read_growth(resources: List[Dict[str, Any]], birth_date: str, sex: str) -> Dict[str, Any]:
    """Sort FHIR observations into height, weight and BMI series, and count what was skipped and why."""
    series: Dict[str, List[Dict[str, Any]]] = {measure: [] for measure in MEASURES}
    skipped: Dict[str, int] = {}
    for resource in resources:
        codings = (resource.get("code") or {}).get("coding") or []
        measure = next((LOINC_MEASURES[c["code"]] for c in codings
                        if c.get("system") == "http://loinc.org" and c.get("code") in LOINC_MEASURES), None)
        if not measure:
            continue
        try:
            series[measure].append(_reading(measure, resource, birth_date, sex))
        except ValueError as reason:
            skipped[str(reason)] = skipped.get(str(reason), 0) + 1
    for readings in series.values():
        readings.sort(key=lambda r: r["age"])
    return {"series": series, "skipped": [{"reason": r, "count": n} for r, n in skipped.items()]}


# Fixed wording for parents. Nothing here is generated, and none of it is a diagnosis.

def _ordinal(number: int) -> str:
    if number % 100 in (11, 12, 13):
        return f"{number}th"
    return f"{number}{({1: 'st', 2: 'nd', 3: 'rd'}).get(number % 10, 'th')}"


def band(value: float) -> Tuple[str, str]:
    """A label and sentence for a percentile."""
    if value < 3:
        return "Below the 3rd percentile", "is lower than for most children of the same age and sex"
    if value < 85:
        return "Typical range", "is within the range seen in most children of the same age and sex"
    if value < 97:
        return "Above the typical range", "is higher than for most children of the same age and sex"
    return "Above the 97th percentile", "is higher than for almost all children of the same age and sex"


def percentile_text(value: float) -> str:
    if value < 1:
        return "below the 1st percentile"
    if value > 99:
        return "above the 99th percentile"
    return f"about the {_ordinal(int(value))} percentile"  # Rounded down, to agree with band()


def parent_summary(measure: str, readings: List[Dict[str, Any]]) -> Optional[Dict[str, str]]:
    """Fixed wording about the latest measurement the charts cover, or None."""
    plotted = [r for r in readings if r["percentile"] is not None]
    if not plotted:
        return None
    latest = plotted[-1]
    label, sentence = band(latest["percentile"])
    day = date.fromisoformat(latest["date"])
    return {
        "label": label,
        "text": f"{NAMES[measure]} on {day:%b} {day.day}, {day.year}: {percentile_text(latest['percentile'])}. This {sentence}.",
    }
