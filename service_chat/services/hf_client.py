"""Hugging Face Inference API clients for LLM generation."""
import json
import logging
import re
import time
from typing import Any, Dict, List, NamedTuple, Optional, Sequence

import httpx

from carepath_common import providers
from service_chat.config import settings
from service_chat.services.rag_service import build_messages, build_prompt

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


def shorten_to_last_sentence(text: str) -> str:
    """For an answer that reached the length limit: drop the unfinished end, and say that it was shortened."""
    end = max((m.end() for pattern in (_SENTENCE_END, _LIST_ITEM) for m in pattern.finditer(text)), default=0)
    # With no full sentence at all, stop at the last whole word
    kept = text[:end].rstrip() if end else text.rsplit(None, 1)[0] + "…"
    if kept.count("**") % 2:
        kept += "**"
    return f"{kept}\n\n{SHORTENED_NOTE}"


async def generate_response_hf_smollm2(
    query: str,
    patient_summary: Dict[str, Any]
) -> str:
    """
    Generate a response using HF SmolLM2 via free HF Inference API.

    This function:
    - Builds a prompt using the RAG service
    - Calls the free HF Inference API endpoint
    - Returns the generated text

    Args:
        query: User's question
        patient_summary: Patient data from service_db_api

    Returns:
        str: LLM-generated response

    Raises:
        httpx.TimeoutException: If request times out
        httpx.HTTPStatusError: If API returns non-2xx status
        Exception: For other errors
    """
    start_time = time.time()

    # Build the prompt from RAG service
    prompt = build_prompt(query, patient_summary)
    logger.info(f"Built prompt for HF SmolLM2 API (length={len(prompt)} chars)")

    # Prepare request
    url = f"https://router.huggingface.co/hf-inference/models/{settings.HF_SMOLLM2_MODEL_ID}"
    headers = {
        "Authorization": f"Bearer {settings.HF_API_TOKEN}",
        "Content-Type": "application/json"
    }
    payload = {
        "inputs": prompt,
        "parameters": {
            "max_new_tokens": settings.HF_MAX_NEW_TOKENS,
            "temperature": settings.HF_TEMPERATURE,
            "return_full_text": False
        }
    }

    # Make request with timeout
    async with httpx.AsyncClient(timeout=settings.HF_TIMEOUT_SECONDS) as client:
        logger.info(f"Calling HF SmolLM2 API (model={settings.HF_SMOLLM2_MODEL_ID}, timeout={settings.HF_TIMEOUT_SECONDS}s)")

        try:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
        except httpx.TimeoutException as e:
            elapsed = time.time() - start_time
            logger.error(f"HF API timeout after {elapsed:.1f}s")
            raise Exception(f"Hugging Face API timed out after {elapsed:.1f}s. Try again or select a different model.")
        except httpx.HTTPStatusError as e:
            elapsed = time.time() - start_time
            logger.error(f"HF API returned {e.response.status_code}: {e.response.text}")

            # Provide helpful error messages
            if e.response.status_code == 401:
                raise Exception("Invalid Hugging Face API token. Please check your HF_API_TOKEN.")
            elif e.response.status_code == 404:
                raise Exception(f"Model '{settings.HF_SMOLLM2_MODEL_ID}' not found or not available on free tier.")
            elif e.response.status_code == 503:
                raise Exception(f"Model '{settings.HF_SMOLLM2_MODEL_ID}' is loading. Please wait a moment and try again.")
            elif e.response.status_code == 429:
                raise Exception("Hugging Face API rate limit exceeded. Please wait and try again.")
            else:
                raise Exception(f"Hugging Face API error ({e.response.status_code}): {e.response.text}")

    # Parse response
    try:
        result = response.json()

        # Handle different response formats
        if isinstance(result, list) and len(result) > 0:
            # Format: [{"generated_text": "..."}]
            generated_text = result[0].get("generated_text", "")
        elif isinstance(result, dict):
            # Format: {"generated_text": "..."}
            generated_text = result.get("generated_text", "")
        else:
            # Unexpected format
            logger.warning(f"Unexpected HF API response format: {type(result)}")
            generated_text = str(result)

        if not generated_text:
            raise Exception("Empty response from Hugging Face API")

        elapsed = time.time() - start_time
        logger.info(f"HF API response received in {elapsed:.1f}s (length={len(generated_text)} chars)")

        return generated_text.strip()

    except Exception as e:
        logger.error(f"Failed to parse HF API response: {e}")
        raise Exception(f"Failed to parse Hugging Face API response: {e}")


async def generate_hosted(
    messages: List[Dict[str, str]], *, max_tokens: int, temperature: float,
    attempt_seconds: float, total_seconds: float, waits: Sequence[float] = (1,)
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

    fallbacks = [name.strip() for name in settings.HF_FALLBACK_PROVIDERS.split(",")]
    models = providers.at_providers(settings.HF_CHAT_MODEL, fallbacks)  # Each with its provider, as in "model:provider"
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
        text = choice["message"]["content"].replace("\x00", "").strip()  # A database can't keep that character
    except (ValueError, KeyError, IndexError, TypeError, AttributeError) as error:
        logger.error(f"The model's answer can't be read: {response.text[:300]}")
        raise ModelUnavailable("The model's answer can't be read") from error
    if not text:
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
                     usage.get("prompt_tokens"), usage.get("completion_tokens"))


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
