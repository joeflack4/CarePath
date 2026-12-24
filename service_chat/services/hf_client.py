"""Hugging Face Inference API clients for LLM generation."""
import json
import logging
import re
import time
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

import httpx

from carepath_common import providers
from service_chat.config import settings
from service_chat.services.rag_service import build_messages

logger = logging.getLogger(__name__)

SHORTENED_NOTE = "*This answer was shortened. Ask about one part of it to hear more.*"

# The end of a sentence: not the dot of a list number or of "e.g.", and followed by a space or the end
_SENTENCE_END = re.compile(r"(?<!^\d)(?<!^\d\d)(?<!e\.g)(?<!i\.e)(?<!\bDr)[.!?][\"'”’)*_]*(?=\s|$)", re.MULTILINE)
# A whole list item. It counts as an ending without punctuation, as long as another line follows it
_LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+\.)[ \t]+\S.*[^:\s](?=[ \t]*\n)", re.MULTILINE)


class ModelUnavailable(Exception):
    """No provider gave an answer that can be used."""


class Generated(NamedTuple):
    """What a model wrote, and what is known about who wrote it."""
    text: str
    model: str
    provider: Optional[str] = None  # Who served the model, if it's hosted
    cost_usd: Optional[float] = 0.0  # What the provider charged. None if it didn't say
    complete: bool = True  # False if it stopped at the length limit
    tokens_in: Optional[int] = None  # As the provider counted them
    tokens_out: Optional[int] = None
    tool_calls: tuple = ()  # What it wants looked up, if it was offered tools. Then `text` may be empty


def shorten_to_last_sentence(text: str) -> str:
    """For an answer that reached the length limit: drop the unfinished end, and say that it was shortened."""
    end = max((m.end() for pattern in (_SENTENCE_END, _LIST_ITEM) for m in pattern.finditer(text)), default=0)
    # With no full sentence at all, stop at the last whole word
    kept = text[:end].rstrip() if end else text.rsplit(None, 1)[0] + "…"
    if kept.count("**") % 2:
        kept += "**"
    return f"{kept}\n\n{SHORTENED_NOTE}"


async def generate_hosted(
    messages: List[Dict[str, str]], *, max_tokens: int, temperature: float,
    attempt_seconds: float, total_seconds: float, waits: Sequence[float] = (1,),
    tools: Optional[List[Dict[str, Any]]] = None, tool_choice: str = "auto"
) -> Generated:
    """
    Ask the hosted model, through the Hugging Face router (OpenAI-compatible).

    It asks the provider named in the model suffix, and others when that one is busy or gone.

    Raises:
        ModelUnavailable: If no provider gave an answer, or it can't be read
    """
    started = time.time()
    payload: Dict[str, Any] = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature}
    if settings.HF_REASONING_EFFORT:
        payload["reasoning_effort"] = settings.HF_REASONING_EFFORT
    if tools:  # The model's own tool calling. "none": it has to answer now
        payload["tools"], payload["tool_choice"] = tools, tool_choice

    models = providers.at_providers(settings.HF_CHAT_MODEL, providers.listed(settings.HF_FALLBACK_PROVIDERS))  # Each with its provider, as in "model:provider"
    headers = {"Authorization": f"Bearer {settings.HF_API_TOKEN}", "Content-Type": "application/json"}
    async with httpx.AsyncClient(headers=headers, timeout=attempt_seconds) as client:
        response = await providers.ask(client, payload, models, waits=waits,
                                       attempt_seconds=attempt_seconds, total_seconds=total_seconds)

    if response is None or response.status_code != 200:
        status = "no answer" if response is None else f"{response.status_code}: {response.text[:300]}"
        logger.error(f"No provider answered after {time.time() - started:.1f}s. Last: {status}")
        raise ModelUnavailable(f"No provider answered ({status})")
    try:
        result = response.json()
        choice = result["choices"][0]
        calls = tuple(choice["message"].get("tool_calls") or ()) if tools else ()
        content = choice["message"].get("content") if calls else choice["message"]["content"]
        text = (content or "" if calls else content).replace("\x00", "").strip()  # A database can't keep that character
        if any(not (call["id"] and isinstance(call["function"]["name"], str)) for call in calls):
            raise ValueError("A tool call without a name")
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        logger.error(f"The model's answer can't be read ({type(error).__name__}, {len(response.text)} characters)")
        raise ModelUnavailable("The model's answer can't be read") from error
    if not text and not calls:
        raise ModelUnavailable("The model's answer was empty")

    usage = result.get("usage") or {}
    model, _, asked = _model_asked(response).partition(":")
    provider = result.get("provider") or asked or None
    logger.info(
        f"{model} at {provider} answered in {time.time() - started:.1f}s (length={len(text)} chars, "
        f"finish_reason={choice.get('finish_reason')}, prompt_tokens={usage.get('prompt_tokens')}, "
        f"completion_tokens={usage.get('completion_tokens')}, cost={usage.get('cost')})"
    )
    return Generated(text, model, provider, usage.get("cost"), choice.get("finish_reason") != "length",
                     usage.get("prompt_tokens"), usage.get("completion_tokens"), calls)


def _model_asked(response: httpx.Response) -> str:
    """The "model:provider" that this response came from, which may be one of the fallbacks."""
    try:
        return json.loads(response.request.content)["model"]
    except (RuntimeError, ValueError, KeyError, TypeError):
        return settings.HF_CHAT_MODEL


async def generate_response_hosted(
    query: str, patient_summary: Dict[str, Any], messages: Optional[List[Dict[str, str]]] = None
) -> Generated:
    """
    Answer a question about a patient with the hosted model.

    Args:
        query: User's question
        patient_summary: Patient data from service_db_api
        messages: What the model gets, if it was worked out already. Without it, the question stands alone

    Raises:
        ModelUnavailable: If no provider gave an answer
    """
    said = await generate_hosted(
        messages or build_messages(query, patient_summary), max_tokens=settings.HF_MAX_NEW_TOKENS, temperature=settings.HF_TEMPERATURE,
        attempt_seconds=settings.HF_ATTEMPT_SECONDS, total_seconds=settings.HF_TIMEOUT_SECONDS,
    )
    return said if said.complete else said._replace(text=shorten_to_last_sentence(said.text))


def warmup_hf_model():
    """
    Warmup call for HuggingFace Router API.

    This is a synchronous function called during app startup.
    For Router API with providers like Together AI, warmup is less critical
    as the models are already hosted and ready.

    Does not block startup if warmup fails.
    """
    logger.info(f"HF Router API configured with model: {settings.HF_CHAT_MODEL}")
    logger.info("Router API models are provider-hosted and don't require warmup")
    logger.info("First request may take 1-2 seconds")
