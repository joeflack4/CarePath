"""CarePath's patient record as FHIR R4, read only, for apps with a SMART access token."""
import re
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute

from features.addresses import feature_url
from features.base import Feature
from features.fhir_server import auth
from features.fhir_server.auth import NO_STORE, OBSERVATION_SCOPE, PATIENT_SCOPE, AuthRecords
from features.patient_record.record import PatientRecord
from features.patient_record.resources import LOINC, MRN_SYSTEM
from service_db_api.db.base import DataStore, Record, get_store

DEFAULT_COUNT, MAX_COUNT = 20, 100
SEARCH_PARAMETERS = {"patient", "subject", "code", "category", "date", "_count", "_after"}


class FhirError(Exception):
    def __init__(self, status: int, code: str, text: str):
        super().__init__(text)
        self.status, self.code = status, code


class FhirJson(JSONResponse):
    media_type = "application/fhir+json"

    def __init__(self, content: Any, status_code: int = 200, headers: Optional[Dict[str, str]] = None, **options):
        super().__init__(content, status_code, {**NO_STORE, **(headers or {})}, **options)


class FhirRoute(APIRoute):
    """Answers problems with an OperationOutcome, as FHIR clients expect."""

    def get_route_handler(self) -> Callable:
        handler = super().get_route_handler()

        async def fhir_handler(request: Request) -> Response:
            try:
                return await handler(request)
            except FhirError as e:
                headers = {"WWW-Authenticate": "Bearer"} if e.status == 401 else {}
                return FhirJson({
                    "resourceType": "OperationOutcome",
                    "issue": [{"severity": "error", "code": e.code, "diagnostics": str(e)}],
                }, e.status, headers)

        return fhir_handler


router = APIRouter()
router.include_router(auth.router)
fhir = APIRouter(route_class=FhirRoute, default_response_class=FhirJson)


def access(scope: str) -> Callable:
    """
    Dependency: the patient this token is for, if it has the scope.

    The token only works while the CarePath session it came from is open, and may see that patient.
    """

    async def check(request: Request, records: AuthRecords = Depends()) -> str:
        kind, _, token = request.headers.get("authorization", "").partition(" ")
        grant = await records.tokens.get(token) if kind.lower() == "bearer" else None
        user = await request.app.state.sessions.user_by_key(grant["session"]) if grant else None
        if not user or not user.may_see(grant["patient"]):
            raise FhirError(401, "login", "A valid access token is required")
        if scope not in grant["scopes"]:
            raise FhirError(403, "forbidden", f"This needs the scope {scope}")
        return grant["patient"]

    return check


@fhir.get("/metadata")
async def capability_statement(request: Request):
    base = feature_url(request, "fhir") or ""
    return FhirJson({
        "resourceType": "CapabilityStatement",
        "status": "active",
        "date": "2026-12-21",
        "kind": "instance",
        "implementation": {"description": "CarePath demo record, synthetic data only", "url": base},
        "fhirVersion": "4.0.1",
        "format": ["application/fhir+json"],
        "rest": [{
            "mode": "server",
            "security": {"service": [{"coding": [{
                "system": "http://terminology.hl7.org/CodeSystem/restful-security-service", "code": "SMART-on-FHIR"
            }]}]},
            "resource": [
                {"type": "Patient", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [
                    {"name": "_id", "type": "token"}, {"name": "identifier", "type": "token"}]},
                {"type": "Observation", "interaction": [{"code": "read"}, {"code": "search-type"}], "searchParam": [
                    {"name": "patient", "type": "reference"}, {"name": "code", "type": "token"},
                    {"name": "category", "type": "token"}, {"name": "date", "type": "date"}]},
            ],
        }],
    })


def _bundle(resources: List[Dict[str, Any]], total: int, base: str, links: Dict[str, str]) -> FhirJson:
    return FhirJson({
        "resourceType": "Bundle",
        "type": "searchset",
        "total": total,
        "link": [{"relation": relation, "url": url} for relation, url in links.items()],
        "entry": [{"fullUrl": f"{base}/{r['resourceType']}/{r['id']}", "resource": r, "search": {"mode": "match"}}
                  for r in resources],
    })


@fhir.get("/Patient")
async def search_patients(
    request: Request, mine: str = Depends(access(PATIENT_SCOPE)), store: DataStore = Depends(get_store)
):
    """Only ever finds the token's own patient."""
    query = request.query_params
    wanted = query.get("_id") or query.get("identifier", "").removeprefix(f"{MRN_SYSTEM}|")
    resource = await PatientRecord(store).patient(mine) if wanted in ("", mine) else None
    found = [resource] if resource else []
    return _bundle(found, len(found), feature_url(request, "fhir") or "", {"self": str(request.url)})


@fhir.get("/Patient/{id}")
async def read_patient(id: str, mine: str = Depends(access(PATIENT_SCOPE)), store: DataStore = Depends(get_store)):
    resource = await PatientRecord(store).patient(id) if id == mine else None
    if not resource:
        raise FhirError(403 if id != mine else 404, "forbidden" if id != mine else "not-found",
                        "This token is for a different patient" if id != mine else "Patient not found")
    return FhirJson(resource)


def _tokens(text: str, system: str) -> List[str]:
    """The codes in a comma-separated `system|code` search value. Codes of another system match nothing."""
    codes = []
    for item in filter(None, text.split(",")):
        given, bar, code = item.rpartition("|")
        codes.append(code if not bar or given == system else "")
    return codes


def _date_test(text: str) -> Callable[[str], bool]:
    match = re.fullmatch(r"(eq|ge|gt|le|lt)?(\d{4}-\d{2}-\d{2})", text)
    if not match:
        raise FhirError(400, "value", "date must look like ge2026-01-31")
    day = match[2]
    return {
        "eq": lambda d: d == day, "ge": lambda d: d >= day, "gt": lambda d: d > day,
        "le": lambda d: d <= day, "lt": lambda d: d < day,
    }[match[1] or "eq"]


@fhir.get("/Observation")
async def search_observations(
    request: Request, mine: str = Depends(access(OBSERVATION_SCOPE)), store: DataStore = Depends(get_store)
):
    """A patient's observations, oldest first, in pages."""
    query = request.query_params
    unknown = set(query) - SEARCH_PARAMETERS
    if unknown:
        raise FhirError(400, "not-supported", f"Search parameter not supported: {sorted(unknown)[0][:40]}")
    patient = (query.get("patient") or query.get("subject") or "").removeprefix("Patient/")
    if not patient:
        raise FhirError(400, "required", "patient is required")
    if patient != mine:
        raise FhirError(403, "forbidden", "This token is for a different patient")

    found: List[Record] = await PatientRecord(store).observations(patient)
    if query.get("category"):
        categories = {item.rpartition("|")[2] for item in query["category"].split(",")}
        found = [r for r in found if r["category"] in categories]
    if query.get("code"):
        codes = set(_tokens(query["code"], LOINC))
        found = [r for r in found if r["resource"]["code"]["coding"][0]["code"] in codes]
    for text in query.getlist("date"):
        matches = _date_test(text)
        found = [r for r in found if matches(r["resource"]["effectiveDateTime"][:10])]

    count = query.get("_count", str(DEFAULT_COUNT))
    if not count.isdecimal() or int(count) < 1:
        raise FhirError(400, "value", "_count must be a positive number")
    size, start = min(int(count), MAX_COUNT), 0
    if query.get("_after"):
        # Pages continue after a record, not a position, so results that arrive meanwhile don't shift them
        start = next((i + 1 for i, r in enumerate(found) if r["id"] == query["_after"]), -1)
        if start < 0:
            raise FhirError(410, "not-found", "That page no longer exists. Search again.")
    page = found[start:start + size]

    base = feature_url(request, "fhir") or ""
    kept = [(key, value) for key, value in query.multi_items() if key != "_after"]
    links = {"self": f"{base}/Observation?{urlencode(query.multi_items())}"}
    if start + size < len(found):
        links["next"] = f"{base}/Observation?{urlencode([*kept, ('_after', page[-1]['id'])])}"
    return _bundle([r["resource"] for r in page], len(found), base, links)


@fhir.get("/Observation/{id}")
async def read_observation(
    id: str, mine: str = Depends(access(OBSERVATION_SCOPE)), store: DataStore = Depends(get_store)
):
    found = await PatientRecord(store).observation(id)
    if not found or found["mrn"] != mine:  # The same answer for both, so ids of other patients aren't revealed
        raise FhirError(404, "not-found", "Observation not found")
    return FhirJson(found["resource"])


router.include_router(fhir)
# The FHIR routes need a token instead of a session. The sign-in routes in auth.py each say what they need.
feature = Feature("fhir", router, checks_access_itself=True)
