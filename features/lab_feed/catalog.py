"""The lab tests this feed accepts. The ranges are rough pediatric values for a demo, not for clinical use."""
from typing import NamedTuple


class LabTest(NamedTuple):
    loinc: str
    name: str
    unit: str  # UCUM
    low: float
    high: float
    panel: str


TESTS = {test.loinc: test for test in (
    LabTest("6690-2", "Leukocytes [#/volume] in Blood", "10*3/uL", 5.0, 14.5, "CBC"),
    LabTest("718-7", "Hemoglobin [Mass/volume] in Blood", "g/dL", 11.5, 15.5, "CBC"),
    LabTest("4544-3", "Hematocrit [Volume Fraction] of Blood", "%", 34, 45, "CBC"),
    LabTest("777-3", "Platelets [#/volume] in Blood", "10*3/uL", 150, 450, "CBC"),
    LabTest("2951-2", "Sodium [Moles/volume] in Serum or Plasma", "mmol/L", 135, 145, "BMP"),
    LabTest("2823-3", "Potassium [Moles/volume] in Serum or Plasma", "mmol/L", 3.5, 5.0, "BMP"),
    LabTest("2075-0", "Chloride [Moles/volume] in Serum or Plasma", "mmol/L", 98, 107, "BMP"),
    LabTest("1963-8", "Bicarbonate [Moles/volume] in Serum or Plasma", "mmol/L", 20, 28, "BMP"),
    LabTest("3094-0", "Urea nitrogen [Mass/volume] in Serum or Plasma", "mg/dL", 5, 18, "BMP"),
    LabTest("2160-0", "Creatinine [Mass/volume] in Serum or Plasma", "mg/dL", 0.2, 0.8, "BMP"),
    LabTest("2345-7", "Glucose [Mass/volume] in Serum or Plasma", "mg/dL", 70, 110, "BMP"),
)}

# LOINC code and name of each panel
PANELS = {
    "CBC": ("58410-2", "CBC panel - Blood by Automated count"),
    "BMP": ("51990-0", "Basic metabolic panel - Blood"),
}

FLAGS = {
    "N": "Normal", "L": "Low", "H": "High", "LL": "Critical low", "HH": "Critical high", "A": "Abnormal",
}
