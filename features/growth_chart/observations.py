"""Turns FHIR Observations into the growth chart's measurements and parent summary."""
from collections import Counter
from datetime import date
from typing import Iterable, Optional

from features.growth_chart import cdc

LOINC = {"8302-2": "height", "29463-7": "weight", "39156-5": "bmi"}
LABELS = {"height": "Height", "weight": "Weight", "bmi": "BMI"}
UNITS = {"height": "cm", "weight": "kg", "bmi": "kg/m²"}
# UCUM unit -> what to multiply by to get the unit above
FACTORS = {
    "height": {"cm": 1, "m": 100, "[in_i]": 2.54, "[in_us]": 2.54},
    "weight": {"kg": 1, "g": 0.001, "[lb_av]": 0.45359237},
    "bmi": {"kg/m2": 1},
}
# Anything outside these is a recording error. They include babies, who are listed but not plotted.
LIMITS = {"height": (30, 230), "weight": (0.5, 300), "bmi": (8, 70)}


def age_on(day: date, birth_date: date) -> float:
    return (day - birth_date).days / 365.2425


def _measure(observation: dict) -> Optional[str]:
    for coding in observation.get("code", {}).get("coding", []):
        if coding.get("system") == "http://loinc.org" and coding.get("code") in LOINC:
            return LOINC[coding["code"]]
    return None


def _read(observation: dict, measure: str, birth_date: date, sex: str) -> dict:
    """One measurement. Raises ValueError with the reason if the record can't be used."""
    if observation.get("status") in ("entered-in-error", "cancelled"):
        raise ValueError(f"status {observation['status']}")
    quantity = observation.get("valueQuantity") or {}
    value = quantity.get("value")
    if not isinstance(value, (int, float)):
        raise ValueError("missing value")
    try:
        day = date.fromisoformat((observation.get("effectiveDateTime") or "")[:10])
    except ValueError:
        raise ValueError("missing or partial date") from None
    if day < birth_date:
        raise ValueError("dated before birth")
    unit = quantity.get("code") or quantity.get("unit")
    if unit not in FACTORS[measure]:
        raise ValueError(f"unknown unit {unit}")
    value *= FACTORS[measure][unit]
    low, high = LIMITS[measure]
    if not low <= value <= high:
        raise ValueError(f"{LABELS[measure].lower() if measure != 'bmi' else 'BMI'} out of range")

    age = age_on(day, birth_date)
    on_chart = cdc.MIN_AGE <= age <= cdc.MAX_AGE
    return {
        "date": day.isoformat(),
        "age": round(age, 2),
        "value": round(value, 1),
        "percentile": round(cdc.percentile_of(measure, sex, age, value), 1) if on_chart else None,
    }


def growth_data(observations: Iterable[dict], birth_date: date, sex: str) -> dict:
    """Everything the page shows for each measure, and why any records were left out."""
    points: dict[str, list] = {measure: [] for measure in LABELS}
    skipped: Counter = Counter()
    for observation in observations:
        measure = _measure(observation)
        if not measure:
            continue
        try:
            points[measure].append(_read(observation, measure, birth_date, sex))
        except ValueError as reason:
            skipped[str(reason)] += 1

    measures = {}
    for measure, label in LABELS.items():
        points[measure].sort(key=lambda point: point["date"])
        plotted = [point for point in points[measure] if point["percentile"] is not None]
        measures[measure] = {
            "label": label,
            "unit": UNITS[measure],
            "points": points[measure],
            "curves": cdc.curves(measure, sex),
            "summary": parent_summary(label, plotted[-1]) if plotted else None,
        }
    return {"measures": measures, "skipped": [{"reason": r, "count": n} for r, n in skipped.items()]}


# Fixed wording that can be reviewed: no generated text and no diagnosis
BANDS = (
    (3, "Below the 3rd percentile", "is smaller than most children of the same age and sex"),
    (85, "Typical range", "is within the range seen in most children of the same age and sex"),
    (97, "Above typical range", "is larger than most children of the same age and sex"),
    (101, "Above the 97th percentile", "is larger than almost all children of the same age and sex"),
)


def ordinal(n: int) -> str:
    suffix = "th" if 11 <= n % 100 <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def parent_summary(label: str, point: dict) -> dict:
    percentile = point["percentile"]
    title, text = next((title, text) for limit, title, text in BANDS if percentile < limit)
    if percentile < 1:
        place = "below the 1st percentile"
    elif percentile > 99:
        place = "above the 99th percentile"
    else:
        place = f"about the {ordinal(round(percentile))} percentile"
    return {"title": title, "text": f"{label} on {point['date']}: {place}. This {text}."}
