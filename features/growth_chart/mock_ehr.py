"""A synthetic health record system: SMART sign-in and a FHIR R4 server, so the demo needs no network.

The launch id picks a patient, or a problem to show: "denied", "noscope" or "expired".
"""
import math
import secrets
from datetime import date, timedelta
from typing import Annotated, Optional
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse

from features.growth_chart import cdc
from features.growth_chart.config import own_ehr, own_url
from features.growth_chart.smart import challenge_for

CODE_SECONDS = 5 * 60
TOKEN_SECONDS = 60 * 60
EXPIRED_DEMO_SECONDS = 3
PAGE_SIZE = 12
MAX_BODY = 10_000
YEAR = 365.2425

# id -> name, sex, age, and how far from the median (in z-scores) their height and weight are
PATIENTS = {
    "demo-girl": ("Avery", "Example", "female", 14.3, 0.35, 0.45),
    "demo-boy": ("Jordan", "Sample", "male", 9.6, -0.2, -0.1),
}

router = APIRouter()
ShortText = Annotated[str, Query(max_length=2000)]


def _birth_date(patient_id: str) -> date:
    return date.today() - timedelta(days=round(PATIENTS[patient_id][3] * YEAR))


def _observations(patient_id: str) -> list[dict]:
    """Measurements that follow the child's own percentiles with a gentle wobble, plus some bad records."""
    _, _, sex, age_now, height_z, weight_z = PATIENTS[patient_id]
    records: list[dict] = []

    def height(age):
        return cdc.value_at_z(height_z + 0.2 * math.sin(age * 1.3), cdc.lms_at("height", sex, age))

    def weight(age):
        return cdc.value_at_z(weight_z + 0.25 * math.cos(age * 1.1), cdc.lms_at("weight", sex, age))

    def add(code, name, value, unit, age, status="final"):
        record = {
            "resourceType": "Observation",
            "id": f"{patient_id}-{len(records) + 1}",
            "status": status,
            "category": [{"coding": [{
                "system": "http://terminology.hl7.org/CodeSystem/observation-category", "code": "vital-signs",
            }]}],
            "code": {"coding": [{"system": "http://loinc.org", "code": code, "display": name}]},
            "subject": {"reference": f"Patient/{patient_id}"},
            "effectiveDateTime": (_birth_date(patient_id) + timedelta(days=round(age * YEAR))).isoformat(),
        }
        if value is not None:
            record["valueQuantity"] = {
                "value": round(value, 1), "unit": unit, "system": "http://unitsofmeasure.org", "code": unit,
            }
        records.append(record)

    age = 2.1
    while age < age_now:
        add("8302-2", "Body height", height(age), "cm", age)
        add("29463-7", "Body weight", weight(age), "kg", age)
        add("39156-5", "Body mass index", weight(age) / (height(age) / 100) ** 2, "kg/m2", age)
        age += 0.7
    # Good, but in inches and pounds
    add("8302-2", "Body height", height(5.5) / 2.54, "[in_i]", 5.5)
    add("29463-7", "Body weight", weight(5.5) / 0.45359237, "[lb_av]", 5.5)
    # Bad
    add("8302-2", "Body height", 999, "cm", 5.5)
    add("29463-7", "Body weight", 20, "kg", 5.5, status="entered-in-error")
    add("8302-2", "Body height", None, "cm", 5.5)
    return records


def _outcome(status: int, code: str) -> JSONResponse:
    issue = {"severity": "error", "code": code}
    return JSONResponse({"resourceType": "OperationOutcome", "issue": [issue]}, status)


@router.get("/fhir/.well-known/smart-configuration", name="mock_smart_configuration")
async def smart_configuration(request: Request):
    return {
        "authorization_endpoint": own_url(request, "mock_authorize"),
        "token_endpoint": own_url(request, "mock_token"),
        "code_challenge_methods_supported": ["S256"],
        "capabilities": ["launch-ehr", "launch-standalone", "client-public", "context-ehr-patient"],
    }


@router.get("/authorize", name="mock_authorize")
async def authorize(
    request: Request,
    redirect_uri: ShortText = "",
    state: ShortText = "",
    aud: ShortText = "",
    scope: ShortText = "",
    launch: ShortText = "",
    code_challenge: ShortText = "",
    code_challenge_method: ShortText = "",
):
    # Only our own callback, or anyone could use this address to send people to another site
    if redirect_uri != own_url(request, "growth_callback"):
        raise HTTPException(400, "Unknown redirect_uri")
    if not code_challenge or code_challenge_method != "S256":
        raise HTTPException(400, "PKCE with S256 is required")
    if aud != own_ehr(request):
        raise HTTPException(400, "Unknown aud")
    if launch == "denied":
        answer = {"error": "access_denied"}
    else:
        answer = {"code": secrets.token_urlsafe(24)}
        request.app.state.mock_ehr_codes[answer["code"]] = {
            "launch": launch, "scope": scope, "challenge": code_challenge,
        }
    return RedirectResponse(f"{redirect_uri}?{urlencode({**answer, 'state': state})}", 302)


@router.post("/token", name="mock_token")
async def token(request: Request):
    if int(request.headers.get("content-length") or MAX_BODY + 1) > MAX_BODY:
        raise HTTPException(413, "Too large")
    form = {key: values[0] for key, values in parse_qs((await request.body()).decode(errors="replace")).items()}
    grant = request.app.state.mock_ehr_codes.pop(form.get("code"))  # A code works once
    if (
        not grant
        or form.get("grant_type") != "authorization_code"
        or form.get("redirect_uri") != own_url(request, "growth_callback")
        or challenge_for(form.get("code_verifier", "")) != grant["challenge"]
    ):
        return JSONResponse({"error": "invalid_grant"}, 400)

    launch = grant["launch"]
    scopes = [scope for scope in grant["scope"].split() if not scope.startswith("launch")]
    if launch == "noscope":
        scopes = [scope for scope in scopes if "Observation" not in scope]
    access_token = secrets.token_urlsafe(32)
    patient = launch if launch in PATIENTS else "demo-girl"
    request.app.state.mock_ehr_tokens[access_token] = {"patient": patient, "scopes": scopes}
    return {
        "access_token": access_token,
        "token_type": "Bearer",
        "expires_in": EXPIRED_DEMO_SECONDS if launch == "expired" else TOKEN_SECONDS,
        "scope": " ".join(scopes),
        "patient": patient,
    }


def _refusal(request: Request, patient_id: str, scope: str) -> Optional[JSONResponse]:
    """Why this token can't read this patient's data, if it can't."""
    access_token = request.headers.get("authorization", "").removeprefix("Bearer ")
    grant = request.app.state.mock_ehr_tokens.get(access_token)
    if not grant:
        return _outcome(401, "login")
    if patient_id != grant["patient"] or scope not in grant["scopes"]:
        return _outcome(403, "forbidden")
    return None


@router.get("/fhir/Patient/{patient_id}")
async def read_patient(request: Request, patient_id: str):
    if refusal := _refusal(request, patient_id, "patient/Patient.read"):
        return refusal
    given, family, sex, *_ = PATIENTS[patient_id]
    return {
        "resourceType": "Patient",
        "id": patient_id,
        "name": [{"given": [given], "family": family}],
        "gender": sex,
        "birthDate": _birth_date(patient_id).isoformat(),
    }


@router.get("/fhir/Observation", name="mock_observations")
async def search_observations(
    request: Request, patient: str = "", code: ShortText = "", offset: Annotated[int, Query(ge=0, le=10_000)] = 0
):
    if refusal := _refusal(request, patient, "patient/Observation.read"):
        return refusal
    wanted = {token.rpartition("|")[2] for token in code.split(",") if token}
    found = [
        record for record in _observations(patient)
        if not wanted or record["code"]["coding"][0]["code"] in wanted
    ]
    links = []
    if offset + PAGE_SIZE < len(found):
        query = urlencode({"patient": patient, "code": code, "offset": offset + PAGE_SIZE})
        links = [{"relation": "next", "url": f"{own_url(request, 'mock_observations')}?{query}"}]
    return {
        "resourceType": "Bundle",
        "type": "searchset",
        "total": len(found),
        "link": links,
        "entry": [{"resource": record} for record in found[offset:offset + PAGE_SIZE]],
    }
