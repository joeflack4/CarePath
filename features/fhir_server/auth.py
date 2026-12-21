"""A small SMART App Launch authorization server for CarePath's own record.

It does the parts that protect data: launch context, the visitor's choice of scopes, PKCE, single-use codes and
short-lived tokens for one patient. Launches, consent and tokens belong to the CarePath session they started in. They need
a user who may see that patient, and end with the session.
"""
import base64
import hashlib
import hmac
import html
import re
from typing import Dict, Optional
from urllib.parse import parse_qs, urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from carepath_common.access import User, check_patient, require_user, session_id
from features.addresses import feature_url
from features.auth.sessions import Sessions
from features.patient_record.record import PatientRecord
from features.patient_record.resources import patient_name
from service_db_api.db.base import DataStore, get_store
from service_db_api.db.expiring import ExpiringRecords

router = APIRouter()

GROWTH_CLIENT = "carepath-growth-chart"
PATIENT_SCOPE, OBSERVATION_SCOPE = "patient/Patient.read", "patient/Observation.read"
SCOPES = {
    PATIENT_SCOPE: "Name, sex and birth date",
    OBSERVATION_SCOPE: "Measurements and results, such as height, weight and BMI",
}
TOKEN_SECONDS = 3600
SHORT_TOKEN_SECONDS = 5  # Offered so that people can see what an expired session looks like
MAX_FORM_BYTES = 10_000
NO_STORE = {"Cache-Control": "no-store"}
PAGE_HEADERS = {**NO_STORE, "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                "form-action 'self'; frame-ancestors 'none'", "X-Frame-Options": "DENY"}


class AuthRecords:
    """What the server remembers between steps. Each kind expires and is capped."""

    def __init__(self, store: DataStore = Depends(get_store)):
        self.launches = ExpiringRecords(store, "smart_launches", ttl=300)
        self.requests = ExpiringRecords(store, "smart_requests", ttl=600)
        self.codes = ExpiringRecords(store, "smart_codes", ttl=60)
        self.tokens = ExpiringRecords(store, "smart_tokens", ttl=TOKEN_SECONDS)


async def read_form(request: Request) -> Optional[Dict[str, str]]:
    """The fields of a posted form, or None if it's too large."""
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_FORM_BYTES:
            return None
    return {key: values[0] for key, values in parse_qs(body.decode("utf-8", errors="replace")).items()}


@router.get("/.well-known/smart-configuration")
async def configuration(request: Request):
    base = feature_url(request, "fhir")
    if not base:
        return JSONResponse({"error": "APP_URL is not set"}, 503)
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/auth/authorize",
        "token_endpoint": f"{base}/auth/token",
        "grant_types_supported": ["authorization_code"],
        "response_types_supported": ["code"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": ["launch", *SCOPES],
        "capabilities": ["launch-ehr", "client-public", "context-ehr-patient", "permission-patient"],
    }


async def new_launch(records: AuthRecords, session: str, patient: str, let_in: bool) -> str:
    """
    A launch code, which only this session can use. The caller has checked that the user may see the patient.

    `let_in` skips the consent page: the visitor signed in to CarePath, which opens its own chart for them.
    """
    return await records.launches.add({"patient": patient, "session": Sessions.key(session), "let_in": let_in})


@router.get("/auth/open")
async def open_growth_chart(
    request: Request, patient: str, user: User = Depends(require_user), store: DataStore = Depends(get_store),
    records: AuthRecords = Depends(),
):
    """CarePath as the health record: open the growth chart for a patient (a SMART EHR launch), with the consent page."""
    check_patient(user, patient)
    base = feature_url(request, "fhir")
    if not base:
        return _message("This copy of the app doesn't know its own address, so it can't open apps. "
                        "Set APP_URL to fix that.", 503)
    if not await PatientRecord(store).patient(patient):
        return _message("There is no such patient.", 404)
    launch = await new_launch(records, session_id(request), patient, let_in=False)
    return RedirectResponse(
        f"{feature_url(request, 'growth-chart')}/launch?" + urlencode({"iss": base, "launch": launch, "from": patient}),
        303, headers=NO_STORE,
    )


@router.get("/auth/authorize")
async def authorize(
    request: Request, user: User = Depends(require_user), store: DataStore = Depends(get_store),
    records: AuthRecords = Depends(),
):
    """Check an app's request, then ask the visitor, unless CarePath has already let them in."""
    query = request.query_params
    base = feature_url(request, "fhir")
    callback = f"{feature_url(request, 'growth-chart')}/callback"
    # Until the app and its address are known to be right, answer here and never redirect
    if not base or query.get("client_id") != GROWTH_CLIENT or query.get("redirect_uri") != callback:
        return _message("Unknown app or return address.", 400)

    def refuse(error: str, description: str) -> Response:
        return _back(callback, error=error, error_description=description, state=query.get("state", ""))

    if query.get("response_type") != "code":
        return refuse("unsupported_response_type", "Only response_type=code is supported")
    if not query.get("state"):
        return refuse("invalid_request", "state is required")
    if query.get("code_challenge_method") != "S256" or not re.fullmatch(
        r"[A-Za-z0-9_-]{43}", query.get("code_challenge", "")
    ):
        return refuse("invalid_request", "PKCE with S256 is required")
    if query.get("aud") != base:
        return refuse("invalid_request", "aud must be this FHIR server")
    asked = [scope for scope in SCOPES if scope in query.get("scope", "").split()]
    if not asked:
        return refuse("invalid_scope", "No scope that this server offers")
    launch = await records.launches.take(query.get("launch", ""))
    if not launch or launch["session"] != Sessions.key(session_id(request)) or not user.may_see(launch["patient"]):
        return refuse("invalid_request", "The launch has expired. Open the chart from the patient page again")

    details = {
        "patient": launch["patient"], "session": launch["session"], "scopes": asked,
        "challenge": query["code_challenge"], "redirect_uri": callback,
    }
    if launch["let_in"]:
        return _back(callback, code=await records.codes.add({**details, "seconds": TOKEN_SECONDS}), state=query["state"])
    pending = await records.requests.add({**details, "state": query["state"]})
    patient = await PatientRecord(store).patient(launch["patient"])
    return HTMLResponse(_consent_page(patient_name(patient or {}), asked, pending), headers=PAGE_HEADERS)


@router.post("/auth/decision")
async def decide(request: Request, user: User = Depends(require_user), records: AuthRecords = Depends()):
    """The visitor's answer on the consent page."""
    form = await read_form(request) or {}
    pending = await records.requests.take(form.get("request", ""))
    if not pending or pending["session"] != Sessions.key(session_id(request)) or not user.may_see(pending["patient"]):
        return _message("This request has expired. Open the chart from the patient page again.", 400)
    if form.get("decision") != "allow":
        return _back(pending["redirect_uri"], error="access_denied", error_description="The visitor said no",
                     state=pending["state"])
    code = await records.codes.add({
        "patient": pending["patient"],
        "session": pending["session"],
        "scopes": [scope for scope in pending["scopes"] if form.get(scope) == "yes"],
        "challenge": pending["challenge"],
        "redirect_uri": pending["redirect_uri"],
        "seconds": SHORT_TOKEN_SECONDS if form.get("short") == "yes" else TOKEN_SECONDS,
    })
    return _back(pending["redirect_uri"], code=code, state=pending["state"])


@router.post("/auth/token")
async def token(request: Request, records: AuthRecords = Depends()):
    """Exchange a code, once, for an access token. The app calls this, not the visitor, so the code is what counts."""
    form = await read_form(request) or {}

    def refuse(error: str, description: str) -> Response:
        return JSONResponse({"error": error, "error_description": description}, 400, headers=NO_STORE)

    if form.get("grant_type") != "authorization_code":
        return refuse("unsupported_grant_type", "Only authorization_code is supported")
    grant = await records.codes.take(form.get("code", ""))  # A second try with the same code finds nothing
    if not grant or form.get("redirect_uri") != grant["redirect_uri"] or form.get("client_id") != GROWTH_CLIENT:
        return refuse("invalid_grant", "The code is wrong, used or expired")
    digest = hashlib.sha256(form.get("code_verifier", "").encode()).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
    if not hmac.compare_digest(challenge, grant["challenge"]):
        return refuse("invalid_grant", "PKCE verification failed")

    access = {"patient": grant["patient"], "scopes": grant["scopes"], "session": grant["session"]}
    return JSONResponse({
        "access_token": await records.tokens.add(access, ttl=grant["seconds"]),
        "token_type": "Bearer",
        "expires_in": grant["seconds"],
        "scope": " ".join(grant["scopes"]),
        "patient": grant["patient"],
    }, headers=NO_STORE)


def _back(callback: str, **params: str) -> RedirectResponse:
    return RedirectResponse(f"{callback}?{urlencode(params)}", 303, headers=NO_STORE)


_STYLE = """
*{box-sizing:border-box}
body{margin:0;min-height:100vh;display:grid;place-items:center;padding:24px;background:#f9fafb;color:#111827;
font:16px/1.5 ui-sans-serif,system-ui,sans-serif}
main{width:100%;max-width:460px;background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:28px}
.from{margin:0 0 4px;color:#4b5563;font-size:14px}h1{font-size:22px;line-height:1.3;margin:0 0 12px}p{margin:0 0 16px}
fieldset{border:0;margin:0 0 8px;padding:0}legend{font-weight:600;padding:0;margin-bottom:8px}
label{display:flex;gap:10px;padding:8px 0;align-items:flex-start}input{width:18px;height:18px;margin:3px 0 0;flex:none}
code{display:block;font-size:13px;color:#4b5563}.short{border-top:1px solid #e5e7eb;margin-top:8px;padding-top:16px}
.row{display:flex;gap:12px;margin:20px 0 0}
button{flex:1;padding:10px 16px;font:inherit;font-weight:600;border-radius:8px;border:1px solid #d1d5db;background:#fff;
color:#111827;cursor:pointer}button.allow{background:#2563eb;border-color:#2563eb;color:#fff}
button:focus-visible,input:focus-visible,a:focus-visible{outline:3px solid #93c5fd;outline-offset:2px}
.note{font-size:14px;color:#4b5563;margin:20px 0 0}
"""


def _page(title: str, content: str) -> str:
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{title} - AI Powered Health Record App</title>'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,">'
            f"<style>{_STYLE}</style></head><body><main>{content}</main></body></html>")


def _message(text: str, status: int) -> HTMLResponse:
    return HTMLResponse(_page("Can't open the chart", f"<h1>Can't open the chart</h1><p>{html.escape(text)}</p>"),
                        status, headers=PAGE_HEADERS)


def _consent_page(name: str, scopes: list, pending: str) -> str:
    choices = "".join(
        f'<label><input type="checkbox" name="{scope}" value="yes" checked>'
        f"<span>{SCOPES[scope]}<code>{scope}</code></span></label>" for scope in scopes
    )
    return _page("Allow access", f"""
<p class="from">AI Powered Health Record App</p>
<h1>Let Growth chart read {html.escape(name)}'s record?</h1>
<form method="post" action="decision">
<input type="hidden" name="request" value="{pending}">
<fieldset><legend>It will be able to see</legend>{choices}</fieldset>
<label class="short"><input type="checkbox" name="short" value="yes">
<span>End access after {SHORT_TOKEN_SECONDS} seconds, to see what an expired session looks like</span></label>
<div class="row"><button name="decision" value="deny">Don't allow</button>
<button class="allow" name="decision" value="allow">Allow</button></div>
</form>
<p class="note">Growth chart can't change anything. Access ends after an hour, or when you sign out.
All patients here are synthetic.</p>""")
