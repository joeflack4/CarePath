"""The FHIR R4 resources of each kind of record. dbt's staging models read these places."""
import hashlib
from typing import Any, Dict, List

from features.patient_record.record import LABS
from features.patient_record.resources import Resource, observation, patient
from features.patient_record.synthetic import CHILDREN

PAYER_SYSTEM = "urn:carepath:payer"
MEMBER_SYSTEM = "urn:carepath:member"
CLAIM_SYSTEM = "urn:carepath:claim"
NPI_SYSTEM = "http://hl7.org/fhir/sid/us-npi"
ICD10 = "http://hl7.org/fhir/sid/icd-10-cm"
CPT, HCPCS = "http://www.ama-assn.org/go/cpt", "https://www.cms.gov/Medicare/Coding/HCPCSReleaseCodeSets"
CLAIM_TYPE = "http://terminology.hl7.org/CodeSystem/claim-type"
PRIORITY = "http://terminology.hl7.org/CodeSystem/processpriority"


def short_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:24]


def seeded() -> Dict[str, Resource]:
    """CarePath's five synthetic children, by MRN. Every workspace has them."""
    return {c.mrn: patient(c.mrn, c.family, c.given, c.birth_date, c.sex) for c in CHILDREN}


def lab_resources(parsed: Dict[str, Any]) -> List[Resource]:
    """The patient the message names, and its results as the lab feed makes them."""
    found = [patient(parsed["mrn"], parsed["family"], parsed["given"], parsed["birth_date"], parsed["sex"])]
    for result in parsed["results"]:
        key = short_hash(f"{parsed['order']}|{result['loinc']}")
        found.append(observation(
            f"lab-{key}", parsed["mrn"], LABS, result["loinc"], result["name"], result["at"], result["value"], result["unit"],
            result["text"], result["flag"], result["low"], result["high"], status="corrected" if result["corrected"] else "final",
        ))
    return found


def coverage_resources(row: Dict[str, str], key: str) -> List[Resource]:
    coverage: Resource = {
        "resourceType": "Coverage",
        "id": f"cov-{short_hash(key)}",
        "status": row["status"],
        "subscriberId": row["member_id"],
        "beneficiary": {"reference": f"Patient/{row['mrn']}"},
        "payor": [{"identifier": {"system": PAYER_SYSTEM, "value": row["payer_id"]}, "display": row["payer_name"]}],
        "period": {"start": row["coverage_start"], **({"end": row["coverage_end"]} if row["coverage_end"] else {})},
        "class": [{"type": {"coding": [{"system": "http://terminology.hl7.org/CodeSystem/coverage-class", "code": kind}]}, "value": value}
                  for kind, value in (("plan", row["plan_name"]), ("group", row["group_number"])) if value],
    }
    return [patient(row["mrn"], row["last_name"], row["first_name"], row["birth_date"], row["sex"]), coverage]


def _money(value: float) -> Dict[str, Any]:
    return {"value": value, "currency": "USD"}


def claim_resources(parsed: Dict[str, Any], key: str) -> List[Resource]:
    dates = [line["date"] for line in parsed["lines"]]
    period = {"start": min(dates), "end": max(line["end"] for line in parsed["lines"])}
    items = []
    for line in parsed["lines"]:
        item: Dict[str, Any] = {
            "sequence": line["sequence"],
            "productOrService": {"coding": [{"system": CPT if line["code"][0].isdigit() else HCPCS, "code": line["code"]}]},
            "servicedDate": line["date"],
            "quantity": {"value": line["quantity"]},
            "net": _money(line["amount"]),
        }
        if line["diagnoses"]:
            item["diagnosisSequence"] = line["diagnoses"]
        items.append(item)
    return [{
        "resourceType": "Claim",
        "id": f"clm-{short_hash(key)}",
        "identifier": [{"system": CLAIM_SYSTEM, "value": parsed["claim_number"]}],
        "status": "cancelled" if parsed["frequency"] == "8" else "active",
        "type": {"coding": [{"system": CLAIM_TYPE, "code": "professional"}]},
        "use": "claim",
        "patient": {"reference": f"Patient/{parsed['mrn']}"},
        "billablePeriod": period,
        "created": parsed["created"] or period["end"],
        "insurer": {"identifier": {"system": PAYER_SYSTEM, "value": parsed["payer"]["id"]}, "display": parsed["payer"]["name"]},
        "provider": {"identifier": {"system": NPI_SYSTEM, "value": parsed["provider"]["npi"]}, "display": parsed["provider"]["name"]},
        "priority": {"coding": [{"system": PRIORITY, "code": "normal"}]},
        "insurance": [{"sequence": 1, "focal": True, "coverage": {"identifier": {"system": MEMBER_SYSTEM, "value": parsed["member_id"]}}}],
        "diagnosis": [{"sequence": number, "diagnosisCodeableConcept": {"coding": [{"system": ICD10, "code": code}]}}
                      for number, code in enumerate(parsed["diagnoses"], 1)],
        "item": items,
        "total": _money(parsed["total"]),
    }]
