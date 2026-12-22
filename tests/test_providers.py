"""When one provider of the model is busy or gone, another one answers, within a time limit."""
import asyncio
import json

import httpx
import pytest

from carepath_common import providers
from features.agents.model import HostedModel, ModelError
from service_chat.services import hf_client

FIRST, SECOND = "some/model:one", "some/model:two"
OK = {"choices": [{"message": {"content": "Fine."}, "finish_reason": "stop"}]}
GONE = {"error": {"code": "model_not_supported"}}


@pytest.fixture(autouse=True)
def fresh(monkeypatch):
    providers._failed_at.clear()

    async def no_wait(_):
        pass
    monkeypatch.setattr("carepath_common.providers.asyncio.sleep", no_wait)


def ask(answers, models=(FIRST, SECOND), attempt=5, total=10):
    """`answers` has, for each provider, what it does: a response, an exception, or "hang". Returns who was asked."""
    asked = []

    async def handler(request):
        model = json.loads(request.content)["model"]
        asked.append(model.partition(":")[2])
        answer = answers[model.partition(":")[2]]
        if answer == "hang":
            await asyncio.Event().wait()
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await providers.ask(client, {}, models, waits=(1,), attempt_seconds=attempt, total_seconds=total)

    return asyncio.run(run()), asked


def good():
    return httpx.Response(200, json=OK)


def test_one_busy_answer_is_asked_again():
    replies = iter([httpx.Response(429), good()])
    asked = []

    async def run():
        def handler(request):
            asked.append(request)
            return next(replies)
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            return await providers.ask(client, {}, [FIRST, SECOND], waits=(1,), attempt_seconds=5, total_seconds=10)

    assert asyncio.run(run()).status_code == 200 and len(asked) == 2


@pytest.mark.parametrize("trouble, tries", [
    (httpx.Response(429), 2), (httpx.Response(503), 2), (httpx.ConnectError("no"), 2),
    (httpx.Response(200, json={"error": {"code": 429}}), 2),
    (httpx.Response(400, json=GONE), 1), (httpx.Response(404), 1),
])
def test_the_second_provider_answers_for_a_busy_or_gone_one(trouble, tries):
    response, asked = ask({"one": trouble, "two": good()})
    assert response.json() == OK and asked == ["one"] * tries + ["two"]


def test_a_silent_provider_is_given_up_on():
    response, asked = ask({"one": "hang", "two": good()}, attempt=0.05)
    assert response.status_code == 200 and asked == ["one", "two"]


def test_all_tries_share_one_time_limit():
    response, asked = ask({"one": "hang", "two": "hang"}, attempt=0.05, total=0.08)
    assert response is None and asked == ["one", "two"]


def test_a_provider_that_just_failed_is_asked_last(monkeypatch):
    ask({"one": httpx.Response(429), "two": good()})
    assert ask({"one": good(), "two": good()})[1] == ["two"]
    monkeypatch.setattr(providers, "REST_SECONDS", 0)
    assert ask({"one": good(), "two": good()})[1] == ["one"]


def test_a_resting_provider_gets_one_try_unless_they_all_rest():
    busy = {"one": httpx.Response(429), "two": httpx.Response(429)}
    assert ask(busy)[1] == ["one", "one", "two", "two"]
    assert ask(busy)[1] == ["one", "one", "two", "two"]
    providers._failed_at.pop(SECOND)
    assert ask(busy)[1] == ["two", "two", "one"]


@pytest.mark.parametrize("status", [401, 402])
def test_our_own_trouble_is_not_tried_again(status):
    response, asked = ask({"one": httpx.Response(status), "two": good()})
    assert response.status_code == status and asked == ["one"]


def test_the_same_model_at_the_other_providers():
    assert providers.at_providers("m:b", ("a", "b", "")) == ["m:b", "m:a"]


def test_the_chat_says_when_nobody_answers(monkeypatch):
    async def post(self, url, json=None):
        return httpx.Response(429, request=httpx.Request("POST", url))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(hf_client.ModelUnavailable):
        asyncio.run(hf_client.generate_response_hosted("Hi", {}))


def test_an_agent_with_another_provider(monkeypatch):
    def handler(request):
        return httpx.Response(429) if json.loads(request.content)["model"] == FIRST else good()

    model = HostedModel(FIRST, "token", fallbacks=("two",))
    model._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    assert asyncio.run(model.reply([], [])).text == "Fine."
    model._client = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(429)))
    with pytest.raises(ModelError, match="429") as problem:
        asyncio.run(model.reply([], []))
    assert problem.value.transient


def test_triage_says_in_plain_words_that_the_assistant_is_busy(combined_client, monkeypatch):
    async def nobody(*args):
        raise hf_client.ModelUnavailable("No provider answered (429)")
    monkeypatch.setattr("service_chat.services.llm_client.generate_response", nobody)
    response = combined_client.post("/api/triage", json={"patient_mrn": "P000123", "query": "Hi"})
    assert response.status_code == 503 and "try again" in response.json()["detail"]["error"]
    assert "429" not in response.text
