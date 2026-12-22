"""The synthetic children and their growth visits."""
import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Dict, List, NamedTuple, Tuple

from features.growth_chart.growth import DAYS_PER_YEAR, lms_at, value_at
from features.patient_record.record import CAREPATH, LABS, VITALS, PatientRecord
from features.patient_record.resources import Resource, iso, observation, patient
from service_db_api.db.base import DuplicateRecordError


class Child(NamedTuple):
    mrn: str
    family: str
    given: str
    birth_date: str
    sex: str  # M or F
    height_z: float  # Where they sit on the growth curves
    weight_z: float
    doctor: str  # Who they usually see: a provider_id in data/synthetic/providers.jsonl
    other_doctor: str  # Who they see now and then


CHILDREN = (
    Child("MRN1001", "Rivera", "Mateo", "2019-03-14", "M", 0.35, 0.45, "PROV-1002", "PROV-1003"),
    Child("MRN1002", "Okafor", "Chidi", "2012-07-30", "M", -0.2, -0.1, "PROV-1003", "PROV-1002"),
    Child("MRN1003", "Nguyen", "Linh", "2016-01-02", "F", -0.9, -0.6, "PROV-1002", "PROV-1003"),
    Child("MRN1004", "Ross-Wu", "Harper", "2021-05-21", "F", 1.2, 1.0, "PROV-1002", "PROV-1003"),
    Child("MRN1005", "O'Neil", "Sam", "2010-09-09", "M", 0.5, 1.5, "PROV-1003", "PROV-1002"),
)

HEIGHT = ("8302-2", "Body height")
WEIGHT = ("29463-7", "Body weight")
BMI = ("39156-5", "Body mass index")


def growth_visits(child: Child, now: datetime) -> List[Tuple[datetime, List[Resource]]]:
    """
    A visit about every 8 months from age 2, each with height, weight and BMI near the child's own curve.

    One visit also has the awkward records a real chart has: other units, and entries that must be skipped.
    """
    sex = "male" if child.sex == "M" else "female"
    born = datetime.combine(date.fromisoformat(child.birth_date), time(15), timezone.utc)

    def height(age: float) -> float:
        return value_at(child.height_z + 0.2 * math.sin(age * 1.3), lms_at("height", sex, age))

    def weight(age: float) -> float:
        return value_at(child.weight_z + 0.25 * math.cos(age * 1.1), lms_at("weight", sex, age))

    def reading(when: datetime, suffix: str, kind: Tuple[str, str], value, unit: str, **extra: Any) -> Resource:
        id = f"growth-{child.mrn}-{when:%Y%m%d}-{suffix}"  # The same every time, so seeding twice is harmless
        return observation(id, child.mrn, VITALS, *kind, iso(when), value, unit, **extra)

    visits = []
    age = 2.1
    while age <= 20 and (when := born + timedelta(days=round(age * DAYS_PER_YEAR))) <= now:
        h, w = height(age), weight(age)
        visits.append((when, [
            reading(when, "height", HEIGHT, round(h, 1), "cm"),
            reading(when, "weight", WEIGHT, round(w, 1), "kg"),
            reading(when, "bmi", BMI, round(w / (h / 100) ** 2, 1), "kg/m2"),
        ]))
        age += 0.7

    age = 5.4
    when = born + timedelta(days=round(age * DAYS_PER_YEAR))
    if when <= now:
        visits.append((when, [
            reading(when, "height-in", HEIGHT, round(height(age) / 2.54, 1), "[in_i]"),
            reading(when, "weight-lb", WEIGHT, round(weight(age) / 0.45359237, 1), "[lb_av]"),
            reading(when, "height-typo", HEIGHT, 999, "cm"),
            reading(when, "weight-error", WEIGHT, 20, "kg", status="entered-in-error"),
            reading(when, "height-missing", HEIGHT, None, "cm"),
        ]))
    return sorted(visits, key=lambda visit: visit[0])


async def seed_children(record: PatientRecord, now: datetime) -> None:
    for child in CHILDREN:
        await record.add_patient(
            patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH
        )
        for when, resources in growth_visits(child, now):
            for resource in resources:
                await record.add(resource, VITALS)
            visit = {
                "encounter_id": f"ENC-{child.mrn}-{when:%Y%m%d}",
                "patient_mrn": child.mrn,
                "type": "outpatient",
                # By the day, so it's the same every time
                "provider_id": child.other_doctor if when.toordinal() % 4 == 0 else child.doctor,
                "location": "CarePath Pediatrics",
                "start": iso(when),
                "end": iso(when + timedelta(minutes=30)),
                "diagnoses": [],
                "labs": [],
                "notes": "Well-child visit. Height and weight measured.",
            }
            try:
                await record.store.insert("encounters", visit)
            except DuplicateRecordError:
                pass


async def adopt_existing_patients(record: PatientRecord) -> None:
    """Bring CarePath's own synthetic patients, and the labs and weights of their visits, into the record."""
    for existing in await record.store.find("patients", limit=200):
        mrn = existing["mrn"]
        name = existing["name"]
        await record.add_patient(
            patient(mrn, name["last"], name["first"], existing["dob"], existing["sex"]), CAREPATH
        )
        for visit in await record.store.find("encounters", {"patient_mrn": mrn}):
            weight = (visit.get("vitals") or {}).get("weight_kg")
            if weight:
                await record.add(
                    observation(f"{visit['encounter_id']}-weight", mrn, VITALS, *WEIGHT, visit["start"], weight, "kg"),
                    VITALS,
                )
            for lab in visit.get("labs") or []:
                await record.add(
                    observation(f"{visit['encounter_id']}-{lab['loinc']}", mrn, LABS, lab["loinc"], lab["name"],
                                lab["collected_at"], lab["value"], lab["unit"]),
                    LABS, order=visit["encounter_id"],
                )


async def seed_record(record: PatientRecord) -> None:
    async def seed() -> None:
        await adopt_existing_patients(record)
        await seed_children(record, datetime.now(timezone.utc))

    await record.seed_once("patient-record", seed)
