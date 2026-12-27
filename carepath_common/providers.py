"""
Ask a hosted model through the Hugging Face router, and go to another provider of the same model when one is busy or gone.

For the chat and the agents.
"""
import asyncio
import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence

import httpx

logger = logging.getLogger(__name__)

URL = "https://router.huggingface.co/v1/chat/completions"
TRY_AGAIN = (429, 500, 502, 503, 504, 529)  # The provider is busy or down
REST_SECONDS = 60  # A provider that just failed is asked last for this long

_failed_at: Dict[str, float] = {}  # By "model:provider". Kept in memory, so each copy of the app learns for itself


def listed(names: str) -> List[str]:
    """The names in a comma-separated setting."""
    return [name.strip() for name in names.split(",") if name.strip()]


def at_providers(model: str, providers: Sequence[str]) -> List[str]:
    """The model as named, then the same model at each of the other providers."""
    name = model.partition(":")[0]
    return list(dict.fromkeys([model, *(f"{name}:{provider}" for provider in providers if provider)]))


def _resting(model: str) -> bool:
    return time.monotonic() - _failed_at.get(model, float("-inf")) < REST_SECONDS


def _body(response: httpx.Response) -> Dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _error_code(response: httpx.Response) -> str:
    """For the log. Never the provider's words, which may quote what was asked."""
    error = _body(response).get("error")
    code = error.get("code") or error.get("type") if isinstance(error, dict) else None
    return re.sub(r"[^\w.-]", "", str(code or "no code"))[:60]


def _gone(response: httpx.Response) -> bool:
    """This provider doesn't serve the model, so asking it again is no use."""
    error = _body(response).get("error")
    code = error.get("code") if isinstance(error, dict) else None
    return response.status_code == 404 or (response.status_code == 400 and code in ("model_not_supported", "model_not_found"))


def _busy(response: httpx.Response) -> bool:
    body = _body(response)  # The router can also report a provider's trouble with status 200
    return response.status_code in TRY_AGAIN or (response.status_code == 200 and "error" in body and not body.get("choices"))


async def ask(client: httpx.AsyncClient, body: Dict[str, Any], models: Sequence[str], *, waits: Sequence[float],
              attempt_seconds: float, total_seconds: float, lost: Optional[List[str]] = None) -> Optional[httpx.Response]:
    """
    Post the request for each model in turn, until one gives an answer that settles it.

    `waits` are the pauses before asking the same provider again. Returns the last response, which may be an error
    (also a status of 200 with an error in it), or None if the last provider asked didn't answer in time. `lost` gets the name of
    each one that didn't answer in time: it may bill for the call all the same.
    """
    deadline = time.monotonic() + total_seconds
    order = sorted(models, key=_resting)  # Those that just failed go last
    # One try is enough for a provider that was failing already, unless they all were
    once = {model for model in models if _resting(model)} if not all(map(_resting, models)) else set()
    response = None
    for model in order:
        for wait in (*waits, None):
            left = deadline - time.monotonic()
            if left <= 0:
                return response
            response = None
            try:
                response = await asyncio.wait_for(client.post(URL, json={**body, "model": model}),
                                                  min(attempt_seconds, left))
            except (asyncio.TimeoutError, httpx.TimeoutException):
                logger.warning("No answer in time from %s", model)
                if lost is not None:
                    lost.append(model)
                if len(order) > 1:  # Better to spend the time left on another provider
                    break
            except httpx.HTTPError as error:
                logger.warning("Could not reach %s: %s", model, type(error).__name__)
            else:
                if not _busy(response) and not _gone(response):
                    if response.status_code == 200:
                        _failed_at.pop(model, None)
                    return response
                logger.warning("%s answered %s (%s)", model, response.status_code, _error_code(response))
                if _gone(response):
                    break
            if wait is None or model in once:
                break
            await asyncio.sleep(min(wait, max(deadline - time.monotonic(), 0)))
        _failed_at[model] = time.monotonic()
    return response
