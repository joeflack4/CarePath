"""FHIR R4 resources made from the stored patients and results."""
from features.lab_feed.catalog import FLAGS, TESTS

SEXES = {"M": "male", "F": "female", "O": "other"}
UCUM = "http://unitsofmeasure.org"


def to_patient(row: dict) -> dict:
    patient = {
        "resourceType": "Patient",
        "id": str(row["id"]),
        "identifier": [{"system": "urn:demo:mrn", "value": row["mrn"]}],
        "name": [{"family": row["family_name"], "given": [row["given_name"]]}],
        "gender": SEXES.get(row["sex"], "unknown"),
    }
    if row["birth_date"]:
        patient["birthDate"] = row["birth_date"]
    return patient


def to_observation(row: dict) -> dict:
    def quantity(value: float) -> dict:
        return {"value": value, "unit": row["unit"], "system": UCUM, "code": row["unit"]}

    observation = {
        "resourceType": "Observation",
        "id": str(row["id"]),
        "meta": {"versionId": str(row["version"])},
        "status": "corrected" if row["status"] == "C" else "final",
        "category": [{"coding": [{
            "system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "laboratory",
        }]}],
        "code": {"coding": [{
            "system": "http://loinc.org", "code": row["loinc"], "display": TESTS[row["loinc"]].name,
        }]},
        "subject": {"reference": f"Patient/{row['patient_id']}"},
        "effectiveDateTime": row["observed_at"],
        "referenceRange": [{"low": quantity(row["ref_low"]), "high": quantity(row["ref_high"])}],
    }
    if row["value_num"] is not None:
        observation["valueQuantity"] = quantity(row["value_num"])
    else:
        observation["valueString"] = row["value_text"]
    if row["flag"]:
        observation["interpretation"] = [{"coding": [{
            "system": "http://terminology.hl7.org/CodeSystem/v3-ObservationInterpretation",
            "code": row["flag"], "display": FLAGS[row["flag"]],
        }]}]
    return observation


def to_bundle(resources: list[dict], total: int) -> dict:
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": total,
        "entry": [{"resource": resource} for resource in resources],
    }


def outcome(code: str, text: str) -> dict:
    return {
        "resourceType": "OperationOutcome",
        "issue": [{"severity": "error", "code": code, "diagnostics": text}],
    }
