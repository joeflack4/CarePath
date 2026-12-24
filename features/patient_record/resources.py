"""Builds and checks the FHIR R4 resources of the shared patient record."""
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

LOINC = "http://loinc.org"
UCUM = "http://unitsofmeasure.org"
MRN_SYSTEM = "urn:carepath:mrn"
CATEGORY = "http://terminology.hl7.org/CodeSystem/observation-category"
INTERPRETATION = "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation"

FLAGS = {"N": "Normal", "L": "Low", "H": "High", "LL": "Critical low", "HH": "Critical high", "A": "Abnormal"}
GENDERS = {"M": "male", "F": "female", "O": "other", "U": "unknown"}
STATUSES = {"registered", "preliminary", "final", "amended", "corrected", "cancelled", "entered-in-error", "unknown"}

Resource = Dict[str, Any]


def iso(moment: datetime) -> str:
    """UTC, to the second. Every stored time has this form, so sorting the text sorts the times."""
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def patient(mrn: str, family: str, given: str, birth_date: Optional[str], sex: Optional[str]) -> Resource:
    """A Patient. Its id is the MRN, which ingest limits to characters that FHIR ids allow."""
    name = {key: value for key, value in (("family", family), ("given", [given] if given else None)) if value}
    resource: Resource = {
        "resourceType": "Patient",
        "id": mrn,
        "identifier": [{"system": MRN_SYSTEM, "value": mrn}],
        "gender": GENDERS.get(sex or "", "unknown"),
    }
    if name:
        resource["name"] = [name]
    if birth_date:
        resource["birthDate"] = birth_date
    return resource


def patient_name(resource: Resource) -> str:
    name = (resource.get("name") or [{}])[0]
    return " ".join([*name.get("given", []), name.get("family", "")]).strip() or "Unknown"


def quantity(value: float, unit: str) -> Resource:
    return {"value": value, "unit": unit, "system": UCUM, "code": unit}


def interpretation(flag: str) -> List[Resource]:
    return [{"coding": [{"system": INTERPRETATION, "code": flag, "display": FLAGS[flag]}]}]


def observation(
    id: str,
    mrn: str,
    category: str,
    code: str,
    display: str,
    effective: str,
    value: Optional[float] = None,
    unit: Optional[str] = None,
    text: Optional[str] = None,
    flag: Optional[str] = None,
    low: Optional[float] = None,
    high: Optional[float] = None,
    status: str = "final",
    version: int = 1,
) -> Resource:
    """An Observation with a number and unit, a text, or neither (then it says the value is unknown)."""
    resource: Resource = {
        "resourceType": "Observation",
        "id": id,
        "meta": {"versionId": str(version)},
        "status": status,
        "category": [{"coding": [{"system": CATEGORY, "code": category}]}],
        "code": {"coding": [{"system": LOINC, "code": code, "display": display}], "text": display.split(" [")[0]},
        "subject": {"reference": f"Patient/{mrn}"},
        "effectiveDateTime": effective,
    }
    if value is not None:
        resource["valueQuantity"] = quantity(value, unit or "1")
    elif text is not None:
        resource["valueString"] = text
    else:
        resource["dataAbsentReason"] = {
            "coding": [{"system": "http://terminology.hl7.org/CodeSystem/data-absent-reason", "code": "unknown"}]
        }
    if flag:
        resource["interpretation"] = interpretation(flag)
    if low is not None and high is not None and unit:
        resource["referenceRange"] = [{"low": quantity(low, unit), "high": quantity(high, unit)}]
    return resource


def problems(resource: Resource) -> List[str]:
    """What's wrong with an Observation. Checks what this app relies on; it isn't the official FHIR validator."""
    found = []
    if resource.get("resourceType") != "Observation":
        found.append("resourceType must be Observation")
    if resource.get("status") not in STATUSES:
        found.append("status is invalid")
    coding = (resource.get("code", {}).get("coding") or [{}])[0]
    if coding.get("system") != LOINC or not re.fullmatch(r"\d{1,5}-\d", coding.get("code", "")):
        found.append("code must be a LOINC code")
    if not re.fullmatch(r"Patient/[A-Za-z0-9.-]{1,64}", resource.get("subject", {}).get("reference", "")):
        found.append("subject must be a Patient")
    try:
        datetime.fromisoformat(resource.get("effectiveDateTime", ""))
    except ValueError:
        found.append("effectiveDateTime is invalid")
    if sum(key in resource for key in ("valueQuantity", "valueString", "dataAbsentReason")) != 1:
        found.append("exactly one value, or a reason for its absence, is required")
    return found
