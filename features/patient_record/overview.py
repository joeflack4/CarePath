"""Reads the shared record into the shapes the patient page and the chat assistant use."""
from datetime import date
from typing import Any, Dict, List, Optional

from features.growth_chart.growth import NAMES, UNITS, parent_summary, read_growth
from features.patient_record.care import appointments, doctor_of, doctors_seen, providers, today, visit_kind, visit_kinds
from features.patient_record.record import CAREPATH, LABS, VITALS, PatientRecord
from features.patient_record.resources import FLAGS, Resource, patient_name
from service_db_api.db.base import Record

CHAT_RESULTS_PER_TEST = 5


def _age(birth_date: Optional[str]) -> Optional[int]:
    if not birth_date:
        return None
    born, today = date.fromisoformat(birth_date), date.today()
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def _value(part: Dict[str, Any]) -> Any:
    return part["valueQuantity"]["value"] if "valueQuantity" in part else part.get("valueString")


def lab_result(record: Record) -> Dict[str, Any]:
    resource = record["resource"]
    flag = resource["interpretation"][0]["coding"][0]["code"] if resource.get("interpretation") else None
    reference = (resource.get("referenceRange") or [None])[0]
    number = resource.get("valueQuantity")
    return {
        "id": record["id"],
        "version": record["version"],
        "at": resource["effectiveDateTime"],
        "value": number["value"] if number else None,
        "text": resource.get("valueString"),
        "unit": number["unit"] if number else None,
        "flag": flag,
        "flag_text": FLAGS.get(flag) if flag else None,
        "abnormal": flag not in (None, "N"),
        "low": reference["low"]["value"] if reference else None,
        "high": reference["high"]["value"] if reference else None,
        "corrected": resource["status"] == "corrected",
        "previous": [_value(earlier) for earlier in record["previous"]],
    }


def lab_tests(labs: List[Record]) -> List[Dict[str, Any]]:
    """Results grouped by test, oldest first."""
    tests: Dict[str, Dict[str, Any]] = {}
    for record in labs:
        code = record["resource"]["code"]
        loinc = code["coding"][0]["code"]
        test = tests.setdefault(loinc, {
            "loinc": loinc, "name": code["text"], "panel": record.get("panel"), "results": []
        })
        test["results"].append(lab_result(record))
    return sorted(tests.values(), key=lambda t: (t["panel"] or "", t["name"]))


def growth_facts(vitals: List[Record], patient: Resource) -> List[Dict[str, Any]]:
    """The latest height, weight and BMI, with percentiles for ages the charts cover."""
    if patient.get("gender") not in ("male", "female") or not patient.get("birthDate"):
        return []
    series = read_growth([r["resource"] for r in vitals], patient["birthDate"], patient["gender"])["series"]
    facts = []
    for measure, readings in series.items():
        if readings:
            latest = readings[-1]
            facts.append({
                "measure": measure,
                "name": NAMES[measure],
                "unit": UNITS[measure],
                "date": latest["date"],
                "value": latest["value"],
                "percentile": latest["percentile"],
                "previous": [{"date": r["date"], "value": r["value"]} for r in readings[-4:-1]],
                "summary": parent_summary(measure, readings) if latest["percentile"] is not None else None,
            })
    return facts


def heights_and_weights(vitals: List[Record], patient: Resource) -> List[Dict[str, Any]]:
    """Every day with a height or a weight, newest first."""
    if patient.get("gender") not in ("male", "female") or not patient.get("birthDate"):
        return []
    series = read_growth([r["resource"] for r in vitals], patient["birthDate"], patient["gender"])["series"]
    days: Dict[str, Dict[str, Any]] = {}
    for measure in ("height", "weight"):
        for reading in series[measure]:
            days.setdefault(reading["date"], {"date": reading["date"]})[measure] = reading["value"]
    return [days[day] for day in sorted(days, reverse=True)]


def timeline(encounters: List[Record], vitals: List[Record], labs: List[Record], patient: Resource,
             doctors: Dict[str, Record]) -> List[Dict]:
    """Visits, with who was seen and what was measured, and lab orders, newest first."""
    measured: Dict[str, List[str]] = {}
    if patient.get("birthDate") and patient.get("gender") in ("male", "female"):
        series = read_growth([r["resource"] for r in vitals], patient["birthDate"], patient["gender"])["series"]
        for measure, readings in series.items():
            for r in readings:
                unit = UNITS[measure].replace("m2", "m²")
                measured.setdefault(r["date"], []).append(f"{NAMES[measure]} {r['value']:g} {unit}")
    events = [{
        "id": visit["encounter_id"],
        "kind": "visit",
        "at": visit["start"],
        "title": visit_kind(visit),
        "detail": ", ".join(filter(None, [doctor_of(visit, doctors), visit.get("location")])),
        "items": measured.get(visit["start"][:10], []),
    } for visit in encounters]

    orders: Dict[str, List[Record]] = {}
    for record in labs:
        orders.setdefault(record.get("order") or record["id"], []).append(record)
    for order, records in orders.items():
        results = [(record["resource"]["code"]["text"], lab_result(record)) for record in records]
        out = [
            f"{name} {r['value']:g} {r['unit']}: {r['flag_text'].lower()}"
            for name, r in results if r["abnormal"] and r["value"] is not None
        ]
        corrected = [
            f"{name} corrected from {r['previous'][-1]} to {_shown(r)}"
            for name, r in results if r["corrected"] and r["previous"]
        ]
        events.append({
            "id": order,
            "kind": "lab",
            "at": records[0]["resource"]["effectiveDateTime"],
            "title": records[0].get("panel") or "Lab result",
            "detail": f"{len(records)} result{'s' if len(records) != 1 else ''}"
                      + (f", {len(out)} outside the reference range" if out else ""),
            "items": out + corrected,
            "abnormal": bool(out),
        })
    return sorted(events, key=lambda e: (e["at"], e["id"]), reverse=True)


def _shown(result: Dict[str, Any]) -> str:
    return result["text"] if result["value"] is None else f"{result['value']:g}"


async def list_patients(record: PatientRecord, source: Optional[str] = None) -> List[Dict[str, Any]]:
    rows = []
    for resource in await record.patients(source):
        rows.append({
            "mrn": resource["id"],
            "name": patient_name(resource),
            "age": _age(resource.get("birthDate")),
            "sex": resource["gender"],
        })
    return sorted(rows, key=lambda r: (r["age"] is None or r["age"] >= 20, r["mrn"]))


async def patient_overview(record: PatientRecord, mrn: str) -> Optional[Dict[str, Any]]:
    """Everything the patient page shows, except the growth chart, which reads the record through SMART."""
    resource = await record.patient(mrn)
    if not resource:
        return None
    vitals = await record.observations(mrn, VITALS)
    labs = await record.observations(mrn, LABS)
    encounters = await record.store.find("encounters", {"patient_mrn": mrn})
    doctors = await providers(record.store)
    return {
        "patient": {
            "mrn": mrn,
            "name": patient_name(resource),
            "birth_date": resource.get("birthDate"),
            "age": _age(resource.get("birthDate")),
            "sex": resource["gender"],
        },
        "growth": growth_facts(vitals, resource),
        "labs": lab_tests(labs),
        "appointments": appointments(mrn, doctors),
        "timeline": timeline(encounters, vitals, labs, resource, doctors),
    }


# For the chat assistant. Lab messages come from outside, so no free text of theirs reaches the model:
# only numbers, dates, known flags, and test names and units from our own catalog.

async def as_chat_patient(record: PatientRecord, mrn: str) -> Optional[Dict[str, Any]]:
    """A patient known only from the shared record, in the form of CarePath's own patient records."""
    resource = await record.patient(mrn)
    if not resource:
        return None
    trusted = await record.came_from(mrn) == CAREPATH
    name = (resource.get("name") or [{}])[0] if trusted else {}
    return {
        "mrn": mrn,
        "name": {"first": " ".join(name.get("given", [])), "last": name.get("family", "")},
        "dob": resource.get("birthDate"),
        "sex": {"male": "M", "female": "F"}.get(resource["gender"], "U"),
        "conditions": [],
        "medications": [],
        "allergies": [],
    }


async def care_context(record: PatientRecord, mrn: str, visits: List[Record]) -> Dict[str, Any]:
    """Visits, doctors seen and booked appointments for the assistant's patient summary, and the day they are true for."""
    doctors = await providers(record.store)
    return {"today": today().isoformat(), "visits": visit_kinds(visits), "doctors_seen": doctors_seen(visits, doctors),
            "appointments": appointments(mrn, doctors)}


def extremes(results: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The lowest and the highest of all results of a test, in the unit of the latest one. Of equal ones, the newest."""
    numbers = [r for r in results if r["value"] is not None]
    same = [r for r in reversed(numbers) if r["unit"] == numbers[-1]["unit"]]
    if not same:
        return {}
    return {name: {"date": r["at"][:10], **{key: r[key] for key in ("value", "unit", "low", "high")}}
            for name, r in (("lowest", min(same, key=lambda r: r["value"])), ("highest", max(same, key=lambda r: r["value"])))}


async def chat_context(record: PatientRecord, mrn: str) -> Dict[str, Any]:
    """Recent labs and growth for the assistant's patient summary."""
    resource = await record.patient(mrn)
    if not resource:
        return {"recent_labs": [], "growth": [], "heights_and_weights": []}
    labs = []
    for test in lab_tests(await record.observations(mrn, LABS)):
        results = [{
            "date": r["at"][:10],
            "value": r["value"],
            "unit": r["unit"],
            "flag": r["flag_text"],
            "low": r["low"],
            "high": r["high"],
            "corrected": r["corrected"],
            "text_result": r["value"] is None,  # The text itself stays out
        } for r in test["results"][-CHAT_RESULTS_PER_TEST:]]
        labs.append({"test": test["name"], "loinc": test["loinc"], "results": results, "in_record": len(test["results"]),
                     **extremes(test["results"])})
    vitals = await record.observations(mrn, VITALS)
    return {"recent_labs": labs, "growth": growth_facts(vitals, resource), "heights_and_weights": heights_and_weights(vitals, resource)}
