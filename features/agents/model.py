"""The language model behind the agents: one on Hugging Face or on Amazon Bedrock (bedrock.py), or a scripted stand-in that costs nothing."""
import json
import re
from typing import Any, Dict, List, NamedTuple, Protocol, Sequence

import httpx

from carepath_common import providers
from carepath_common.providers import TRY_AGAIN, URL
from features.lab_feed.catalog import TESTS, is_name_of

HIGH_PRICE = 1e-6  # Dollars for a token, if the provider names no cost. Too high on purpose: the limit for a case must hold
HUGGINGFACE, BEDROCK = "huggingface", "bedrock"
PROVIDERS = (HUGGINGFACE, BEDROCK)  # AGENT_MODEL_PROVIDER


class ModelError(Exception):
    """
    The model can't be reached or its answer can't be read. The message is fit to show.

    `transient` means that the provider was busy, down or out of credit, which says nothing about the model.
    """

    def __init__(self, message: str, transient: bool = False):
        super().__init__(message)
        self.transient = transient


class Call(NamedTuple):
    id: str
    name: str
    arguments: str  # As the model wrote them: JSON, or not


class Reply(NamedTuple):
    text: str
    calls: List[Call]
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


class Model(Protocol):
    name: str

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Reply: ...


class HostedModel:
    def __init__(self, name: str, token: str, reasoning_effort: str = "", timeout: float = 40, patient: bool = True,
                 fallbacks: Sequence[str] = ()):
        """`fallbacks` are other providers of the same model. Without them, only the one in its name is asked."""
        self.name = name
        self._models = providers.at_providers(name, fallbacks)
        self._extra = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
        self._waits = (1, 3) if patient else ()  # Seconds before asking the same provider again
        # Someone is waiting for an impatient one, so all its tries share one limit
        self._total = timeout * 2 if patient else timeout
        self._attempt = timeout if patient or len(self._models) == 1 else timeout * 0.6
        self._client = httpx.AsyncClient(timeout=timeout, headers={"Authorization": f"Bearer {token}"})

    async def close(self) -> None:
        await self._client.aclose()

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Reply:
        body = {**self._extra, "messages": messages, "temperature": 0.2, "max_tokens": 800}
        if tools:  # Without tools, it writes
            body.update(tools=tools, tool_choice="required")
        response = await providers.ask(self._client, body, self._models, waits=self._waits,
                                       attempt_seconds=self._attempt, total_seconds=self._total)
        if response is None:
            raise ModelError("The model did not answer", transient=True)
        if response.status_code == 402:
            raise ModelError("The model's prepaid credit has run out", transient=True)
        if response.status_code != 200:
            raise ModelError(f"The model answered with an error ({response.status_code})", response.status_code in TRY_AGAIN)
        try:
            answer = json.loads(response.text.replace("\\u0000", ""))  # A database can't keep that character
            message, usage = answer["choices"][0]["message"], answer.get("usage") or {}
            calls = [Call(c["id"], c["function"]["name"], c["function"]["arguments"] or "{}")
                     for c in message.get("tool_calls") or []]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise ModelError("The model's answer could not be read") from error
        tokens = usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)
        cost = usage.get("cost")  # What the provider says it charged for this call
        return Reply(message.get("content") or "", calls, *tokens, sum(tokens) * HIGH_PRICE if cost is None else cost)


class ScriptedModel:
    """
    Follows the help pages with fixed rules. For tests, and for a copy of the app without a model.

    The pages show its name, so nobody takes it for a real model.
    """

    name = "scripted"

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Reply:
        if not tools:
            return Reply(f"This text comes from a script, not from a model. {messages[1]['content'].splitlines()[0][2:]} "
                         "Your care team can explain what it means for you.", [])
        asked = {c["id"]: c["function"]["name"] for m in messages for c in m.get("tool_calls") or []}
        answers = [(asked[m["tool_call_id"]], json.loads(m["content"])) for m in messages if m["role"] == "tool"]
        order = re.search(r"\bF[0-9A-F]{6}\b|(?<=Order )[A-Z0-9]{5,}", messages[1]["content"])
        name, arguments, text = self._next(answers, order[0] if order else "")
        if name not in {tool["function"]["name"] for tool in tools}:  # Version 1 can't read the record
            outcome = "fixed" if "replay_message" in dict(answers) else "already_there"
            name, arguments, text = "finish", {"outcome": outcome, "summary": text}, text
        return Reply(text, [Call(f"call_{len(messages)}", name, json.dumps(arguments))])

    @staticmethod
    def _next(answers, order):
        last = dict(answers)
        latest, answer = answers[-1] if answers else (None, {})

        def finish(outcome, summary):
            return "finish", {"outcome": outcome, "summary": summary}, summary

        if latest is None:
            return "find_messages", {"order": order}, "I'll look for the lab's message."
        if "error" in answer and latest == "replay_message":
            return "read_result", {"mrn": last["read_message"]["mrn"], "order": order}, "I'll see what the record has."
        if "error" in answer and latest != "finish":
            return finish("handed_over", f"I couldn't finish this: {answer['error']}")
        if latest == "finish":
            return finish("handed_over", "The record doesn't have the result, so a person should look at this.")
        if latest == "find_messages":
            if not answer["messages"]:
                return finish("handed_over", "The lab hasn't sent a message for this order.")
            return "read_message", {"message_id": answer["messages"][0]["message_id"]}, "I'll read it."
        message = last["read_message"]
        if latest == "read_message" and message["status"] == "processed":
            return "read_result", {"mrn": message["mrn"], "order": order}, "It was processed. I'll check the record."
        if latest == "read_message":
            return "search_help", {"query": message["reason"]}, "I'll look up why it was rejected."
        if latest == "read_result":
            if not answer["results"]:
                return finish("handed_over", "The record doesn't have the result.")
            if "replay_message" in last:
                return finish("fixed", "The result is in the record now.")
            return finish("already_there", "The result was already in the record.")
        if latest == "replay_message":
            if answer["status"] != "processed":
                return finish("handed_over", f"The message was rejected again: {answer['reason']}")
            return "read_result", {"mrn": message["mrn"], "order": order}, "I'll check the record."
        if not message["reason"].partition(": ")[2].startswith("unknown test code"):
            return finish("handed_over", f"A person has to sort this out with the lab: {message['reason']}")
        matched = last.get("add_code_match", {}).get("matches", {})
        for test in message["tests"]:
            if test["standard_code"] or test["code"] in matched:
                continue
            fits = next((t for t in TESTS if test["unit"] == t.unit and is_name_of(test["name"], t)), None)
            if not fits:
                return finish("handed_over", f"Nothing shows which test the lab means by {test['code']}.")
            return "add_code_match", {
                "message_id": message["message_id"], "local_code": test["code"], "standard_code": fits.loinc,
                "reason": f"The lab calls it {test['name']}, in {test['unit']}.",
            }, "The name and unit fit a standard test."
        return "replay_message", {"message_id": message["message_id"]}, "The codes are matched, so I'll replay it."


def is_real(settings) -> bool:
    """Is a language model asked, or the script? `settings` as in make_model."""
    if settings.AGENT_MODEL_PROVIDER not in PROVIDERS:
        raise ValueError(f"AGENT_MODEL_PROVIDER has to be one of {', '.join(PROVIDERS)}")
    if settings.DEFAULT_LLM_MODE == "mock":
        return False
    return settings.AGENT_MODEL_PROVIDER == BEDROCK or bool(settings.HF_API_TOKEN)  # Bedrock needs no token


def make_model(settings, *, quick: bool = False) -> Model:
    """
    The model that the settings choose. The one place that decides.

    `settings` is anything with these attributes:
      AGENT_MODEL_PROVIDER  "huggingface" or "bedrock"
      DEFAULT_LLM_MODE      "mock" means the script, whichever the provider
      HF_API_TOKEN, AGENT_MODEL, AGENT_REASONING_EFFORT, HF_FALLBACK_PROVIDERS (comma-separated): for Hugging Face.
                            Without the token, the script
      BEDROCK_MODEL, BEDROCK_REGION, BEDROCK_ROLE_ARN ("" except on Google Cloud): for Bedrock
    With `quick`, for short texts that somebody waits for and can do without.
    """
    if not is_real(settings):
        return ScriptedModel()
    how = {"timeout": 8, "patient": False} if quick else {}
    if settings.AGENT_MODEL_PROVIDER == BEDROCK:
        from features.agents.bedrock import BedrockModel  # It needs this module

        return BedrockModel(settings.BEDROCK_MODEL, settings.BEDROCK_REGION, settings.BEDROCK_ROLE_ARN, **how)
    return HostedModel(settings.AGENT_MODEL, settings.HF_API_TOKEN, settings.AGENT_REASONING_EFFORT,
                       fallbacks=providers.listed(settings.HF_FALLBACK_PROVIDERS), **how)
