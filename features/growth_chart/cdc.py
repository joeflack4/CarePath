"""Percentiles from the CDC 2000 growth charts, ages 2 to 20.

The files in cdc/ are unmodified downloads from https://www.cdc.gov/growthcharts/data/zscore/ (statage.csv,
wtage.csv and bmiagerev.csv, 2026-12-13). Each row gives L, M and S for a sex (1 = male) and an age in months.
bmiagerev.csv repeats its header row halfway.
"""
import csv
import math
from bisect import bisect_right
from functools import cache
from pathlib import Path
from statistics import NormalDist
from typing import NamedTuple

FILES = {"height": "statage.csv", "weight": "wtage.csv", "bmi": "bmiagerev.csv"}
SEXES = {"1": "male", "2": "female"}
MIN_AGE, MAX_AGE = 2, 20
PERCENTILES = (3, 10, 25, 50, 75, 90, 97)


class Lms(NamedTuple):
    L: float
    M: float
    S: float


def read_rows(measure: str) -> list[dict]:
    with open(Path(__file__).parent / "cdc" / FILES[measure], newline="") as file:
        return [row for row in csv.DictReader(file) if row["Sex"] in SEXES]


@cache
def _table(measure: str, sex: str) -> tuple[list[float], list[Lms]]:
    rows = [row for row in read_rows(measure) if SEXES[row["Sex"]] == sex]
    return [float(row["Agemos"]) for row in rows], [Lms(*(float(row[k]) for k in "LMS")) for row in rows]


def lms_at(measure: str, sex: str, age: float) -> Lms:
    """L, M and S at an age in years, interpolated between rows as the CDC describes."""
    if not MIN_AGE <= age <= MAX_AGE:
        raise ValueError(f"Age {age} is outside {MIN_AGE} to {MAX_AGE}")
    months, values = _table(measure, sex)
    i = min(bisect_right(months, age * 12), len(months) - 1)
    part = (age * 12 - months[i - 1]) / (months[i] - months[i - 1])
    return Lms(*(a + (b - a) * part for a, b in zip(values[i - 1], values[i])))


def value_at_z(z: float, lms: Lms) -> float:
    if abs(lms.L) < 1e-9:
        return lms.M * math.exp(lms.S * z)
    return lms.M * (1 + lms.L * lms.S * z) ** (1 / lms.L)


def z_score(value: float, lms: Lms) -> float:
    if abs(lms.L) < 1e-9:
        return math.log(value / lms.M) / lms.S
    return ((value / lms.M) ** lms.L - 1) / (lms.L * lms.S)


def percentile_of(measure: str, sex: str, age: float, value: float) -> float:
    return NormalDist().cdf(z_score(value, lms_at(measure, sex, age))) * 100


def value_at_percentile(measure: str, sex: str, age: float, percentile: float) -> float:
    return value_at_z(NormalDist().inv_cdf(percentile / 100), lms_at(measure, sex, age))


@cache
def curves(measure: str, sex: str) -> list[dict]:
    """The percentile curves to draw, as [age, value] points every quarter of a year."""
    ages = [MIN_AGE + i / 4 for i in range((MAX_AGE - MIN_AGE) * 4 + 1)]
    return [
        {"percentile": p, "points": [[age, round(value_at_percentile(measure, sex, age, p), 2)] for age in ages]}
        for p in PERCENTILES
    ]
