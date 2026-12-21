"""The app's side of a SMART App Launch: discovery, sign-in with PKCE, and FHIR reads."""
import base64
import hashlib
import re
import secrets
import time
from typing import Optional
from urllib.parse import quote, urlencode

import httpx

CLIENT_ID = "carepath-growth-chart"
SANDBOX = "https://launch.smarthealthit.org/"
MAX_PAGES = 20


class SmartError(Exception):
    """Its code is shown to the page, which has the wording for it."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def challenge_for(verifier: str) -> str:
    """The PKCE S256 challenge."""
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


async def _send(http: httpx.AsyncClient, method: str, url: str, error: str, **options) -> httpx.Response:
    try:
        return await http.request(method, url, **options)
    except httpx.HTTPError:
        raise SmartError(error) from None


def _json(response: httpx.Response, error: str) -> dict:
    """The JSON object in an answer, or a SmartError if it isn't a good one."""
    try:
        body = response.raise_for_status().json()
    except (httpx.HTTPError, ValueError):
        raise SmartError(error) from None
    if not isinstance(body, dict):
        raise SmartError(error)
    return body


async def begin(http: httpx.AsyncClient, iss: str, launch: Optional[str], redirect_uri: str) -> tuple[dict, str]:
    """Start signing in to a FHIR server. Returns what to remember, and where to send the browser."""
    response = await _send(http, "GET", f"{iss}/.well-known/smart-configuration", "discovery_failed")
    config = _json(response, "discovery_failed")
    if not config.get("authorization_endpoint") or not config.get("token_endpoint"):
        raise SmartError("discovery_failed")

    pending = {
        "iss": iss,
        "token_endpoint": config["token_endpoint"],
        "redirect_uri": redirect_uri,
        "state": secrets.token_urlsafe(24),
        "verifier": secrets.token_urlsafe(48),
    }
    query = {
        "response_type": "code",
        "client_id": CLIENT_ID,
        "redirect_uri": redirect_uri,
        # The patient chosen by the health record system or its picker, their name, birth date and sex, and
        # their measurements
        "scope": f"{'launch' if launch else 'launch/patient'} patient/Patient.read patient/Observation.read",
        "state": pending["state"],
        "aud": iss,
        "code_challenge": challenge_for(pending["verifier"]),
        "code_challenge_method": "S256",
    }
    if launch:
        query["launch"] = launch
    elif iss.startswith(SANDBOX):
        query["launch"] = "e30"  # The sandbox wants its options even when there are none: {} in base64
    return pending, f"{config['authorization_endpoint']}?{urlencode(query)}"


async def finish(http: httpx.AsyncClient, pending: dict, code: str) -> dict:
    """Exchange the code for an access token. Returns what's needed to read the patient's data."""
    response = await _send(http, "POST", pending["token_endpoint"], "token_failed", data={
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": pending["redirect_uri"],
        "client_id": CLIENT_ID,
        "code_verifier": pending["verifier"],
    })
    body = _json(response, "token_failed")
    if not body.get("access_token"):
        raise SmartError("token_failed")
    if not re.search(r"patient/(Observation|\*)\.(read|r|\*)", body.get("scope") or ""):
        raise SmartError("missing_scope")
    if not body.get("patient"):
        raise SmartError("no_patient")
    return {
        "iss": pending["iss"],
        "patient": str(body["patient"]),
        "access_token": body["access_token"],
        "expires": time.monotonic() + float(body.get("expires_in") or 3600),
    }


async def _fhir_get(http: httpx.AsyncClient, access: dict, url: str) -> dict:
    headers = {"Authorization": f"Bearer {access['access_token']}", "Accept": "application/fhir+json"}
    response = await _send(http, "GET", url, "fhir_failed", headers=headers)
    if response.status_code == 401:
        raise SmartError("session_expired")
    if response.status_code == 403:
        raise SmartError("missing_scope")
    return _json(response, "fhir_failed")


def _server(url: str) -> tuple:
    parsed = httpx.URL(url)
    return parsed.scheme, parsed.host, parsed.port


async def read_patient(http: httpx.AsyncClient, access: dict) -> dict:
    return await _fhir_get(http, access, f"{access['iss']}/Patient/{quote(access['patient'], safe='')}")


async def read_observations(http: httpx.AsyncClient, access: dict, loinc_codes) -> list[dict]:
    query = urlencode({
        "patient": access["patient"],
        "category": "vital-signs",
        "code": ",".join(f"http://loinc.org|{code}" for code in loinc_codes),
        "_count": 50,
    })
    url: Optional[str] = f"{access['iss']}/Observation?{query}"
    observations = []
    for _ in range(MAX_PAGES):
        bundle = await _fhir_get(http, access, url)
        observations += [entry["resource"] for entry in bundle.get("entry", []) if "resource" in entry]
        url = next((link.get("url") for link in bundle.get("link", []) if link.get("relation") == "next"), None)
        # Never send the token to another server
        if not url or _server(url) != _server(access["iss"]):
            break
    return observations
