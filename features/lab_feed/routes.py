"""The lab feed's routes: its health, its patients, and the results as FHIR."""
import re
import time
from collections import deque
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from features.lab_feed import fhir, mllp
from features.lab_feed.catalog import TESTS
from features.lab_feed.store import feed_report, list_patients, rows
from features.lab_feed.synthetic import sample_batch

BATCHES_PER_MINUTE = 10  # From all visitors together

router = APIRouter()


class FhirResponse(JSONResponse):
    media_type = "application/fhir+json"


@router.get("/report")
async def report(request: Request):
    return feed_report(request.app.state.lab_feed_db)


@router.get("/patients")
async def patients(request: Request):
    return list_patients(request.app.state.lab_feed_db)


@router.get("/tests")
async def tests():
    return [test._asdict() for test in TESTS.values()]


def _limit_batches(sent: deque) -> None:
    now = time.monotonic()
    while sent and sent[0] <= now - 60:
        sent.popleft()
    if len(sent) >= BATCHES_PER_MINUTE:
        raise HTTPException(429, "Visitors have sent a lot of messages. Please try again in a minute.")
    sent.append(now)


@router.post("/samples")
async def send_samples(request: Request):
    """Send a few synthetic messages through the listener. Nothing in the request is used."""
    _limit_batches(request.app.state.lab_feed_batches)
    batch = sample_batch(datetime.now(timezone.utc))
    acks = await mllp.send(request.app.state.lab_feed_port, [message for _, message in batch])
    return [
        {"label": label, "ack_code": re.search(r"\rMSA\|(\w\w)", ack)[1]}
        for (label, _), ack in zip(batch, acks)
    ]


@router.get("/fhir/Patient/{patient_id}")
async def read_patient(request: Request, patient_id: str):
    found = rows(request.app.state.lab_feed_db, "SELECT * FROM patients WHERE id = ?", patient_id)
    if not found:
        return FhirResponse(fhir.outcome("not-found", "Patient not found"), 404)
    return FhirResponse(fhir.to_patient(found[0]))


@router.get("/fhir/Observation")
async def search_observations(
    request: Request, patient: str = "", code: str = "", count: Annotated[int, Query(alias="_count", ge=1, le=500)] = 100
):
    """Newest first. The code may be given as "718-7" or "http://loinc.org|718-7"."""
    if not patient:
        return FhirResponse(fhir.outcome("required", "The patient search parameter is required"), 400)
    found = rows(
        request.app.state.lab_feed_db,
        """SELECT r.*, o.patient_id, COUNT(*) OVER () AS total FROM results r JOIN orders o ON o.id = r.order_id
           WHERE o.patient_id = ? AND ? IN ('', r.loinc) ORDER BY r.observed_at DESC, r.id DESC LIMIT ?""",
        patient.removeprefix("Patient/"), code.removeprefix("http://loinc.org|"), count,
    )
    total = found[0]["total"] if found else 0
    return FhirResponse(fhir.to_bundle([fhir.to_observation(row) for row in found], total))
