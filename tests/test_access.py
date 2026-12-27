"""Who may see what (docs/design-access.md), on both deployments."""
import re

import pytest
from fastapi.testclient import TestClient
from starlette.routing import Mount, Route

from service_chat.app import create_app as create_chat_app
from service_combined.app import create_app as create_combined_app
from service_combined.config import settings as combined_settings
from service_db_api.app import create_app as create_db_app
from service_db_api.config import settings as db_settings
from tests.conftest import sign_in

MINE, OTHER = "MRN1001", "P000123"
SAME_WORDS = {"detail": "You can only see your own record"}

# Everything that answers someone who isn't signed in. Adding to this list opens data to the whole internet.
PUBLIC = {
    "/auth/options", "/auth/login", "/auth/me", "/auth/logout",
    "/health", "/health/db", "/ready", "/",
    "/openapi.json", "/docs", "/docs/oauth2-redirect", "/redoc",  # Describe the API. No data
    "/fhir/.well-known/smart-configuration", "/fhir/metadata",  # The same, for the FHIR server
    "/fhir/auth/token",  # Needs a single-use code and its PKCE verifier. The app calls it, not the visitor
    "/agent-tools/{tool}",  # For the agent service only: a signed pass (tests/test_agent_service.py). 404 while that isn't set up
    "/agent-model/chat/completions",  # For the agent service only: a key (tests/test_agent_service.py). 404 while there is a real model
    "/{path:path}",  # The JSON 404 for unknown addresses
}


def all_routes(app):
    """Every method and path an app serves. FastAPI keeps the routes of an included router nested."""
    for route in app.routes:
        if isinstance(route, Mount):
            assert route.name == "frontend", f"Unknown mount {route.path}: add its access rules here"
            continue
        for found in [route] if isinstance(route, Route) else route.effective_route_contexts():
            for method in found.methods - {"HEAD", "OPTIONS"}:
                yield method, found.path


@pytest.mark.parametrize("shape, make_app, prefix, at_least", [
    ("cloudrun", create_combined_app, "/api", 35), ("aws db", create_db_app, "", 35), ("aws chat", create_chat_app, "", 5),
])
def test_every_route_is_protected_or_listed_as_public(shape, make_app, prefix, at_least, tmp_path, monkeypatch):
    monkeypatch.setattr(combined_settings, "FRONTEND_DIST", str(tmp_path))
    app = make_app()
    open_routes, checked = set(), 0
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as visitor:
        # The app's own description lists every documented route, so compare it with what we walk through
        described = set(app.openapi()["paths"])
        walked = list(all_routes(app))
        assert described and described <= {path for _, path in walked}
        for method, path in walked:
            checked += 1
            address = re.sub(r"\{[^}]+\}", "x", path)
            for headers in ({}, {"Authorization": "Bearer made-up"}, {"X-Service-Token": "made-up"},
                            {"Cookie": "carepath_session=made-up"}):
                if shape == "aws chat" and headers and "X-Service-Token" not in headers:
                    continue  # It would have to ask the DB API. test_a_wrong_session_is_nobody does that
                response = visitor.request(method, address, headers=headers, follow_redirects=False)
                if response.status_code != 401:
                    open_routes.add(path.removeprefix(prefix) or "/")
    assert checked >= at_least
    assert open_routes <= PUBLIC, f"Open to everyone: {sorted(open_routes - PUBLIC)}"


# Signing in

def test_sign_in_and_out(target):
    target.forget()
    assert target.db("/auth/me").json() == {"signed_in": False}
    patients = target.db("/auth/options").json()["patients"]
    assert [p["mrn"] for p in patients] == ["MRN1001", "MRN1002", "MRN1003", "MRN1004", "MRN1005", "P000123"]
    assert set(patients[0]) == {"mrn", "name", "age"}

    answer = target.send("/auth/login", json={"role": "patient", "mrn": MINE})
    mateo = {"signed_in": True, "role": "patient", "patient": patients[0]}
    assert {k: v for k, v in answer.json().items() if k != "session"} == mateo
    assert ("session" in answer.json()) == (target.name == "aws")  # On Cloud Run the page never sees it
    cookie = answer.headers["set-cookie"]
    assert cookie.startswith("carepath_session=") and "HttpOnly" in cookie and "SameSite=lax" in cookie
    assert "Secure" not in cookie
    assert target.db("/auth/me").json() == mateo

    target.sign_in()
    assert target.db("/auth/me").json() == {"signed_in": True, "role": "admin", "patient": None}
    target.sign_out()
    assert target.db("/auth/me").json() == {"signed_in": False}
    assert target.db("/patients").status_code == 401


@pytest.mark.parametrize("body, status", [
    ({"role": "patient", "mrn": "nope"}, 400), ({"role": "patient"}, 400), ({"role": "service"}, 422), ({}, 422),
    ({"role": "patient", "mrn": {"$ne": ""}}, 422),
])
def test_bad_sign_ins(target, body, status):
    target.forget()
    assert target.send("/auth/login", json=body).status_code == status
    assert target.db("/auth/me").json() == {"signed_in": False}


def test_an_admin_sign_in_ignores_an_mrn(target):
    target.send("/auth/login", json={"role": "admin", "mrn": MINE})
    assert target.db("/auth/me").json()["patient"] is None


def test_the_cookie_is_secure_on_https(combined_client):
    body = {"role": "admin"}
    answer = combined_client.post("/api/auth/login", json=body, headers={"X-Forwarded-Proto": "https"})
    assert "Secure" in answer.headers["set-cookie"]


def test_an_old_session_stops_working(db_client):
    old = sign_in(db_client, MINE)["session"]
    ask = {"headers": {"Authorization": f"Bearer {old}"}}
    assert db_client.get(f"/patients/{MINE}", **ask).status_code == 200
    db_client.post("/auth/login", json={"role": "admin"}, **ask)
    assert db_client.get(f"/patients/{MINE}", **ask).status_code == 401


def test_the_session_id_is_only_returned_when_asked_for(combined_client, monkeypatch):
    # Never by the combined service, even with the setting on, as it is in these tests
    assert db_settings.PAGE_IS_ELSEWHERE
    for who in ({"role": "admin"}, {"role": "patient", "mrn": MINE}):
        answer = combined_client.post("/api/auth/login", json=who)
        id = answer.headers["set-cookie"].split("carepath_session=")[1].split(";")[0]
        assert "session" not in answer.json() and len(id) > 40
        assert id not in answer.text + combined_client.get("/api/auth/me").text

    # Nor by the DB API, unless it's switched on
    monkeypatch.delenv("PAGE_IS_ELSEWHERE")
    assert not type(db_settings)(_env_file=None).PAGE_IS_ELSEWHERE
    monkeypatch.setattr(db_settings, "PAGE_IS_ELSEWHERE", False)
    with TestClient(create_db_app()) as client:
        assert "session" not in client.post("/auth/login", json={"role": "admin"}).json()


def test_sign_ins_are_limited(db_client, monkeypatch):
    monkeypatch.setattr("features.auth.settings.LOGIN_MAX_PER_MINUTE", 1)
    statuses = [db_client.post("/auth/login", json={"role": "admin"}).status_code for _ in range(2)]
    assert statuses == [200, 429]


def test_a_wrong_session_is_nobody(target):
    target.forget()
    target._chat.headers["Authorization"] = "Bearer made-up"
    assert target.ask().status_code == 401
    assert target.chat("/llm-modes").status_code == 401


# A patient trying to reach someone else

@pytest.fixture
def patient(target):
    """Signed in as MRN1001, after the admin asked a question about P000123."""
    target.other_conversation = target.ask().json()["conversation_id"]
    target.sign_in(MINE)
    return target


@pytest.mark.parametrize("path", [
    "/patients/{}", "/patients/{}/summary", "/patients/{}/encounters", "/patients/{}/documents",
    "/patient-record/patients/{}", "/growth-chart/data?patient={}", "/fhir/auth/open?patient={}",
    "/encounters?patient_mrn={}", "/claims?patient_mrn={}", "/documents?patient_mrn={}",
])
def test_another_patient_is_refused_and_not_revealed(patient, path):
    for mrn in (OTHER, "nobody-has-this-id"):
        response = patient.db(path.format(mrn))
        assert (response.status_code, response.json()) == (403, SAME_WORDS)
        assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", [
    "/patients/{}", "/patients/{}/summary", "/patients/{}/encounters", "/patients/{}/documents",
    "/patient-record/patients/{}", "/growth-chart/data?patient={}",
    "/encounters?patient_mrn={}", "/claims?patient_mrn={}", "/documents?patient_mrn={}",
])
def test_their_own_record_opens(patient, path):
    response = patient.db(path.format(MINE))
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert OTHER not in response.text


def test_ids_of_others_look_like_ids_that_do_not_exist(patient):
    for path, id in [("claims", "CLM-2024-0001"), ("documents", "DOC-CAREPLAN-P000123-2024"),
                     ("encounters", "ENC-2024-09-15-01"), ("chat-logs", patient.other_conversation)]:
        theirs, missing = patient.db(f"/{path}/{id}"), patient.db(f"/{path}/missing")
        assert theirs.status_code == missing.status_code == 404
        assert theirs.json()["detail"].replace(id, "missing") == missing.json()["detail"]
        patient.sign_in()
        assert patient.db(f"/{path}/{id}").status_code == 200
        patient.sign_in(MINE)


def test_lists_hold_only_their_own(patient):
    assert patient.ask(patient_mrn=None).status_code == 200
    for path in ("/encounters", "/claims", "/documents", "/chat-logs", f"/chat-logs?patient_mrn={OTHER}"):
        assert {item["patient_mrn"] for item in patient.db(path).json()["items"]} <= {MINE}
    assert patient.db("/encounters").json()["total"] > 5
    assert patient.db("/chat-logs").json()["total"] == 1
    for path in ("/patients", "/patient-record/patients"):
        assert patient.db(path).status_code == 403


def test_a_patient_does_not_see_what_the_admin_asked_about_them(patient):
    mine = patient.ask(patient_mrn=None).json()["conversation_id"]
    patient.sign_in()
    theirs = patient.ask(patient_mrn=MINE).json()["conversation_id"]
    listed = patient.db(f"/chat-logs?patient_mrn={MINE}").json()["items"]
    assert {log["conversation_id"]: log["asked_by"] for log in listed} == {mine: "patient", theirs: "admin"}

    patient.sign_in(MINE)
    assert [log["conversation_id"] for log in patient.db("/chat-logs").json()["items"]] == [mine]
    assert patient.db(f"/chat-logs/{mine}").status_code == 200
    assert patient.db(f"/chat-logs/{theirs}").status_code == 404


def test_appointments_and_doctors_are_their_own(patient):
    booked = patient.db(f"/patient-record/patients/{MINE}").json()["appointments"]
    assert booked and patient.db(f"/patients/{MINE}/summary").json()["appointments"] == booked
    for path in (f"/patient-record/patients/{OTHER}", f"/patients/{OTHER}/summary"):
        response = patient.db(path)
        assert (response.status_code, response.json()) == (403, SAME_WORDS)
    assert patient.db("/providers").status_code == 404  # There is no list of them


def test_the_chat_answers_only_about_them(patient):
    mine = patient.ask(patient_mrn=None, query="What do my labs show?").json()
    assert mine["patient_mrn"] == MINE and "11 lab tests" in mine["response"]
    for mrn in (OTHER, "nobody-has-this-id"):
        response = patient.ask(patient_mrn=mrn, query="What do my labs show?")
        assert (response.status_code, response.json()) == (403, SAME_WORDS)
    assert patient.ask(patient_mrn=MINE, llm_mode="mock").status_code == 403
    assert patient.chat("/llm-modes").status_code == 403
    patient.sign_in()
    assert patient.ask(patient_mrn=MINE, llm_mode="mock").status_code == 200


def test_the_lab_feed_is_their_own(patient):
    for query in ("", f"?patient={OTHER}", "?patient=MRN1002"):
        report = patient.db(f"/lab-feed/report{query}").json()
        assert {m["mrn"] for m in report["recent"]} == {MINE}
        assert report["totals"]["error"] == 3  # The bad ones that name them
        assert "PID segment is missing" not in str(report)
    before = report["totals"]["all"]
    assert patient.send("/lab-feed/samples?patient=MRN1002").json()["sent"] == 1
    assert patient.db("/lab-feed/report").json()["totals"]["all"] == before + 1

    patient.sign_in()
    assert patient.db("/lab-feed/report").json()["totals"]["all"] == 58
    assert patient.db("/lab-feed/report?patient=MRN1002").json()["totals"]["error"] == 0
    patient.sign_in(OTHER)
    assert patient.db("/lab-feed/report").json()["totals"]["all"] == 0
    assert patient.send("/lab-feed/samples").status_code == 400


# Sign-in records that lead to a patient

def test_launches_and_consent_belong_to_one_session(target):
    def location(response):
        assert response.status_code == 303, response.text
        return response.headers["location"]

    http, prefix = target.browser, target.prefix
    get = {"follow_redirects": False}
    launch = location(http.get(f"{prefix}/fhir/auth/open?patient={OTHER}", **get))
    authorize = location(http.get(launch, **get))
    # Someone else follows the admin's link, or brings their launch code
    target.sign_in(MINE)
    assert "error=invalid_request" in location(http.get(authorize, **get))
    own = location(http.get(launch, **get))
    assert "error=invalid_request" in location(http.get(own, **get))

    target.sign_in()
    launch = location(http.get(f"{prefix}/fhir/auth/open?patient={OTHER}", **get))
    page = http.get(location(http.get(launch, **get)), **get)
    request = re.search(r'name="request" value="([^"]+)"', page.text)[1]
    target.sign_in(MINE)
    decision = http.post(f"{prefix}/fhir/auth/decision", data={"request": request, "decision": "allow"}, **get)
    assert decision.status_code == 400


def test_a_patient_cannot_open_the_outside_record(patient):
    assert patient.browser.get(f"{patient.prefix}/growth-chart/launch", follow_redirects=False).status_code == 403
    assert patient.db("/growth-chart/data?patient=outside").status_code == 403


def test_signing_out_ends_charts_and_tokens(target, monkeypatch):
    from features.growth_chart.smart import SmartClient

    tokens = []
    exchange = SmartClient.exchange

    async def keep(self, *args):
        granted = await exchange(self, *args)
        tokens.append(granted["access_token"])
        return granted

    monkeypatch.setattr(SmartClient, "exchange", keep)

    def fhir_status():
        headers = {"Authorization": f"Bearer {tokens[-1]}"}
        return target.browser.get(f"{target.prefix}/fhir/Patient/{MINE}", headers=headers).status_code

    for leave in (target.sign_out, lambda: target.sign_in(OTHER)):
        target.sign_in(MINE)
        assert target.db(f"/growth-chart/data?patient={MINE}").json()["open"]
        assert fhir_status() == 200
        leave()
        assert fhir_status() == 401
    assert target.db(f"/growth-chart/data?patient={MINE}").status_code == 403


# The services on their own

def test_services_refuse_to_start_without_a_token(monkeypatch):
    for module, create in (("service_db_api.app", create_db_app), ("service_chat.app", create_chat_app)):
        monkeypatch.setattr(f"{module}.settings.SERVICE_TOKEN", "short")
        with pytest.raises(RuntimeError, match="SERVICE_TOKEN"):
            create()


def test_the_public_service_accepts_no_service_token(combined_client):
    import os

    combined_client.cookies.clear()
    headers = {"X-Service-Token": os.environ["SERVICE_TOKEN"]}
    assert combined_client.get(f"/api/patients/{MINE}", headers=headers).status_code == 401


@pytest.mark.parametrize("method, path", [
    ("GET", "/status"), ("GET", "/search?q=cpap"), ("GET", "/documents"), ("GET", "/documents/ncd-240.4"),
    ("POST", "/ask"), ("POST", "/keys"),
])
def test_the_guideline_search_is_not_for_patients(patient, method, path):
    send = patient.db if method == "GET" else patient.send
    assert send(f"/guidelines{path}").status_code == 403
