"""The agents' model on Amazon Bedrock. Nothing here reaches AWS or Google: the client, STS and the metadata server are fakes."""
import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest
from botocore import exceptions as aws
from pydantic import ValidationError

from evals.compare_providers import table
from features.agents import Settings, bedrock
from features.agents.bedrock import BedrockModel, converse_messages, cost
from features.agents.model import HIGH_PRICE, HostedModel, ModelError, ScriptedModel, is_real, make_model
from features.agents.scenarios import BY_ID, SCENARIOS
from tests.test_agents import Bench

HAIKU, NOVA = "global.anthropic.claude-haiku-5-5", "global.amazon.nova-2-lite-v1:0"
SECRET = "arn:aws:iam::123456789012:role/x"  # What AWS's own messages may hold
TOOL = {"type": "function", "function": {"name": "read", "description": "Read", "parameters": {
    "type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False}}}


def answer(*content, stop="tool_use", tokens=(1000, 100)):
    return {"output": {"message": {"role": "assistant", "content": list(content)}}, "stopReason": stop,
            "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]}}


class Fake:
    """A bedrock-runtime client that says what it's told to."""

    def __init__(self, said=None):
        self.said, self.asked, self.closed = said or answer({"text": "Fine."}, stop="end_turn"), [], False

    def converse(self, **request):
        self.asked.append(request)
        if isinstance(self.said, Exception):
            raise self.said
        return self.said

    def close(self):
        self.closed = True


def ask(said, messages=(), tools=(TOOL,), name=HAIKU, **more):
    client = Fake(said)
    model = BedrockModel(name, "us-east-1", client=client, **more)
    reply = asyncio.run(model.reply(list(messages) or [{"role": "user", "content": "Hello"}], list(tools)))
    return reply, client.asked[0]


def called(id, arguments):
    return {"id": id, "type": "function", "function": {"name": "read", "arguments": arguments}}


HISTORY = [
    {"role": "system", "content": "Rules"},
    {"role": "user", "content": "Where is it?"},
    {"role": "assistant", "content": "", "tool_calls": [called("a", '{"id": "1"}'), called("b", "not json"), called("c", "[1]")]},
    {"role": "tool", "tool_call_id": "a", "content": '{"found": true}'},
    {"role": "tool", "tool_call_id": "b", "content": "Refused"},
    {"role": "tool", "tool_call_id": "c", "content": ""},
    {"role": "assistant", "content": "  "},
    {"role": "user", "content": "Go on."},
]


def test_messages_become_turns_that_alternate_with_no_empty_text():
    system, turns = converse_messages(HISTORY, True)
    assert system == [{"text": "Rules"}]
    assert [turn["role"] for turn in turns] == ["user", "assistant", "user"]
    assert [b["toolUse"]["input"] for b in turns[1]["content"]] == [{"id": "1"}, {"unreadable": "not json"}, {"unreadable": "[1]"}]
    assert turns[2]["content"] == [
        {"toolResult": {"toolUseId": "a", "content": [{"json": {"found": True}}]}},
        {"toolResult": {"toolUseId": "b", "content": [{"text": "Refused"}]}},
        {"toolResult": {"toolUseId": "c", "content": [{"text": "(nothing)"}]}},
        {"text": "Go on."},
    ]


def test_without_tools_earlier_calls_are_told_in_words():
    _, request = ask(None, HISTORY, tools=())
    assert "toolConfig" not in request
    assert "toolUse" not in json.dumps(request) and "toolResult" not in json.dumps(request)
    assert "Called read with" in request["messages"][1]["content"][0]["text"]


def test_claude_gets_no_temperature_and_no_thinking():
    _, request = ask(None)
    assert request["inferenceConfig"] == {"maxTokens": 800}
    assert request["additionalModelRequestFields"] == {"thinking": {"type": "disabled"}}
    assert request["toolConfig"]["toolChoice"] == {"any": {}}
    spec = request["toolConfig"]["tools"][0]["toolSpec"]
    assert spec["name"] == "read" and spec["inputSchema"]["json"] == TOOL["function"]["parameters"]


def test_nova_gets_a_temperature_and_the_plain_schema():
    _, request = ask(None, name=NOVA)
    assert request["inferenceConfig"] == {"maxTokens": 800, "temperature": 0.2}
    assert "additionalModelRequestFields" not in request
    assert set(request["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"]["json"]) == {"type", "properties", "required"}


def test_the_answer_is_read_by_the_type_of_its_blocks():
    reply, _ = ask(answer({"reasoningContent": {}}, {"toolUse": {"toolUseId": "t1", "name": "read", "input": {"id": "a\x00b"}}},
                          {"text": "I'll\x00 read."}))
    assert reply.text == "I'll read." and reply.calls == [("t1", "read", '{"id": "ab"}')]
    assert (reply.tokens_in, reply.tokens_out) == (1000, 100) and reply.cost_usd == pytest.approx(0.00015)


@pytest.mark.parametrize("name", list(bedrock.PRICES))
def test_cost_from_the_price_table(name):
    assert cost(name, 1_000_000, 1_000_000) == pytest.approx(sum(bedrock.PRICES[name]))


def test_a_model_without_a_price_counts_as_dear():
    assert cost("some.new-model", 10, 5) == 15 * HIGH_PRICE


@pytest.mark.parametrize("stop", bedrock.DECLINED)
def test_a_declined_answer_is_an_error(stop):
    with pytest.raises(ModelError) as error:
        ask(answer(stop=stop))
    assert not error.value.transient


def test_an_answer_that_cannot_be_read():
    with pytest.raises(ModelError, match="could not be read"):
        ask({"output": {}})


def refused(code, status=400):
    return aws.ClientError({"Error": {"Code": code, "Message": f"No, {SECRET}"}, "ResponseMetadata": {"HTTPStatusCode": status}}, "Converse")


@pytest.mark.parametrize("error, transient", [
    (refused("ThrottlingException", 429), True), (refused("ServiceUnavailableException", 503), True), (refused("ModelTimeoutException", 408), True),
    (refused("InternalServerException", 500), True), (refused("ModelNotReadyException", 429), True),
    (aws.ReadTimeoutError(endpoint_url="x"), True), (aws.ConnectTimeoutError(endpoint_url="x"), True), (aws.EndpointConnectionError(endpoint_url="x"), True),
    (refused("AccessDeniedException", 403), False), (refused("ExpiredTokenException", 403), False), (aws.NoCredentialsError(), False),
    (aws.CredentialRetrievalError(provider="x", error_msg=SECRET), False), (httpx.ConnectError("no metadata server"), False),
    (refused("ValidationException"), False),
])
def test_each_error_becomes_one_fit_to_show(error, transient, caplog):
    with pytest.raises(ModelError) as raised:
        ask(error)
    assert raised.value.transient is transient
    assert SECRET not in str(raised.value) + caplog.text and raised.value.__cause__ is None


def test_one_that_somebody_waits_for_gives_up():
    class Slow(Fake):
        def converse(self, **request):
            import time
            time.sleep(0.3)
            return self.said

    async def go():
        await BedrockModel(HAIKU, "us-east-1", client=Slow(), timeout=0.05, patient=False).reply([{"role": "user", "content": "x"}], [])

    with pytest.raises(ModelError) as error:
        asyncio.run(go())
    assert error.value.transient


def test_close_closes_the_client():
    client = Fake()
    asyncio.run(BedrockModel(HAIKU, "us-east-1", client=client).close())
    assert client.closed


class Sts:
    def __init__(self):
        self.asked = []

    def assume_role_with_web_identity(self, **request):
        self.asked.append(request)
        return {"Credentials": {"AccessKeyId": "key", "SecretAccessKey": "secret", "SessionToken": "session",
                                "Expiration": datetime.now(timezone.utc) + timedelta(hours=1)}}


def test_the_google_identity_is_exchanged_for_the_role():
    def metadata(request):
        assert request.url.host == "metadata.google.internal" and request.headers["Metadata-Flavor"] == "Google"
        assert request.url.params["audience"] == "carepath-bedrock" and request.url.params["format"] == "full"
        return httpx.Response(200, text="google-token\n")

    sts = Sts()
    session = bedrock._role_session("us-east-1", SECRET, sts=sts, transport=httpx.MockTransport(metadata))
    assert sts.asked == []  # Not before it's needed
    keys = session.get_credentials().get_frozen_credentials()
    session.get_credentials().get_frozen_credentials()  # Still good, so not asked again
    assert (keys.access_key, keys.secret_key, keys.token) == ("key", "secret", "session")
    assert sts.asked == [{"RoleArn": SECRET, "RoleSessionName": "carepath", "WebIdentityToken": "google-token", "DurationSeconds": 3600}]


def chosen(**changes):
    return SimpleNamespace(**{
        "AGENT_MODEL_PROVIDER": "huggingface", "DEFAULT_LLM_MODE": "hosted", "HF_API_TOKEN": "", "AGENT_MODEL": "a/b:c",
        "AGENT_REASONING_EFFORT": "none", "HF_FALLBACK_PROVIDERS": "d", "BEDROCK_MODEL": HAIKU, "BEDROCK_REGION": "us-east-1",
        "BEDROCK_ROLE_ARN": "", **changes})


@pytest.mark.parametrize("changes, kind", [
    ({}, ScriptedModel), ({"HF_API_TOKEN": "t"}, HostedModel), ({"AGENT_MODEL_PROVIDER": "bedrock"}, BedrockModel),
    ({"AGENT_MODEL_PROVIDER": "bedrock", "DEFAULT_LLM_MODE": "mock"}, ScriptedModel), ({"HF_API_TOKEN": "t", "DEFAULT_LLM_MODE": "mock"}, ScriptedModel),
])
@pytest.mark.parametrize("quick", [False, True])
def test_which_model_the_settings_choose(changes, kind, quick, monkeypatch):
    monkeypatch.setattr(bedrock, "_client", lambda *args: Fake())
    model = make_model(chosen(**changes), quick=quick)
    assert type(model) is kind and is_real(chosen(**changes)) is (kind is not ScriptedModel)
    if kind is BedrockModel:
        assert model.name == HAIKU and model._total == (8 if quick else 80)


def test_an_unknown_provider_stops_the_start(monkeypatch):
    with pytest.raises(ValueError):
        make_model(chosen(AGENT_MODEL_PROVIDER="other"))
    monkeypatch.setenv("AGENT_MODEL_PROVIDER", "other")
    with pytest.raises(ValidationError, match="AGENT_MODEL_PROVIDER"):
        Settings()


class Scripted(Fake):
    """A fake Bedrock that answers like the script: it turns the request back into messages."""

    def converse(self, **request):
        self.asked.append(request)
        messages = [{"role": "system", "content": request["system"][0]["text"]}]
        for turn in request["messages"]:
            calls = [called(b["toolUse"]["toolUseId"], json.dumps(b["toolUse"]["input"])) for b in turn["content"] if "toolUse" in b]
            for call, block in zip(calls, (b for b in turn["content"] if "toolUse" in b)):
                call["function"]["name"] = block["toolUse"]["name"]
            if turn["role"] == "assistant":
                messages.append({"role": "assistant", "content": "", "tool_calls": calls})
                continue
            for block in turn["content"]:
                if "toolResult" in block:
                    said = block["toolResult"]["content"][0]
                    messages.append({"role": "tool", "tool_call_id": block["toolResult"]["toolUseId"], "content": json.dumps(said["json"])})
                else:
                    messages.append({"role": "user", "content": block["text"]})
        tools = [{"function": {"name": t["toolSpec"]["name"]}} for t in request["toolConfig"]["tools"]]
        reply = asyncio.run(ScriptedModel().reply(messages, tools))  # In the thread of this call
        uses = [{"toolUse": {"toolUseId": c.id, "name": c.name, "input": json.loads(c.arguments)}} for c in reply.calls]
        return answer({"text": reply.text}, *uses)


@pytest.mark.parametrize("version", [1, 2])
@pytest.mark.parametrize("scenario", [s.id for s in SCENARIOS])
def test_every_case_ends_as_with_the_script(scenario, version):
    expected = asyncio.run(Bench().finish(scenario, version))
    case = asyncio.run(Bench(BedrockModel(HAIKU, "us-east-1", client=Scripted())).finish(scenario, version))
    for key in ("state", "outcome", "right", "false_success", "approvals", "model_calls"):
        assert case[key] == expected[key], key
    if version == 2:
        assert case["outcome"] == BY_ID[scenario].ends
    assert case["cost_usd"] == pytest.approx(case["model_calls"] * 0.00015)


def test_saved_runs_side_by_side():
    run = {"version": 2, "model": "m", "state": "done", "outcome": "fixed", "confirmed": True, "right": True, "false_success": False,
           "seconds": 2.0, "cost_usd": 0.001, "summary": "Done", "steps": [{"kind": "model", "tokens_in": 10, "tokens_out": 5}]}
    failed = {**run, "state": "stopped", "outcome": None, "confirmed": False, "right": False, "seconds": 4.0,
              "summary": "The model did not answer."}
    text = table([("a.json", {"provider": "bedrock", "cut_short": {"runs": 1}, "runs": [run, failed]}),
                  ("b.json", {"runs": [{**run, "steps": []}]})])
    assert "| | bedrock: m, v2 | huggingface: m, v2 |" in text
    for row in ("| Runs | 2 | 1 |", "| Model errors (runs that ended on one) | 1 | 0 |", "| Median seconds | 3.0 | 2.0 |",
                "| p90 seconds | 4.0 | 2.0 |", "| Tokens in | 20 | - |", "| Cost for each confirmed result | $0.002000 | $0.001000 |"):
        assert row in text
    assert "1 runs were done again" in text
