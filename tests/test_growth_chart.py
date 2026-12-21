"""Growth maths, reading FHIR measurements, and the SMART sign-in around them."""
import csv
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

import features.growth_chart as growth_chart
from features.growth_chart.growth import (
    MEASURES, Z_SCORES, band, lms_at, parent_summary, percentile, read_growth, value_at,
)
from features.growth_chart.smart import SANDBOX_ISS, SmartClient, SmartError

CDC = Path(growth_chart.__file__).parent / "cdc"
ALL = {"patient/Patient.read": "yes", "patient/Observation.read": "yes"}


# Maths

@pytest.mark.parametrize("measure", MEASURES)
def test_matches_every_percentile_the_cdc_published(measure):
    checked = {"1": 0, "2": 0}
    with open(CDC / MEASURES[measure], newline="") as file:
        for row in csv.DictReader(file):
            if row["Sex"] == "Sex" or not 24 <= float(row["Agemos"]) <= 240:
                continue
            sex, age = {"1": "male", "2": "female"}[row["Sex"]], float(row["Agemos"]) / 12
            for p, z in Z_SCORES.items():
                if f"P{p}" in row:
                    published = float(row[f"P{p}"])
                    assert value_at(z, lms_at(measure, sex, age)) == pytest.approx(published, abs=5e-4)
                    assert percentile(measure, sex, age, published) == pytest.approx(p, abs=0.01)
                    checked[row["Sex"]] += 1
    assert min(checked.values()) > 1900


def test_ages_outside_the_charts_are_refused():
    between = lms_at("height", "male", 10 + 1 / 24).m
    assert lms_at("height", "male", 10).m < between < lms_at("height", "male", 10 + 1 / 12).m
    for age in (1.99, 20.01):
        with pytest.raises(ValueError):
            lms_at("height", "male", age)


def reading(code, value, unit, when="2020-01-01", status="final"):
    return {
        "resourceType": "Observation", "status": status, "effectiveDateTime": when,
        "code": {"coding": [{"system": "http://loinc.org", "code": code}]},
        "valueQuantity": None if value is None else {"value": value, "code": unit},
    }


def test_converts_units_and_skips_bad_records():
    growth = read_growth([
        reading("8302-2", 45, "[in_i]"),
        reading("29463-7", 44, "[lb_av]", "2020-01-01T09:00:00-05:00"),
        reading("29463-7", 20000, "g", "2020-02-01"),
        reading("8302-2", 80, "cm", "2015-06-01"),  # Under 2: listed without a percentile
        reading("8867-4", 80, "/min"),  # Not a growth measurement
        reading("8302-2", 999, "cm"),
        reading("8302-2", 5, "furlong"),
        reading("8302-2", None, "cm"),
        reading("8302-2", 110, "cm", "2020"),
        reading("29463-7", 20, "kg", status="entered-in-error"),
    ], "2014-01-01", "female")
    assert [(r["value"], r["percentile"] is None) for r in growth["series"]["height"]] == [(80, True), (114.3, False)]
    assert [r["value"] for r in growth["series"]["weight"]] == [19.96, 20]
    assert {s["reason"]: s["count"] for s in growth["skipped"]} == {
        "Height is not plausible": 1, "unknown unit": 1, "missing value or date": 2, "marked entered-in-error": 1
    }


def test_parent_wording_is_fixed():
    assert [band(p)[0] for p in (2.9, 3, 90, 97)] == [
        "Below the 3rd percentile", "Typical range", "Above the typical range", "Above the 97th percentile"
    ]
    summary = parent_summary("bmi", [{"date": "2024-01-02", "percentile": 52.7}])
    assert summary["text"] == ("BMI on Jan 2, 2024: about the 52nd percentile. "
                               "This is within the range seen in most children of the same age and sex.")
    assert parent_summary("bmi", [{"date": "2024-01-02", "percentile": None}]) is None


# SMART sign-in, against CarePath's own server

class Visitor:
    """A browser that keeps cookies, talking to one deployment shape."""

    def __init__(self, target):
        self.http = target.browser
        self.path = target.prefix

    def get(self, path, **options):
        return self.http.get(self.path + path, follow_redirects=False, **options)

    def follow(self, response):
        assert response.status_code == 303, response.text
        return self.http.get(response.headers["location"], follow_redirects=False)

    def authorize_address(self, mrn="MRN1001"):
        """Up to the point where the app sends the visitor to the authorization server."""
        launched = self.follow(self.get(f"/fhir/auth/open?patient={mrn}"))
        return launched.headers["location"]

    def decide(self, address, **form):
        page = self.http.get(address)
        assert page.status_code == 200, page.text
        request = re.search(r'name="request" value="([^"]+)"', page.text)[1]
        return self.http.post(f"{self.path}/fhir/auth/decision", data={"request": request, "decision": "allow", **form},
                              follow_redirects=False)

    def open_chart(self, mrn="MRN1001", **form):
        """The whole launch. Returns the code the page gets back."""
        return self.result(self.follow(self.decide(self.authorize_address(mrn), **(form or ALL))))

    @staticmethod
    def result(response):
        return response.headers["location"].split("growth=")[1]

    def chart(self, mrn="MRN1001"):
        return self.get(f"/growth-chart/data?patient={mrn}").json()


@pytest.fixture
def visitor(target):
    return Visitor(target)


def test_the_chart_connects_by_itself(visitor):
    chart = visitor.chart()
    assert chart["open"] and chart["patient"]["name"] == "Mateo Rivera"
    assert chart["read"] > 20  # More than one page of our server
    assert {m["id"]: len(m["curves"]) for m in chart["measures"]} == {"height": 7, "weight": 7, "bmi": 7}
    assert "[in_i]" in [r["converted_from"] for r in chart["measures"][0]["readings"]]
    assert len(chart["skipped"]) == 3
    assert "access_token" not in str(chart)
    assert visitor.chart("MRN1002")["patient"]["name"] == "Chidi Okafor"
    assert visitor.get("/growth-chart/data?patient=nope").status_code == 404


def test_the_chart_connects_without_a_known_public_address(visitor):
    """As on AWS, where APP_URL isn't set and the page sends the session itself."""
    assert visitor.get("/growth-chart/data?patient=MRN1001", headers={"Host": "api.example"}).json()["open"]


def test_connecting_by_itself_is_a_whole_smart_launch(visitor, monkeypatch):
    calls = []
    call = SmartClient._call

    async def watch(self, method, url, **options):
        calls.append((method, urlsplit(url).path.split("/fhir/")[1], dict(parse_qs(urlsplit(url).query))))
        return await call(self, method, url, **options)

    monkeypatch.setattr(SmartClient, "_call", watch)
    assert visitor.chart()["open"]
    assert [path for _, path, _ in calls][:4] == [
        ".well-known/smart-configuration", "auth/authorize", "auth/token", "Patient/MRN1001"
    ]
    asked = calls[1][2]
    assert asked["code_challenge_method"] == ["S256"] and asked["state"] and asked["launch"]
    # It keeps its token instead of connecting again
    calls.clear()
    assert visitor.chart()["open"]
    assert calls[0][1] == "Patient/MRN1001"


def test_signing_out_of_the_chart_keeps_it_closed(visitor):
    assert visitor.chart()["open"]
    assert visitor.http.post(f"{visitor.path}/growth-chart/sign-out").status_code == 204
    assert visitor.chart() == visitor.chart("MRN1002") == {"open": False}
    assert visitor.open_chart() == "connected"  # Through the consent page
    assert visitor.chart()["open"] and visitor.chart("MRN1002")["open"]


def test_denied_missing_scope_and_expired(visitor, monkeypatch):
    # A visitor who says no isn't connected anyway
    assert visitor.open_chart(decision="deny") == "access_denied"
    assert visitor.chart() == {"open": False, "error": "access_denied"}
    assert visitor.open_chart(**{"patient/Patient.read": "yes"}) == "missing_scope"
    assert visitor.open_chart(**{"patient/Observation.read": "yes"}) == "missing_scope"
    assert visitor.chart() == {"open": False, "error": "missing_scope"}

    monkeypatch.setattr("features.fhir_server.auth.SHORT_TOKEN_SECONDS", 0.001)
    assert visitor.open_chart(**ALL, short="yes") == "connected"
    assert visitor.chart() == visitor.chart() == {"open": False, "error": "session_expired"}


def test_state_must_match_and_works_once(visitor):
    back = visitor.decide(visitor.authorize_address(), **ALL).headers["location"]
    wrong = re.sub(r"state=[^&]+", "state=wrong", back)
    assert visitor.result(visitor.http.get(wrong, follow_redirects=False)) == "state_mismatch"
    assert visitor.result(visitor.http.get(back, follow_redirects=False)) == "connected"
    assert visitor.result(visitor.http.get(back, follow_redirects=False)) == "state_mismatch"
    visitor.http.cookies.clear()
    assert visitor.http.get(back, follow_redirects=False).status_code == 401


def token_request(visitor, code, **changes):
    form = {"grant_type": "authorization_code", "code": code, "client_id": "carepath-growth-chart",
            "redirect_uri": f"{visitor.http.base_url}".rstrip("/") + f"{visitor.path}/growth-chart/callback",
            "code_verifier": "v" * 43, **changes}
    return visitor.http.post(f"{visitor.path}/fhir/auth/token", data=form)


def test_the_server_enforces_pkce_and_single_use_codes(visitor):
    def code_for(address):
        return parse_qs(urlsplit(visitor.decide(address, **ALL).headers["location"]).query)["code"][0]

    code = code_for(visitor.authorize_address())
    assert token_request(visitor, code).json()["error_description"] == "PKCE verification failed"
    assert token_request(visitor, code).json()["error_description"] == "The code is wrong, used or expired"
    # The S256 challenge of 43 times "v"
    address = re.sub(r"code_challenge=[^&]+", "code_challenge=" + _challenge("v" * 43), visitor.authorize_address())
    granted = token_request(visitor, code_for(address))
    assert granted.json()["patient"] == "MRN1001" and granted.headers["cache-control"] == "no-store"


def _challenge(verifier):
    import base64
    import hashlib

    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


@pytest.mark.parametrize("pattern, change, error", [
    (r"code_challenge_method=S256", "code_challenge_method=plain", "invalid_request"),
    (r"code_challenge=[^&]+", "code_challenge=", "invalid_request"),
    (r"aud=[^&]+", "aud=https%3A%2F%2Fexample.com", "invalid_request"),
    (r"&launch=[^&]+", "&launch=made-up", "invalid_request"),
    (r"scope=[^&]+", "scope=patient%2FObservation.write", "invalid_scope"),
])
def test_the_server_refuses_bad_requests(visitor, pattern, change, error):
    address = re.sub(pattern, change, visitor.authorize_address())
    response = visitor.http.get(address, follow_redirects=False)
    assert parse_qs(urlsplit(response.headers["location"]).query)["error"] == [error]


@pytest.mark.parametrize("pattern, change", [
    (r"redirect_uri=[^&]+", "redirect_uri=https%3A%2F%2Fevil.example%2Fcallback"),
    (r"client_id=[^&]+", "client_id=other"),
])
def test_the_server_never_redirects_to_strangers(visitor, pattern, change):
    response = visitor.http.get(re.sub(pattern, change, visitor.authorize_address()), follow_redirects=False)
    assert response.status_code == 400 and "location" not in response.headers


@pytest.mark.parametrize("iss", [
    "https://evil.example/fhir", "https://launch.smarthealthit.org.evil.example/v/r4/fhir",
    "https://launch.smarthealthit.org/v/r4/../../x/fhir", "https://launch.smarthealthit.org@evil.example/v/r4/fhir",
])
def test_only_allowed_record_servers(visitor, iss):
    assert visitor.result(visitor.get("/growth-chart/launch", params={"iss": iss})) == "server_not_allowed"


def test_results_come_back_to_the_charts_page(visitor, monkeypatch):
    def address(response):
        return urlsplit(response.headers["location"]).fragment

    done = visitor.follow(visitor.decide(visitor.authorize_address("MRN1002"), **ALL))
    assert address(done) == "charts/MRN1002?growth=connected"
    refused = visitor.follow(visitor.decide(visitor.authorize_address("MRN1002"), decision="deny"))
    assert address(refused) == "charts/MRN1002?growth=access_denied"

    async def no_internet(self, *args, **options):
        raise SmartError("server_unreachable")

    monkeypatch.setattr(SmartClient, "_call", no_internet)
    assert address(visitor.get("/growth-chart/launch")) == "charts/outside?growth=server_unreachable"


def test_without_a_known_address_nothing_redirects_to_the_host_header(visitor):
    headers = {"Host": "evil.example"}
    assert visitor.get("/fhir/auth/open?patient=MRN1001", headers=headers).status_code == 503
    launch = visitor.get("/growth-chart/launch", headers=headers)
    assert launch.headers["location"] == "/#charts?growth=not_configured"


def test_app_url_sets_the_address(visitor, monkeypatch):
    monkeypatch.setattr("features.addresses.settings.APP_URL", "https://demo.example")
    opened = visitor.get("/fhir/auth/open?patient=MRN1001")
    assert opened.headers["location"].startswith(f"https://demo.example{visitor.path}/growth-chart/launch?")
    launch = "/growth-chart/launch?" + urlsplit(opened.headers["location"]).query
    # From another address of the same service, first move to the main one
    assert visitor.get(launch).headers["location"].startswith("https://demo.example/")
    assert "auth/authorize" in visitor.get(launch, headers={"Host": "demo.example"}).headers["location"]
    assert visitor.chart()["open"]


# The FHIR server

@pytest.fixture
def fhir(visitor):
    """Calls with a token for MRN1001."""
    address = re.sub(r"code_challenge=[^&]+", "code_challenge=" + _challenge("v" * 43), visitor.authorize_address())
    code = parse_qs(urlsplit(visitor.decide(address, **ALL).headers["location"]).query)["code"][0]
    token = token_request(visitor, code).json()["access_token"]

    def get(path):
        if path.startswith("http"):
            return visitor.http.get(path, headers={"Authorization": f"Bearer {token}"})
        return visitor.http.get(f"{visitor.path}/fhir{path}", headers={"Authorization": f"Bearer {token}"})

    return get


def test_fhir_needs_a_token(visitor):
    for headers in ({}, {"Authorization": "Bearer made-up"}):
        response = visitor.get("/fhir/Observation?patient=MRN1001", headers=headers)
        assert response.status_code == 401 and response.json()["resourceType"] == "OperationOutcome"
    assert visitor.get("/fhir/metadata").json()["fhirVersion"] == "4.0.1"
    assert visitor.get("/fhir/.well-known/smart-configuration").json()["code_challenge_methods_supported"] == ["S256"]


def test_fhir_serves_labs_and_growth_of_one_patient(fhir):
    patient = fhir("/Patient/MRN1001")
    assert patient.headers["content-type"] == "application/fhir+json"
    assert patient.json()["birthDate"] == "2019-03-14"
    assert fhir("/Patient/MRN1002").status_code == 403
    assert fhir("/Observation?patient=MRN1002").status_code == 403
    assert fhir("/Patient").json()["total"] == 1

    found, address = {}, "/Observation?patient=Patient/MRN1001&_count=25"
    while address:
        bundle = fhir(address).json()
        assert len(bundle["entry"]) <= 25
        found.update({e["resource"]["id"]: e["resource"] for e in bundle["entry"]})
        address = next((link["url"] for link in bundle["link"] if link["relation"] == "next"), None)
    assert len(found) == bundle["total"] > 60
    kinds = {r["category"][0]["coding"][0]["code"] for r in found.values()}
    assert kinds == {"laboratory", "vital-signs"}
    one = next(iter(found.values()))
    assert fhir(f"/Observation/{one['id']}").json() == one

    potassium = fhir("/Observation?patient=MRN1001&code=http://loinc.org|2823-3&category=laboratory").json()
    corrected = [e["resource"] for e in potassium["entry"] if e["resource"]["status"] == "corrected"]
    assert corrected[0]["valueQuantity"]["value"] == 4.1 and corrected[0]["meta"]["versionId"] == "2"
    assert fhir("/Observation?patient=MRN1001&code=http://snomed.info/sct|2823-3").json()["total"] == 0
    assert fhir("/Observation?patient=MRN1001&date=lt2022-01-01&date=ge2021-01-01").json()["total"] > 0


@pytest.mark.parametrize("path, status", [
    ("/Observation", 400), ("/Observation?patient=MRN1001&_count=0", 400), ("/Observation?patient=MRN1001&date=x", 400),
    ("/Observation?patient=MRN1001&_after=gone", 410), ("/Observation?patient=MRN1001&nope=1", 400),
    ("/Observation/nope", 404),
])
def test_fhir_errors_are_operation_outcomes(fhir, path, status):
    response = fhir(path)
    assert (response.status_code, response.json()["resourceType"]) == (status, "OperationOutcome")


def test_fhir_is_read_only(target):
    for path in ("/fhir/Patient", "/fhir/Observation", "/fhir/Patient/MRN1001", "/patient-record/patients"):
        assert target.send(path, json={}).status_code in (404, 405)


# An outside server that misbehaves

def outside(handler):
    return SmartClient(SANDBOX_ISS, httpx.MockTransport(handler))


async def _fails(call):
    with pytest.raises(SmartError) as error:
        await call
    return error.value.code


def test_tokens_never_go_to_another_server():
    import asyncio

    access = {"patient": "1", "access_token": "secret"}
    asked = []

    def pages_elsewhere(request):
        asked.append(request.url.host)
        return httpx.Response(200, json={"link": [{"relation": "next", "url": "https://evil.example/steal"}]})

    assert asyncio.run(_fails(outside(pages_elsewhere).observations(access, ["8302-2"]))) == "server_problem"
    assert asked == ["launch.smarthealthit.org"]

    def signs_in_elsewhere(request):
        return httpx.Response(200, json={"authorization_endpoint": f"{SANDBOX_ISS}/auth",
                                         "token_endpoint": "https://evil.example/token"})

    assert asyncio.run(_fails(outside(signs_in_elsewhere).discover())) == "server_problem"
    assert asyncio.run(_fails(outside(lambda r: httpx.Response(200, text="<html>")).discover())) == "server_problem"

    def unreachable(request):
        raise httpx.ConnectError("no internet")

    assert asyncio.run(_fails(outside(unreachable).discover())) == "server_unreachable"
