"""Behaviour that must be the same in every deployment shape."""
import pytest

from service_chat.config import settings
from service_chat.services import llm_client
from service_chat.services.hf_client import Generated


def test_question_is_answered_and_stored(target):
    response = target.ask()
    assert response.status_code == 200
    answer = response.json()
    assert answer["llm_mode"] == "mock"
    assert "mock response" in answer["response"]

    log = target.db(f"/chat-logs/{answer['conversation_id']}").json()
    assert log["trace_id"] == answer["trace_id"]
    assert [m["role"] for m in log["messages"]] == ["user", "assistant"]
    assert log["messages"][0]["content"] == "What are my medications?"
    assert log["retrieval_events"][0]["endpoint"] == "/patients/P000123/summary"
    assert target.db("/chat-logs?patient_mrn=P000123").json()["total"] == 2


def test_the_model_gets_the_patient_summary(target, monkeypatch):
    seen = {}

    async def fake_generate(mode, query, patient_summary, earlier, messages):
        seen.update(patient_summary)
        return Generated("ok", mode)

    monkeypatch.setattr(llm_client, "generate_response", fake_generate)
    assert target.ask().status_code == 200
    assert seen["patient"]["name"] == {"first": "Alice", "last": "Nguyen"}
    assert seen == target.db("/patients/P000123/summary").json()


@pytest.mark.parametrize("mrn", ["P999999", "", "../P000123", "P000123/summary?x=", "%2e%2e"])
def test_unknown_patient(target, mrn):
    response = target.ask(patient_mrn=mrn)
    assert response.status_code == 404
    assert response.json()["detail"]["error"] == "Patient not found"


def test_model_failure_hides_the_cause(target, monkeypatch):
    async def fail(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(llm_client, "generate_response", fail)
    response = target.ask()
    assert response.status_code == 500
    assert "secret detail" not in response.text


def test_callers_cannot_pick_other_models(target):
    assert target.chat("/llm-modes").json() == {
        "default": "mock", "allowed": ["mock"], "hosted_model": settings.HF_CHAT_MODEL.partition(":")[0]}
    assert target.ask(llm_mode="mock").status_code == 200
    assert target.ask(llm_mode="hosted").status_code == 400
    assert target.ask(llm_mode="").status_code == 400


def test_rate_limits(target, monkeypatch):
    monkeypatch.setattr(settings, "TRIAGE_MAX_PER_MINUTE", 2)
    assert [target.ask().status_code for _ in range(3)] == [200, 200, 429]
    monkeypatch.setattr(settings, "TRIAGE_MAX_PER_MINUTE", 0)
    monkeypatch.setattr(settings, "TRIAGE_MAX_PER_DAY", 1)
    assert [target.ask().status_code for _ in range(2)] == [200, 429]


def test_question_length_is_limited(target):
    assert target.ask(query="x" * 2001).status_code == 422
