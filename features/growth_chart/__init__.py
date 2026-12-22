"""The growth chart: a SMART on FHIR app. It reads CarePath's record only through the FHIR server, with a token."""
import re
import time
from datetime import date
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from carepath_common.access import User, check_patient, require_admin, require_user, session_id
from features.addresses import feature_url, public_origin
from features.base import Feature
from features.fhir_server.auth import AuthRecords, new_launch
from features.growth_chart.growth import (
    LOINC_MEASURES, MAX_AGE, MEASURES, MIN_AGE, NAMES, UNITS, age_at, curves, parent_summary, read_growth,
)
from features.growth_chart.smart import SANDBOX, SANDBOX_ISS, SmartClient, SmartError, start
from carepath_common.gate import in_process
from features.patient_record.record import PatientRecord
from service_db_api.db.base import DataStore, get_store

router = APIRouter()

CLIENT_ID = "carepath-growth-chart"
MAX_PENDING, MAX_OPEN = 5, 10  # Per session: sign-ins under way, and patients with an open chart
OUTSIDE = "outside"  # What the page calls the record opened from the sandbox. It's no patient, so only the admin sees it
NO_STORE = {"Cache-Control": "no-store"}


class ChartState:
    """
    The chart's side of one CarePath session, found by the session's id and removed when the session ends.

      pending  sign-ins under way, by their state
      open     access per patient. The tokens stay here: the browser never gets one
      closed   why a chart stays closed, by patient, after the visitor said no or closed it. "*" is every patient
    """

    def __init__(self, request: Request):
        self._session = session_id(request)
        self._records = request.app.state.sessions.charts

    async def read(self) -> Dict[str, Any]:
        return await self._records.get(self._session) or {"pending": {}, "open": {}, "closed": {}}

    async def write(self, state: Dict[str, Any]) -> None:
        await self._records.put(self._session, state)

    async def opened(self, patient: str, access: Dict[str, Any], asked: bool) -> None:
        """Keep access to a patient. `asked` is whether the visitor chose this on the consent page."""
        state = await self.read()
        if asked:
            state["closed"] = {}
        elif state["closed"]:
            return  # Closed meanwhile
        others = [(name, a) for name, a in state["open"].items() if name != patient]
        state["open"] = dict([*others[-(MAX_OPEN - 1):], (patient, {**access, "asked": asked})])
        await self.write(state)

    async def close(self, patient: str, reason: str) -> None:
        state = await self.read()
        state["open"].pop(patient, None)
        state["closed"][patient] = reason
        await self.write(state)


def _own(request: Request, feature: str) -> str:
    """The address of our own feature. If the app doesn't know its public one, a stand-in that only works in-process."""
    return feature_url(request, feature) or f"http://localhost{request.url.path.split('/growth-chart/')[0]}/{feature}"


def _client(request: Request, iss: str) -> SmartClient:
    """Our own FHIR server is in this process, so requests to it never go out over the network."""
    transport = in_process(request.app) if iss == _own(request, "fhir") else None
    return SmartClient(iss, transport)


def _is_sandbox(iss: str) -> bool:
    return iss.startswith(SANDBOX) and re.fullmatch(r"(sim/[A-Za-z0-9_-]+/)?fhir", iss.removeprefix(SANDBOX)) is not None


def _to_page(request: Request, patient: Optional[str], result: str) -> RedirectResponse:
    """Back to the Charts page. Only a known id and a fixed code go in the address, never outside text."""
    chosen = f"/{patient}" if patient and re.fullmatch(r"[A-Za-z0-9.-]{1,64}", patient) else ""
    return RedirectResponse(f"{public_origin(request) or ''}/#charts{chosen}?growth={result}", 303, headers=NO_STORE)


@router.get("/launch")
async def launch(
    request: Request, iss: str = SANDBOX_ISS, user: User = Depends(require_user), chart: ChartState = Depends()
):
    """
    Start a SMART launch that asks the visitor. A health record system passes `iss` and `launch`. Without them, the admin
    gets the sandbox.
    """
    query = request.query_params
    patient = query.get("from")
    own = feature_url(request, "growth-chart")
    if not own:
        return _to_page(request, patient, "not_configured")
    if request.url.netloc != urlsplit(own).netloc and "moved" not in query:
        # Reached by another of our addresses. The cookie must belong to the one the sign-in returns to.
        return RedirectResponse(f"{own}/launch?{request.url.query}&moved=1", 303, headers=NO_STORE)
    iss = iss.rstrip("/")
    if iss != _own(request, "fhir"):
        if not _is_sandbox(iss):
            return _to_page(request, patient, "server_not_allowed")
        await require_admin(user)  # Its patients aren't this patient
        patient = OUTSIDE
    try:
        endpoints = await _client(request, iss).discover()
    except SmartError as e:
        return _to_page(request, patient, e.code)
    address, new_state, pending = start(iss, endpoints, CLIENT_ID, f"{own}/callback", query.get("launch"))
    state = await chart.read()
    waiting = list(state["pending"].items())[-(MAX_PENDING - 1):]
    state["pending"] = {**dict(waiting), new_state: {**pending, "from": patient}}
    await chart.write(state)
    return RedirectResponse(address, 303, headers=NO_STORE)


@router.get("/callback")
async def callback(request: Request, user: User = Depends(require_user), chart: ChartState = Depends()):
    """The visitor is back from the authorization server."""
    query = request.query_params
    state = await chart.read()
    pending = state["pending"].pop(query.get("state", ""), None)
    if not pending:
        return _to_page(request, user.mrn, "state_mismatch")
    await chart.write(state)  # Each state works once
    patient = pending["from"] or OUTSIDE

    async def refused(code: str) -> RedirectResponse:
        await chart.close(patient, code)
        return _to_page(request, patient, code)

    if query.get("error"):
        return await refused("access_denied" if query["error"] == "access_denied" else "sign_in_failed")
    try:
        granted = await _client(request, pending["iss"]).exchange(pending, query.get("code", ""))
    except SmartError as e:
        return await refused(e.code)
    name = granted["patient"] if granted["iss"] == _own(request, "fhir") else OUTSIDE
    check_patient(user, name)
    await chart.opened(name, granted, asked=True)
    return _to_page(request, name, "connected")


async def _connect(request: Request, patient: str) -> Dict[str, Any]:
    """
    Open the chart without a consent page, for a signed-in user who may see the patient.

    The same SMART launch as with one, code, PKCE, state and token included. The app makes each trip to its own server
    for the visitor, inside this process, and that server checks the session again.
    """
    iss, redirect_uri = _own(request, "fhir"), f"{_own(request, 'growth-chart')}/callback"
    client, session = _client(request, iss), session_id(request)
    code = await new_launch(AuthRecords(request.app.state.store), session, patient, let_in=True)
    address, state, pending = start(iss, await client.discover(), CLIENT_ID, redirect_uri, code)
    return await client.exchange(pending, await client.authorize(address, session, state, redirect_uri))


@router.get("/data")
async def data(
    request: Request, patient: str, user: User = Depends(require_user), store: DataStore = Depends(get_store),
    chart: ChartState = Depends(),
):
    """Growth series, curves and the summary for a patient. Connects by itself, unless the visitor closed the chart."""
    check_patient(user, patient)

    def closed(error: Optional[str] = None) -> Response:
        # Not an error status: browsers log every one of those
        return JSONResponse({"open": False, **({"error": error} if error else {})}, headers=NO_STORE)

    state = await chart.read()
    reason = state["closed"].get(patient) or state["closed"].get("*")
    if reason:
        return closed(None if reason == "signed_out" else reason)
    access = state["open"].get(patient)
    if access and access["expires_at"] <= time.time():
        if access["asked"]:
            # They chose how long it lasts, so don't quietly start again
            await chart.close(patient, "session_expired")
            return closed("session_expired")
        access = None
    if not access and patient == OUTSIDE:
        return closed()
    try:
        if not access:
            if not await PatientRecord(store).patient(patient):
                raise HTTPException(status_code=404, detail="Patient not found")
            access = await _connect(request, patient)
            await chart.opened(patient, access, asked=False)
        client = _client(request, access["iss"])
        resource = await client.patient(access)
        observations = await client.observations(access, list(LOINC_MEASURES))
    except SmartError as e:
        return closed(e.code)
    return JSONResponse(_chart(resource, observations, access), headers=NO_STORE)


def _chart(resource: Dict[str, Any], observations: list, access: Dict[str, Any]) -> Dict[str, Any]:
    name = (resource.get("name") or [{}])[0]
    sex, born = resource.get("gender"), resource.get("birthDate")
    try:
        age = age_at(born, date.today().isoformat())
    except (TypeError, ValueError):
        age = None
    if sex not in ("male", "female") or age is None:
        return {"open": False, "error": "incomplete_patient"}
    growth = read_growth(observations, born, sex)
    return {
        "open": True,
        "server": urlsplit(access["iss"]).netloc,
        "expires_in": max(0, round(access["expires_at"] - time.time())),
        "patient": {
            "name": " ".join([*(name.get("given") or []), name.get("family") or ""]).strip() or "Unknown",
            "birth_date": born, "sex": sex, "age": int(age),
        },
        "ages": [MIN_AGE, MAX_AGE],
        "read": len(observations),
        "skipped": growth["skipped"],
        "measures": [{
            "id": measure,
            "name": NAMES[measure],
            "unit": UNITS[measure],
            "readings": growth["series"][measure],
            "curves": curves(measure, sex),
            "summary": parent_summary(measure, growth["series"][measure]),
        } for measure in MEASURES],
    }


@router.post("/sign-out")
async def sign_out(user: User = Depends(require_user), chart: ChartState = Depends()):
    """Close every open chart and forget its tokens. They stay closed until the visitor opens one again."""
    await chart.write({"pending": {}, "open": {}, "closed": {"*": "signed_out"}})
    return Response(status_code=204, headers=NO_STORE)


feature = Feature("growth-chart", router)
