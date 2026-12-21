"""The growth chart's own routes. Tokens stay here: the browser only gets a cookie with a random session id."""
import secrets
import time
from datetime import date
from typing import Annotated, Optional

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse

from features.growth_chart import smart
from features.growth_chart.config import own_ehr, own_url
from features.growth_chart.observations import LOINC, growth_data
from features.growth_chart.smart import SmartError

SESSION_SECONDS = 60 * 60
COOKIE = "growth_chart_session"
PAGE = "growth-chart"  # Its address in the frontend is /#growth-chart


def no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(dependencies=[Depends(no_store)])


def _http(request: Request, iss: str) -> httpx.AsyncClient:
    return request.app.state.growth_http["own" if iss == own_ehr(request) else "external"]


def _session(request: Request) -> Optional[dict]:
    return request.app.state.growth_sessions.get(request.cookies.get(COOKIE))


def _cookie_options(request: Request) -> dict:
    return {
        "path": request.app.url_path_for("growth_launch").removesuffix("/launch"),
        "httponly": True,
        "samesite": "lax",
        "secure": own_url(request, "growth_launch").startswith("https://"),
    }


def _to_page(error: Optional[str] = None) -> RedirectResponse:
    return RedirectResponse(f"/?growth_error={error}#{PAGE}" if error else f"/#{PAGE}", 302)


@router.get("/launch", name="growth_launch")
async def launch(
    request: Request,
    iss: Annotated[str, Query(max_length=500)] = "",
    launch: Annotated[Optional[str], Query(max_length=2000)] = None,
):
    """Start a SMART launch. A health record system opens this with its address (iss) and a launch id."""
    # "mock" is short for the built-in server
    iss = own_ehr(request) if iss == "mock" else iss.rstrip("/")
    if iss != own_ehr(request) and not iss.startswith(smart.SANDBOX):
        return _to_page("iss_not_allowed")
    redirect_uri = own_url(request, "growth_callback")
    try:
        pending, authorize_url = await smart.begin(_http(request, iss), iss, launch, redirect_uri)
    except SmartError as error:
        return _to_page(error.code)

    sessions = request.app.state.growth_sessions
    sessions.pop(request.cookies.get(COOKIE))
    session_id = secrets.token_urlsafe(32)
    sessions[session_id] = {"pending": pending}
    response = RedirectResponse(authorize_url, 302)
    response.set_cookie(COOKIE, session_id, max_age=SESSION_SECONDS, **_cookie_options(request))
    return response


@router.get("/callback", name="growth_callback")
async def callback(request: Request, code: str = "", state: str = "", error: str = ""):
    """Where the health record system sends the browser back to."""
    session = _session(request)
    if not session or "pending" not in session:
        return _to_page("no_session")
    if state != session["pending"]["state"]:
        return _to_page("state_mismatch")
    pending = session.pop("pending")
    if error:
        return _to_page("access_denied" if error == "access_denied" else "launch_failed")
    try:
        session["access"] = await smart.finish(_http(request, pending["iss"]), pending, code)
    except SmartError as problem:
        return _to_page(problem.code)
    return _to_page()


@router.get("/session")
async def session_status(request: Request):
    access = (_session(request) or {}).get("access")
    if not access:
        return {"status": "signed_out"}
    seconds_left = access["expires"] - time.monotonic()
    if seconds_left <= 0:
        return {"status": "expired"}
    return {"status": "active", "seconds_left": min(seconds_left, SESSION_SECONDS)}


@router.post("/sign-out", status_code=204)
async def sign_out(request: Request, response: Response):
    request.app.state.growth_sessions.pop(request.cookies.get(COOKIE))
    response.delete_cookie(COOKIE, **_cookie_options(request))


@router.get("/chart")
async def chart(request: Request):
    """The signed-in patient's measurements, percentile curves and summaries."""
    access = (_session(request) or {}).get("access")
    if not access:
        raise HTTPException(401, "signed_out")
    if access["expires"] <= time.monotonic():
        raise HTTPException(401, "session_expired")
    http = _http(request, access["iss"])
    try:
        patient = await smart.read_patient(http, access)
        observations = await smart.read_observations(http, access, LOINC)
    except SmartError as error:
        status = {"session_expired": 401, "missing_scope": 403}.get(error.code, 502)
        raise HTTPException(status, error.code) from None

    sex = patient.get("gender")
    try:
        birth_date = date.fromisoformat(patient.get("birthDate") or "")
    except ValueError:
        birth_date = None
    if not birth_date or sex not in ("male", "female"):
        raise HTTPException(422, "incomplete_patient")
    name = (patient.get("name") or [{}])[0]
    return {
        "patient": {
            "name": " ".join([*name.get("given", []), name.get("family", "")]).strip() or "Unknown",
            "sex": sex,
            "birth_date": birth_date.isoformat(),
        },
        "records_read": len(observations),
        **growth_data(observations, birth_date, sex),
    }
