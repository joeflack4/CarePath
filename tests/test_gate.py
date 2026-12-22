"""Staging and UAT ask for a password before anything is served. The live site doesn't."""
import base64
import importlib.util
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from carepath_common import gate
from conftest import sign_in
from service_combined.app import create_app
from service_combined.config import settings

PASSWORD = "test-only-gate-password-0123"
AUTH = ("carepath", PASSWORD)


@pytest.fixture
def page(tmp_path, monkeypatch):
    (tmp_path / "index.html").write_text("<html><head><title>CarePath</title></head><body>synthetic data</body></html>")
    (tmp_path / "logo.svg").write_text("<svg/>")
    monkeypatch.setattr(settings, "FRONTEND_DIST", str(tmp_path))


@pytest.fixture
def staging(page, monkeypatch):
    monkeypatch.setattr(settings, "ENVIRONMENT", "staging")
    monkeypatch.setattr(settings, "GATE_PASSWORD", PASSWORD + "\n")  # As a secret may be saved
    with TestClient(create_app(), base_url="http://localhost") as client:
        yield client


def routes(app):
    """Every route's path, with something in place of its parts."""
    return sorted({path.replace("{", "").replace("}", "") for path in app.openapi()["paths"]})


def test_nothing_is_served_without_the_password(staging):
    paths = ["/", "/index.html", "/logo.svg", "/api/health", "/api/openapi.json", "/api/nope", *routes(staging.app)]
    for path in paths:
        for method in ("GET", "POST", "HEAD", "OPTIONS"):
            response = staging.request(method, path)
            assert response.status_code == 401, (method, path)
            assert response.headers["www-authenticate"].startswith("Basic ")


@pytest.mark.parametrize("header", [
    "Bearer " + PASSWORD, "Basic not-base64!", "Basic " + base64.b64encode(b"carepath:wrong").decode(),
    "Basic " + base64.b64encode(PASSWORD.encode()).decode(), "Basic",
])
def test_other_headers_do_not_open_it(staging, header):
    assert staging.get("/api/health", headers={"Authorization": header}).status_code == 401


def test_the_password_opens_it_and_the_app_works_as_usual(staging):
    staging.auth = AUTH
    home = staging.get("/")
    assert ">Staging</div>" in home.text and 'content="noindex, nofollow"' in home.text
    assert home.headers["x-robots-tag"] == "noindex, nofollow"
    assert staging.get("/logo.svg").headers["x-robots-tag"] == "noindex, nofollow"
    assert staging.get("/api/patients").status_code == 401  # The app's own sign-in still applies
    sign_in(staging, "MRN1001", "/api")
    answer = staging.post("/api/triage", json={"query": "What are my medications?"})
    assert answer.status_code == 200, answer.text


def test_the_growth_chart_still_reaches_its_own_server(staging):
    staging.auth = AUTH
    sign_in(staging, "MRN1001", "/api")
    chart = staging.get("/api/growth-chart/data", params={"patient": "MRN1001"}).json()
    assert chart["open"] is True, chart


def test_the_app_never_sees_the_password(staging):
    """With the header, the app would tell visitors apart by session, and a patient would miss what the admin just sent."""
    staging.auth = AUTH
    sign_in(staging, "MRN1001", "/api")
    assert staging.get("/api/inbox", params={"patient": "MRN1001"}).status_code == 200
    assert "carepath_visitor" in staging.cookies


def test_wrong_passwords_are_limited(staging, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(gate.time, "monotonic", lambda: now[0])
    for _ in range(gate.MAX_WRONG):
        assert staging.get("/", auth=("carepath", "wrong")).status_code == 401
    assert staging.get("/", auth=AUTH).status_code == 429  # So that guessing on tells nothing
    assert staging.get("/", auth=AUTH, headers={"X-Forwarded-For": "10.0.0.1"}).status_code == 429
    now[0] += gate.WRONG_SECONDS + 1
    assert staging.get("/", auth=AUTH).status_code == 200


def test_asking_without_a_password_is_not_a_wrong_try(staging):
    for _ in range(gate.MAX_WRONG + 1):
        assert staging.get("/").status_code == 401
    assert staging.get("/", auth=AUTH).status_code == 200


@pytest.mark.parametrize("environment, password", [
    ("staging", ""), ("uat", "short"), ("staging", " " * 30), ("stagign", PASSWORD), ("Staging", PASSWORD),
])
def test_it_does_not_start_half_closed(monkeypatch, environment, password):
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    monkeypatch.setattr(settings, "GATE_PASSWORD", password)
    with pytest.raises(RuntimeError) as problem:
        create_app()
    assert not password.strip() or password not in str(problem.value)


@pytest.mark.parametrize("environment, password", [("", ""), ("production", ""), ("", PASSWORD)])
def test_the_live_site_is_open_and_unlabelled(page, monkeypatch, environment, password):
    monkeypatch.setattr(settings, "ENVIRONMENT", environment)
    monkeypatch.setattr(settings, "GATE_PASSWORD", password)
    with TestClient(create_app()) as client:
        home = client.get("/")
        assert home.status_code == 200 and "Staging" not in home.text and "noindex" not in home.text
        assert "x-robots-tag" not in home.headers
        assert client.get("/api/health").status_code == 200


def test_the_check_after_a_deploy_passes_on_staging_and_fails_on_an_open_copy(staging, monkeypatch):
    spec = importlib.util.spec_from_file_location("check_gate", Path(__file__).parent.parent / "scripts" / "check_gate.py")
    check_gate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check_gate)
    assert check_gate.problems(staging, "", PASSWORD, "staging") == []
    monkeypatch.setattr(settings, "ENVIRONMENT", "")
    with TestClient(create_app(), base_url="http://localhost") as open_copy:
        found = check_gate.problems(open_copy, "", PASSWORD, "staging")
    assert any("not 401" in problem for problem in found) and any("labelled" in problem for problem in found)
