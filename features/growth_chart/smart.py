"""The SMART App Launch client: discovery, authorization, PKCE and the token exchange."""
import base64
import hashlib
import secrets
import time
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, quote, urlencode, urljoin, urlsplit

import httpx

SANDBOX = "https://launch.smarthealthit.org/v/r4/"  # The public SMART sandbox: synthetic patients only
SANDBOX_ISS = SANDBOX + "fhir"
SANDBOX_NO_OPTIONS = "e30"  # The sandbox wants launch options even without a launch. This is "{}".

PATIENT_SCOPE, OBSERVATION_SCOPE = "patient/Patient.read", "patient/Observation.read"
MAX_PAGES = 50
MAX_BYTES = 5_000_000  # Per answer


class SmartError(Exception):
    """A step that failed. The code picks the fixed message that the page shows."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def same_server(url: str, server: str) -> bool:
    a, b = urlsplit(url), urlsplit(server)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


class SmartClient:
    """Talks to one FHIR server. `transport` hands requests for our own server straight to this app."""

    def __init__(self, iss: str, transport: Optional[httpx.AsyncBaseTransport] = None):
        self.iss = iss
        self._transport = transport

    async def _call(self, method: str, url: str, **options: Any) -> httpx.Response:
        if not same_server(url, self.iss):  # A server can't send us, or our token, anywhere else
            raise SmartError("server_problem")
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=15) as http:
                async with http.stream(method, url, **options) as response:
                    body = b""
                    async for chunk in response.aiter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise SmartError("server_problem")
                    location = response.headers.get("location")
                    return httpx.Response(response.status_code, content=body,
                                          headers={"Location": location} if location else None)
        except httpx.HTTPError as e:
            raise SmartError("server_unreachable") from e

    @staticmethod
    def _json(response: httpx.Response) -> Dict[str, Any]:
        try:
            body = response.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            raise SmartError("server_problem")
        return body

    async def discover(self) -> Dict[str, str]:
        response = await self._call("GET", f"{self.iss}/.well-known/smart-configuration")
        if response.status_code != 200:
            raise SmartError("server_problem")
        found = self._json(response)
        endpoints = {key: found.get(key) for key in ("authorization_endpoint", "token_endpoint")}
        if not all(isinstance(url, str) and same_server(url, self.iss) for url in endpoints.values()):
            raise SmartError("server_problem")
        if "S256" not in found.get("code_challenge_methods_supported", ["S256"]):
            raise SmartError("server_problem")
        return endpoints

    async def authorize(self, address: str, session: str, state: str, redirect_uri: str) -> str:
        """
        Make the visitor's trip to the authorization server for them, and return the code it answers with.

        Only for our own server, which knows the session and has already let this visitor in.
        """
        response = await self._call("GET", address, headers={"Authorization": f"Bearer {session}"})
        back = urlsplit(response.headers.get("location", ""))
        answer = parse_qs(back.query)
        if back._replace(query="").geturl() != redirect_uri or answer.get("state") != [state] or "code" not in answer:
            raise SmartError("sign_in_failed")
        return answer["code"][0]

    async def exchange(self, pending: Dict[str, Any], code: str) -> Dict[str, Any]:
        """Swap the code for a token, and check that it's enough."""
        response = await self._call("POST", pending["token_endpoint"], headers={"Accept": "application/json"}, data={
            "grant_type": "authorization_code", "code": code, "redirect_uri": pending["redirect_uri"],
            "client_id": pending["client_id"], "code_verifier": pending["verifier"],
        })
        if response.status_code != 200:
            raise SmartError("sign_in_failed")
        token = self._json(response)
        if not token.get("access_token"):
            raise SmartError("sign_in_failed")
        granted = str(token.get("scope", "")).replace(".rs", ".read").split()
        if not {PATIENT_SCOPE, OBSERVATION_SCOPE} <= set(granted):
            raise SmartError("missing_scope")
        if not token.get("patient"):
            raise SmartError("no_patient")
        try:
            seconds = float(token.get("expires_in", 3600))
        except (TypeError, ValueError):
            raise SmartError("server_problem") from None
        return {
            "iss": self.iss,
            "patient": str(token["patient"]),
            "access_token": token["access_token"],
            "expires_at": time.time() + seconds,
        }

    async def get(self, url: str, access_token: str) -> Dict[str, Any]:
        response = await self._call("GET", url, headers={
            "Authorization": f"Bearer {access_token}", "Accept": "application/fhir+json"
        })
        if response.status_code == 401:
            raise SmartError("session_expired")
        if response.status_code == 403:
            raise SmartError("missing_scope")
        if response.status_code != 200:
            raise SmartError("server_problem")
        return self._json(response)

    async def patient(self, access: Dict[str, Any]) -> Dict[str, Any]:
        return await self.get(f"{self.iss}/Patient/{quote(access['patient'], safe='')}", access["access_token"])

    async def observations(self, access: Dict[str, Any], codes: List[str]) -> List[Dict[str, Any]]:
        """Every page of a patient's observations with these LOINC codes."""
        url: Optional[str] = f"{self.iss}/Observation?" + urlencode({
            "patient": access["patient"], "code": ",".join(f"http://loinc.org|{code}" for code in codes), "_count": 50
        })
        found: Dict[Any, Dict[str, Any]] = {}
        for _ in range(MAX_PAGES):
            bundle = await self.get(url, access["access_token"])
            for entry in bundle.get("entry") or []:
                resource = entry.get("resource") or {}
                if resource.get("resourceType") == "Observation":
                    found[resource.get("id") or len(found)] = resource
            following = next((link.get("url") for link in bundle.get("link") or []
                              if link.get("relation") == "next"), None)
            if not following:
                break
            url = urljoin(url, following)
        return list(found.values())


def start(iss: str, endpoints: Dict[str, str], client_id: str, redirect_uri: str, launch: Optional[str]) -> tuple:
    """Prepare a sign-in. Returns the address to send the visitor to, the state, and what to remember."""
    state, verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    query = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        # Who the patient is, their sex and birth date (which pick the curves), and their measurements
        "scope": f"{'launch' if launch else 'launch/patient'} {PATIENT_SCOPE} {OBSERVATION_SCOPE}",
        "state": state,
        "aud": iss,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if launch or iss.startswith(SANDBOX):
        query["launch"] = launch or SANDBOX_NO_OPTIONS
    pending = {"iss": iss, "verifier": verifier, "client_id": client_id, "redirect_uri": redirect_uri,
               "token_endpoint": endpoints["token_endpoint"]}
    return f"{endpoints['authorization_endpoint']}?{urlencode(query)}", state, pending
