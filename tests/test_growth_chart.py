"""The growth chart: percentiles, reading measurements, and the SMART launch in both deployment shapes."""
import time
from datetime import date
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from features.growth_chart import cdc, expiring, mock_ehr, routes, smart
from features.growth_chart.config import settings
from features.growth_chart.expiring import ExpiringDict
from features.growth_chart.observations import growth_data

PATH = "/growth-chart"


# Percentiles

@pytest.mark.parametrize("measure", cdc.FILES)
def test_matches_every_percentile_the_cdc_published(measure):
    ages = {"male": [], "female": []}
    for row in cdc.read_rows(measure):
        sex, age = cdc.SEXES[row["Sex"]], float(row["Agemos"]) / 12
        if age > cdc.MAX_AGE:
            continue
        ages[sex].append(age)
        for column in (name for name in row if name.startswith("P")):
            percentile, value = int(column[1:]), float(row[column])
            assert cdc.value_at_percentile(measure, sex, age, percentile) == pytest.approx(value, abs=0.001)
            assert cdc.percentile_of(measure, sex, age, value) == pytest.approx(percentile, abs=0.01)
    for covered in ages.values():
        assert (min(covered), max(covered)) == (2, 20)


def test_interpolates_and_refuses_other_ages():
    low, middle, high = (cdc.lms_at("height", "male", age).M for age in (10, 10 + 1 / 24, 10 + 1 / 12))
    assert low < middle < high
    for age in (1.99, 20.01):
        with pytest.raises(ValueError):
            cdc.lms_at("height", "male", age)


# Measurements

def observation(code, value, unit, day="2020-01-01", status="final"):
    return {
        "status": status,
        "code": {"coding": [{"system": "http://loinc.org", "code": code}]},
        "valueQuantity": {"value": value, "code": unit},
        "effectiveDateTime": day,
    }


def test_converts_units_and_explains_skipped_records():
    data = growth_data([
        observation("8302-2", 45, "[in_i]"),
        observation("8302-2", 1.2, "m", "2020-06-01T08:00:00Z"),
        observation("29463-7", 50, "[lb_av]"),
        observation("29463-7", 3400, "g", "2014-01-05"),  # A baby: listed, but not on these charts
        observation("8867-4", 80, "/min"),  # Another measurement
        observation("8302-2", 5, "furlong"),
        observation("8302-2", 999, "cm"),
        observation("8302-2", None, "cm"),
        observation("8302-2", 110, "cm", "2020"),
        observation("8302-2", 110, "cm", "2013-12-31"),
        observation("39156-5", 16, "kg/m2", status="entered-in-error"),
    ], date(2014, 1, 1), "female")
    values = {name: [point["value"] for point in m["points"]] for name, m in data["measures"].items()}
    assert values == {"height": [114.3, 120], "weight": [3.4, 22.7], "bmi": []}
    assert data["measures"]["weight"]["points"][0]["percentile"] is None
    assert data["measures"]["bmi"]["summary"] is None
    assert {item["reason"] for item in data["skipped"]} == {
        "unknown unit furlong", "height out of range", "missing value", "missing or partial date",
        "dated before birth", "status entered-in-error",
    }


@pytest.mark.parametrize("height, title, text", [
    (95, "Below the 3rd percentile", "below the 1st percentile"),
    (115, "Typical range", "about the 52nd percentile"),
    (122, "Above typical range", "about the 91st percentile"),
    (140, "Above the 97th percentile", "above the 99th percentile"),
])
def test_parent_summary(height, title, text):
    data = growth_data([observation("8302-2", height, "cm")], date(2014, 1, 1), "female")
    summary = data["measures"]["height"]["summary"]
    assert summary["title"] == title
    assert text in summary["text"]


# Limits

def test_expiring_dict(monkeypatch):
    now = 0
    monkeypatch.setattr(expiring, "time", SimpleNamespace(monotonic=lambda: now))
    items = ExpiringDict(seconds=10, max_items=2)
    for key in "abc":
        items[key] = key
    assert [items.get(key) for key in "abc"] == [None, "b", "c"]
    now = 10
    assert items.get("c") is None
    assert len(items) == 0


# Launch

def launch(target, **query):
    """Follow a launch like a browser, and return the address it ends at."""
    query = {"iss": "mock", **query}
    response = target.db(f"{PATH}/launch?{httpx.QueryParams(query)}")
    while response.is_redirect:
        location = response.next_request.url
        if location.path == "/":
            return str(location)
        response = target.db_client.get(location, follow_redirects=False)
    raise AssertionError(response.text)


def error_in(address):
    return parse_qs(urlsplit(address).query).get("growth_error", [None])[0]


@pytest.mark.parametrize("patient, name", [("demo-girl", "Avery Example"), ("demo-boy", "Jordan Sample")])
def test_launch(target, patient, name):
    assert target.db(f"{PATH}/session").json() == {"status": "signed_out"}
    assert target.db(f"{PATH}/chart").status_code == 401

    assert launch(target, launch=patient).endswith("/#growth-chart")
    assert target.db(f"{PATH}/session").json()["status"] == "active"
    response = target.db(f"{PATH}/chart")
    data = response.json()
    assert data["patient"]["name"] == name
    assert data["records_read"] > mock_ehr.PAGE_SIZE  # More than one page
    assert sum(item["count"] for item in data["skipped"]) == 3
    assert len(data["measures"]["height"]["points"]) > 10
    assert response.headers["cache-control"] == "no-store"
    assert "token" not in response.text

    assert target.db_client.post(f"{target.prefix}{PATH}/sign-out").status_code == 204
    assert target.db(f"{PATH}/session").json() == {"status": "signed_out"}


@pytest.mark.parametrize("query, error", [
    ({"launch": "denied"}, "access_denied"),
    ({"launch": "noscope"}, "missing_scope"),
    ({"iss": "https://example.com/fhir"}, "iss_not_allowed"),
    ({"iss": "https://launch.smarthealthit.org.example.com/fhir"}, "iss_not_allowed"),
    ({"iss": ""}, "iss_not_allowed"),
])
def test_launch_problems(target, query, error):
    assert error_in(launch(target, **query)) == error
    assert target.db(f"{PATH}/session").json() == {"status": "signed_out"}


def test_expired_token(target, monkeypatch):
    monkeypatch.setattr(mock_ehr, "EXPIRED_DEMO_SECONDS", 0.01)
    launch(target, launch="expired")
    time.sleep(0.02)
    assert target.db(f"{PATH}/session").json() == {"status": "expired"}
    response = target.db(f"{PATH}/chart")
    assert (response.status_code, response.json()) == (401, {"detail": "session_expired"})


def test_callback_needs_the_session_and_its_state(target):
    callback = f"{PATH}/callback?code=x&state=wrong"
    assert error_in(target.db(callback).headers["location"]) == "no_session"
    target.db(f"{PATH}/launch?iss=mock")
    assert error_in(target.db(callback).headers["location"]) == "state_mismatch"


def test_session_expires(target, monkeypatch):
    launch(target)
    later = time.monotonic() + routes.SESSION_SECONDS + 1
    monkeypatch.setattr(expiring, "time", SimpleNamespace(monotonic=lambda: later))
    assert target.db(f"{PATH}/session").json() == {"status": "signed_out"}


def test_mock_server_enforces_pkce_and_our_callback(combined_client):
    location = combined_client.get("/api/growth-chart/launch?iss=mock", follow_redirects=False).headers["location"]
    authorize = httpx.URL(location)
    for change in ({"redirect_uri": "https://example.com/"}, {"code_challenge_method": "plain"},
                   {"code_challenge": ""}, {"aud": "https://example.com/"}):
        assert combined_client.get(authorize.copy_merge_params(change)).status_code == 400

    def exchange(verifier):
        answer = combined_client.get(authorize.copy_merge_params({
            "code_challenge": smart.challenge_for("right")}), follow_redirects=False)
        form = {
            "grant_type": "authorization_code",
            "code": parse_qs(urlsplit(answer.headers["location"]).query)["code"][0],
            "redirect_uri": authorize.params["redirect_uri"],
            "code_verifier": verifier,
        }
        url = "/api/growth-chart/ehr/token"
        return [combined_client.post(url, data=form).status_code for _ in range(2)]

    assert exchange("wrong") == [400, 400]
    assert exchange("right") == [200, 400]  # A code works once
    assert combined_client.post("/api/growth-chart/ehr/token", data={"code": "x" * 20_000}).status_code == 413
    assert combined_client.get("/api/growth-chart/ehr/fhir/Patient/demo-girl").status_code == 401


def test_uses_the_public_address(combined_client, monkeypatch):
    monkeypatch.setattr(settings, "APP_URL", "https://demo.example.test/")
    combined_client.base_url = "https://demo.example.test"
    first = combined_client.get("/api/growth-chart/launch?iss=mock", follow_redirects=False)
    assert first.headers["location"].startswith("https://demo.example.test/api/growth-chart/ehr/authorize?")
    cookie = first.headers["set-cookie"]
    assert all(part in cookie for part in ("HttpOnly", "Secure", "SameSite=lax", "Path=/api/growth-chart;"))
    combined_client.get(first.headers["location"])
    assert combined_client.get("/api/growth-chart/chart").status_code == 200


def test_sandbox_launch(combined_client, monkeypatch):
    """The public sandbox's part is played by a stand-in, so the test needs no network."""
    iss = "https://launch.smarthealthit.org/v/r4/fhir"
    reads = []

    def answer(request):
        if request.url.path.endswith("smart-configuration"):
            return httpx.Response(200, json={"authorization_endpoint": f"{iss}/authorize", "token_endpoint": f"{iss}/token"})
        if request.url.path.endswith("token"):
            return httpx.Response(200, json={"access_token": "t", "scope": "patient/Observation.read", "patient": "1"})
        reads.append(str(request.url))
        if "Patient" in request.url.path:
            return httpx.Response(200, json={"gender": "male", "birthDate": "2014-01-01"})
        return httpx.Response(200, json={"link": [{"relation": "next", "url": "https://example.com/steal"}]})

    http = {**combined_client.app.state.growth_http, "external": httpx.AsyncClient(transport=httpx.MockTransport(answer))}
    monkeypatch.setattr(combined_client.app.state, "growth_http", http, raising=False)

    def authorize_query(**query):
        response = combined_client.get("/api/growth-chart/launch", params={"iss": iss, **query}, follow_redirects=False)
        return parse_qs(urlsplit(response.headers["location"]).query)

    from_ehr = authorize_query(launch="abc")
    assert (from_ehr["launch"], from_ehr["scope"][0].split()[0]) == (["abc"], "launch")
    alone = authorize_query()
    assert (alone["launch"], alone["scope"][0].split()[0]) == (["e30"], "launch/patient")

    combined_client.get("/api/growth-chart/callback", params={"code": "c", "state": alone["state"][0]})
    assert combined_client.get("/api/growth-chart/chart").json()["records_read"] == 0
    assert all(url.startswith(iss) for url in reads)  # The token never goes to another server
