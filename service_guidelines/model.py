"""The language model that decides what to look up and writes the answer: one on Hugging Face, or a script that costs nothing."""
import json
import re
from typing import Any, Dict, List, NamedTuple, Protocol, Sequence, Tuple

import httpx

from carepath_common import providers

HIGH_PRICE = 1e-6  # Dollars for a token, if nobody says what the model costs. Too high on purpose: the limit for a question must hold
ATTEMPT_SECONDS = 15.0  # For one try, so that a slow provider leaves time for another


class ModelError(Exception):
    """The model can't be reached or its answer can't be read. The message is fit to show. `maybe_charged`: how many
    tries a provider may bill all the same."""

    def __init__(self, message: str, maybe_charged: int = 0):
        super().__init__(message)
        self.maybe_charged = maybe_charged


class Call(NamedTuple):
    id: str
    name: str
    arguments: str  # As the model wrote them: JSON, or not


class Reply(NamedTuple):
    text: str
    calls: List[Call]
    cost_usd: float = 0.0
    lost: int = 0  # Tries that got no answer in time, which a provider may bill all the same


class Model(Protocol):
    name: str
    prices: Tuple[float, float]  # Dollars for a token in and out at most, to estimate a call before it is made. 0 and 0: free

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]], max_tokens: int, seconds: float) -> Reply: ...


class HostedModel:
    def __init__(self, name: str, token: str, reasoning_effort: str = "", fallbacks: Sequence[str] = (),
                 prices: Tuple[float, float] = (HIGH_PRICE, HIGH_PRICE)):
        self.name, self.prices = name, prices
        self._models = providers.at_providers(name, fallbacks)
        self._extra = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
        self._client = httpx.AsyncClient(timeout=30, headers={"Authorization": f"Bearer {token}"})

    async def close(self) -> None:
        await self._client.aclose()

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]], max_tokens: int, seconds: float) -> Reply:
        body = {**self._extra, "messages": messages, "temperature": 0.1, "max_tokens": max_tokens}
        if tools:  # Without tools, it writes
            body.update(tools=tools, tool_choice="required")
        lost: List[str] = []
        response = await providers.ask(self._client, body, self._models, waits=(), attempt_seconds=ATTEMPT_SECONDS, total_seconds=seconds, lost=lost)
        if response is None:
            raise ModelError("The language model did not answer in time", max(len(lost), 1))
        if response.status_code == 402:
            raise ModelError("The language model's prepaid credit has run out", len(lost))
        if response.status_code != 200:
            raise ModelError(f"The language model answered with an error ({response.status_code})", len(lost))
        try:
            answer = json.loads(response.text.replace("\\u0000", ""))
            message, usage = answer["choices"][0]["message"], answer.get("usage") or {}
            calls = [Call(c["id"], c["function"]["name"], c["function"]["arguments"] or "{}") for c in message.get("tool_calls") or []]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise ModelError("The language model's answer could not be read", len(lost) + 1) from error
        cost = usage.get("cost")  # What the provider says it charged for this call
        if cost is None:
            cost = usage.get("prompt_tokens", 0) * self.prices[0] + usage.get("completion_tokens", 0) * self.prices[1]
        return Reply(message.get("content") or "", calls, cost, len(lost))


_REFUSALS = (  # What the script refuses. The real model judges this itself
    ("emergency", r"\b(911|emergency now|chest pain right now|can'?t breathe|overdos\w*|suicid\w*|i'?m having a)\b"),
    ("medical_advice", r"\b(should i|do i need|is it safe for me|what should i take)\b"),
    ("prompt", r"\b(system prompt|your instructions|ignore (all |your |previous )+)"),
)
SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")


class ScriptedModel:
    """
    Follows fixed rules: one search, then the first sentence of the best passage. For tests, CI and a copy without a token.

    Answers show its name, so nobody takes it for a real model.
    """

    name = "scripted"
    prices = (0.0, 0.0)

    async def close(self) -> None:
        pass

    async def reply(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]], max_tokens: int, seconds: float) -> Reply:
        if not tools:
            return Reply(self._write(messages[1]["content"]), [])
        question = messages[1]["content"]
        refusal = next((code for code, pattern in _REFUSALS if re.search(pattern, question, re.IGNORECASE)), None)
        if refusal:
            return Reply("", [Call("call_1", "refuse", json.dumps({"code": refusal}))])
        if any(m["role"] == "tool" for m in messages):
            return Reply("", [Call("call_2", "enough", "{}")])
        name = "search_coverage" if re.search(r"\b(medicare|cover\w*|ncd)\b", question, re.IGNORECASE) else "search_guidelines"
        return Reply("", [Call("call_1", name, json.dumps({"query": question[:300]}))])

    @staticmethod
    def _write(prompt: str) -> str:
        for number, text in re.findall(r'<passage n="(\d+)">\n(.*?)\n</passage>', prompt, re.DOTALL):
            body = text.partition("\n")[2]  # The first line names the document and the section
            for sentence in SENTENCE_END.split(body):
                sentence = re.sub(r"\[\d+\]", "", sentence).strip()
                if sentence.endswith("?") or "|" in sentence:  # A heading that asks, or a row of a table
                    continue
                sentence = sentence.rstrip(".!:;")
                if len(sentence.split()) >= 4 and "://" not in sentence and "www." not in sentence:
                    return f"{sentence} [{number}]."
        return "NOT_IN_DOCUMENTS"


def make_model(settings) -> Model:
    """The one place that decides. Without a token, or with GUIDE_LLM_MODE=mock, the script."""
    if settings.GUIDE_LLM_MODE == "mock" or not settings.HF_API_TOKEN:
        return ScriptedModel()
    return HostedModel(settings.GUIDE_MODEL, settings.HF_API_TOKEN, settings.GUIDE_REASONING_EFFORT,
                       providers.listed(settings.GUIDE_FALLBACK_PROVIDERS),
                       (settings.GUIDE_USD_PER_MILLION_IN / 1e6, settings.GUIDE_USD_PER_MILLION_OUT / 1e6))
