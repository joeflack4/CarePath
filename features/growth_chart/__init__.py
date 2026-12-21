"""The growth chart: a SMART on FHIR app. It sees CarePath's record only through the FHIR server, with a token."""
import re
import time
from datetime import date
from typing import Any, Dict, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from features.addresses import feature_url, public_origin
from features.base import Feature
from features.growth_chart.growth import (
    LOINC_MEASURES, MAX_AGE, MEASURES, MIN_AGE, NAMES, UNITS, age_at, curves, parent_summary, read_growth,
)
from features.growth_chart.smart import SANDBOX, SANDBOX_ISS, SmartClient, SmartError, start
from service_db_api.db.base import DataStore, get_store
from service_db_api.db.expiring import ExpiringRecords

router = APIRouter()

CLIENT_ID = "carepath-growth-chart"
COOKIE = "record_session"  # Browsers share cookies between ports, so copies run side by side need their own name
SESSION_SECONDS = 3600
MAX_PENDING, MAX_OPEN = 5, 10  # Per session: sign-ins under way, and patients with an open chart
OUTSIDE = "outside"  # What the page calls the record opened from the sandbox
NO_STORE = {"Cache-Control": "no-store"}


def get_sessions(store: DataStore = Depends(get_store)) -> ExpiringRecords:
    """Tokens stay in here. The browser only gets the key, in a cookie that scripts can't read."""
    return ExpiringRecords(store, "growth_sessions", ttl=SESSION_SECONDS)


def _own_iss(request: Request) -> Optional[str]:
    return feature_url(request, "fhir")


def _client(request: Request, iss: str) -> SmartClient:
    """Our own FHIR server is in this process, so requests to it never go out over the network."""
    transport = httpx.ASGITransport(app=request.app) if iss == _own_iss(request) else None
    return SmartClient(iss, transport)


def _allowed(request: Request, iss: str) -> bool:
    if iss == _own_iss(request):
        return True
    return iss.startswith(SANDBOX) and re.fullmatch(r"(sim/[A-Za-z0-9_-]+/)?fhir", iss.removeprefix(SANDBOX)) is not None


def _to_page(request: Request, patient: Optional[str], result: str) -> RedirectResponse:
    """Back to the patient page. Only a known id and a fixed code go in the address, never outside text."""
    chosen = f"/{patient}" if patient and re.fullmatch(r"[A-Za-z0-9.-]{1,64}", patient) else ""
    return RedirectResponse(f"{public_origin(request) or ''}/#patient{chosen}?growth={result}", 303, headers=NO_STORE)


def _set_cookie(request: Request, response: Response, value: str, max_age: int = SESSION_SECONDS) -> None:
    address = urlsplit(feature_url(request, "growth-chart") or "")
    response.set_cookie(COOKIE, value, max_age=max_age, path=address.path or "/", httponly=True, samesite="lax",
                        secure=address.scheme == "https")


@router.get("/launch")
async def launch(request: Request, iss: str = SANDBOX_ISS, sessions: ExpiringRecords = Depends(get_sessions)):
    """Start a SMART launch. A health record system passes `iss` and `launch`; without them, use the sandbox."""
    query = request.query_params
    patient = query.get("from")
    own = feature_url(request, "growth-chart")
    if not own:
        return _to_page(request, patient, "not_configured")
    if request.url.netloc != urlsplit(own).netloc and "moved" not in query:
        # Reached by another of our addresses. The cookie must belong to the one the sign-in returns to.
        return RedirectResponse(f"{own}/launch?{request.url.query}&moved=1", 303, headers=NO_STORE)
    iss = iss.rstrip("/")
    if not _allowed(request, iss):
        return _to_page(request, patient, "server_not_allowed")
    try:
        endpoints = await _client(request, iss).discover()
    except SmartError as e:
        return _to_page(request, patient, e.code)
    address, state, pending = start(iss, endpoints, CLIENT_ID, f"{own}/callback", query.get("launch"))

    response = RedirectResponse(address, 303, headers=NO_STORE)
    key = request.cookies.get(COOKIE, "")
    session = await sessions.get(key)
    waiting = list((session or {}).get("pending", {}).items())[-(MAX_PENDING - 1):]
    value = {"pending": {**dict(waiting), state: {**pending, "from": patient}}, "open": (session or {}).get("open", {})}
    if session is None:
        key = await sessions.add(value)
    else:
        await sessions.replace(key, value)
    _set_cookie(request, response, key)
    return response


@router.get("/callback")
async def callback(request: Request, sessions: ExpiringRecords = Depends(get_sessions)):
    """The visitor is back from the authorization server."""
    query = request.query_params
    key = request.cookies.get(COOKIE, "")
    session = await sessions.get(key)
    if session is None:
        return _to_page(request, None, "session_expired")
    pending = session["pending"].pop(query.get("state", ""), None)
    if not pending:
        return _to_page(request, None, "state_mismatch")
    await sessions.replace(key, session)  # Each state works once
    if query.get("error"):
        return _to_page(request, pending["from"], "access_denied" if query["error"] == "access_denied"
                        else "sign_in_failed")
    try:
        granted = await _client(request, pending["iss"]).exchange(pending, query.get("code", ""))
    except SmartError as e:
        return _to_page(request, pending["from"], e.code)
    name = granted["patient"] if granted["iss"] == _own_iss(request) else OUTSIDE
    others = [(patient, access) for patient, access in session["open"].items() if patient != name]
    session["open"] = dict([*others[-(MAX_OPEN - 1):], (name, granted)])
    await sessions.replace(key, session)
    return _to_page(request, name, "connected")


@router.get("/data")
async def data(request: Request, patient: str, sessions: ExpiringRecords = Depends(get_sessions)):
    """Growth series, curves and the summary for a patient whose chart is open."""
    if not feature_url(request, "growth-chart"):
        return JSONResponse({"open": False, "error": "not_configured"}, headers=NO_STORE)
    session = await sessions.get(request.cookies.get(COOKIE, ""))
    access = (session or {}).get("open", {}).get(patient)
    if not access:
        # Not an error status: this chart just hasn't been opened, and browsers log every 401
        return JSONResponse({"open": False}, headers=NO_STORE)
    if access["expires_at"] <= time.time():
        return JSONResponse({"open": False, "error": "session_expired"}, headers=NO_STORE)
    client = _client(request, access["iss"])
    try:
        resource = await client.patient(access)
        observations = await client.observations(access, list(LOINC_MEASURES))
    except SmartError as e:
        return JSONResponse({"open": False, "error": e.code}, headers=NO_STORE)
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
async def sign_out(request: Request, sessions: ExpiringRecords = Depends(get_sessions)):
    """Forget every open chart and its tokens."""
    await sessions.take(request.cookies.get(COOKIE, ""))
    response = Response(status_code=204, headers=NO_STORE)
    _set_cookie(request, response, "", max_age=0)
    return response


feature = Feature("growth-chart", router)
