"""Chat API parts that don't depend on the deployment shape."""
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from carepath_common.access import User
from service_chat.app import create_app
from service_chat.config import LLM_MODES, Settings, settings
from carepath_common.limits import RateLimiter
from service_chat.services.rag_service import build_prompt
from service_chat.services.record_facts import lab_line


def test_ready_only_after_startup():
    app = create_app()
    assert TestClient(app).get("/ready").status_code == 503
    with TestClient(app) as client:
        assert client.get("/ready").status_code == 200
        assert client.get("/health").status_code == 200


def test_unreachable_db_api(monkeypatch):
    monkeypatch.setattr(settings, "DB_API_BASE_URL", "http://127.0.0.1:1")
    with TestClient(create_app()) as client:
        ask = {"patient_mrn": "P000123", "query": "Hi"}
        response = client.post("/triage", json=ask, headers={"Authorization": "Bearer some-session"})
        assert response.status_code == 503  # Can't tell who is asking, so nobody gets in
        assert client.post("/triage", json=ask).status_code == 401


def test_prompt_has_the_question_and_the_patient():
    prompt = build_prompt("Why?", {"patient": {
        "mrn": "P1", "name": {"first": "A", "last": "B"}, "conditions": [{"display": "Asthma"}]
    }})
    assert "Why?" in prompt and "Name: A B" in prompt and "Medical Conditions: Asthma" in prompt


@pytest.mark.parametrize("default, allowed, expected", [
    ("hosted", "", ["mock", "hosted"]),
    ("hf-qwen2.5", "", ["mock", "hosted"]),  # Its old name
    ("mock", "gguf", ["mock", "gguf"]),
    ("mock", "*", list(LLM_MODES)),
])
def test_allowed_llm_modes(default, allowed, expected):
    assert Settings(DEFAULT_LLM_MODE=default, ALLOWED_LLM_MODES=allowed).allowed_llm_modes() == expected


def test_rate_limits_are_per_client_per_minute(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("carepath_common.limits.time.monotonic", lambda: now[0])
    limiter = RateLimiter()
    limiter.check("a", per_minute=1, per_day=0)
    limiter.check("b", per_minute=1, per_day=0)
    with pytest.raises(HTTPException):
        limiter.check("a", per_minute=1, per_day=0)
    now[0] += 61
    limiter.check("a", per_minute=1, per_day=0)


def test_faked_forwarded_addresses_do_not_avoid_the_limit(monkeypatch):
    monkeypatch.setattr(settings, "TRUST_X_FORWARDED_FOR", True)
    monkeypatch.setattr(settings, "TRIAGE_MAX_PER_MINUTE", 1)
    app = create_app()

    async def admin(session):
        return User("admin")

    app.state.find_user = admin
    with TestClient(app, headers={"Authorization": "Bearer any"}) as client:
        def ask(forwarded):
            body = {"patient_mrn": "P000123", "query": "Hi", "llm_mode": "nope"}
            return client.post("/triage", json=body, headers={"X-Forwarded-For": forwarded}).status_code

        assert ask("1.1.1.1, 9.9.9.9") == 400
        assert ask("2.2.2.2, 9.9.9.9") == 429
        assert ask("2.2.2.2, 8.8.8.8") == 400


def test_the_prompt_says_which_result_is_the_latest():
    """Two results from one day look alike in the prompt unless it says which came last."""
    def result(value, corrected=False):
        return {"date": "2026-12-21", "value": value, "unit": "mmol/L", "low": 3.5, "high": 5.0, "corrected": corrected}

    assert lab_line({"test": "Potassium", "results": [result(5.7), result(4.4), result(4.1, corrected=True)]}) == (
        "- Potassium (range 3.5 to 5): latest result 4.1 mmol/L on Dec 21, 2026 (corrected). "
        "Earlier, newest first: 4.4 mmol/L on Dec 21, 2026; 5.7 mmol/L (above range) on Dec 21, 2026"
    )
    assert "Earlier" not in lab_line({"test": "Potassium", "results": [result(4.1)]})
