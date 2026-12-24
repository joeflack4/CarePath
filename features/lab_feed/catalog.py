"""The lab tests this feed accepts. The ranges are rough values for a demo, not clinical reference ranges."""
import re
from typing import NamedTuple


class Test(NamedTuple):
    loinc: str
    name: str
    unit: str  # A UCUM code
    low: float
    high: float
    panel: str


CBC, BMP = "CBC", "BMP"
PANELS = {CBC: ("58410-2", "CBC panel - Blood by Automated count"), BMP: ("51990-0", "Basic metabolic panel - Blood")}
PANEL_NAMES = {CBC: "Complete blood count", BMP: "Basic metabolic panel"}

TESTS = (
    Test("6690-2", "Leukocytes [#/volume] in Blood", "10*3/uL", 5.0, 14.5, CBC),
    Test("718-7", "Hemoglobin [Mass/volume] in Blood", "g/dL", 11.5, 15.5, CBC),
    Test("4544-3", "Hematocrit [Volume Fraction] of Blood", "%", 34, 45, CBC),
    Test("777-3", "Platelets [#/volume] in Blood", "10*3/uL", 150, 450, CBC),
    Test("2951-2", "Sodium [Moles/volume] in Serum or Plasma", "mmol/L", 135, 145, BMP),
    Test("2823-3", "Potassium [Moles/volume] in Serum or Plasma", "mmol/L", 3.5, 5.0, BMP),
    Test("2075-0", "Chloride [Moles/volume] in Serum or Plasma", "mmol/L", 98, 107, BMP),
    Test("1963-8", "Bicarbonate [Moles/volume] in Serum or Plasma", "mmol/L", 20, 28, BMP),
    Test("3094-0", "Urea nitrogen [Mass/volume] in Serum or Plasma", "mg/dL", 5, 18, BMP),
    Test("2160-0", "Creatinine [Mass/volume] in Serum or Plasma", "mg/dL", 0.2, 0.8, BMP),
    Test("2345-7", "Glucose [Mass/volume] in Serum or Plasma", "mg/dL", 70, 110, BMP),
)
BY_LOINC = {test.loinc: test for test in TESTS}

# What labs also call these tests. The first part of a test's name always counts
OTHER_NAMES = {
    "6690-2": ("WBC", "White blood cells", "White cell count", "Leucocytes"),
    "718-7": ("Hgb", "Haemoglobin"),
    "4544-3": ("Hct", "Haematocrit"),
    "777-3": ("Plt", "Platelet count", "Thrombocytes", "Thrombocyte count"),
    "2823-3": ("K",),
    "2951-2": ("Na",),
    "2075-0": ("Cl",),
    "1963-8": ("CO2", "Carbon dioxide", "HCO3"),
    "3094-0": ("BUN", "Blood urea nitrogen"),
}


def names_of(test: Test) -> tuple[str, ...]:
    return (test.name.split(" [")[0], *OTHER_NAMES.get(test.loinc, ()))


# Words that labs add to a name without meaning another test. A blood count is done on whole blood, so "hemoglobin, plasma" is another test
ADDITIONS = {CBC: {"total", "blood"}, BMP: {"total", "blood", "serum", "plasma"}}


def _plain(name: str, panel: str) -> tuple[str, ...]:
    """A name's words, in order, without the harmless additions."""
    return tuple(word for word in re.split(r"[\s,;:()/-]+", name.lower()) if word and word not in ADDITIONS[panel])


def is_name_of(name: str, test: Test) -> bool:
    """Is this one of the names we know for the test, apart from harmless additions? Any other word makes it another test."""
    words = _plain(name, test.panel)
    return bool(words) and words in {_plain(known, test.panel) for known in names_of(test)}
