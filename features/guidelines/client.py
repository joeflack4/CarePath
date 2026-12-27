"""Calls the guideline search (service_guidelines/). The contract is in docs/design-guidelines.md."""
import asyncio
import logging
import time
from typing import Any, Dict, NamedTuple, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

from features.data_hub.client import IN_CLUSTER, LOCAL, MIN_KEY

logger = logging.getLogger(__name__)
AWAKE_SECONDS = 15 * 60  # After this long without an answer, the service may have stopped and have to start again
AWAKE_LIMIT = 50.0  # For a call to a running service. A question takes the longest: a model is asked several times
RETRY_SECONDS = 1.0

STARTING = "The guideline search did not answer in time. It may still be starting: try again in a minute."
FAILED = "The guideline search could not do that. Please try again in a minute."


class Access(NamedTuple):
    url: str
    app_key: str


def access(url: str, app_key: str) -> Optional[Access]:
    """What is needed to use the service, or None if it isn't set up. The log names what's wrong, never a value."""
    url, app_key = url.strip().rstrip("/"), app_key.strip()
    if not url and not app_key:
        return None
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not url or not app_key:
        problem = f"{'GUIDE_SERVICE_URL' if not url else 'GUIDE_APP_KEY'} not set"
    elif not host or parts.scheme != "https" and not (parts.scheme == "http" and (host in LOCAL or host.endswith(IN_CLUSTER))):
        problem = "GUIDE_SERVICE_URL needs https, except on this computer or inside a cluster"
    elif len(app_key) < MIN_KEY:
        problem = f"GUIDE_APP_KEY needs at least {MIN_KEY} characters"
    else:
        return Access(url, app_key)
    logger.error("The guideline search isn't used: %s", problem)
    return None


class GuideClient:
    def __init__(self, to: Access, timeout: float, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._to = to
        self._timeout = timeout  # For a first call, which may have to wait for the service to start
        self._http = httpx.AsyncClient(transport=transport)
        self._answered = float("-inf")
        self._on_cloud_run = (urlsplit(to.url).hostname or "").endswith(".run.app")

    async def close(self) -> None:
        await self._http.aclose()

    def _refused_by_cloud_run(self, answer: httpx.Response) -> bool:
        """While its instance starts, Cloud Run may refuse a waiting request with a page of its own. The service never saw it,
        so it's safe to send again. The service's own errors aren't HTML."""
        return self._on_cloud_run and answer.status_code in (429, 500) and "text/html" in answer.headers.get("content-type", "")

    async def ask(self, method: str, path: str, visitor: str,
                  params: Optional[Dict[str, Any]] = None, body: Optional[Dict[str, Any]] = None) -> Any:
        """One call, with our own headers only. A refusal of the service (4xx) keeps its words. Anything else is 502 or 503."""
        headers = {"Authorization": f"Bearer {self._to.app_key}", "X-Visitor": visitor}
        began = time.monotonic()
        limit = self._timeout if began - self._answered > AWAKE_SECONDS else min(AWAKE_LIMIT, self._timeout)
        while True:
            try:
                answer = await self._http.request(method, f"{self._to.url}{path}", headers=headers, params=params, json=body,
                                                  timeout=max(began + limit - time.monotonic(), 1))
            except httpx.TimeoutException:
                logger.warning("The guideline search did not answer in time")
                raise HTTPException(503, STARTING) from None
            except httpx.HTTPError as error:
                logger.warning("The guideline search can't be reached (%s)", type(error).__name__)
                raise HTTPException(502, FAILED) from None
            if not self._refused_by_cloud_run(answer):
                break
            limit = self._timeout
            if time.monotonic() + RETRY_SECONDS > began + limit:
                logger.warning("The guideline search did not start in time")
                raise HTTPException(503, STARTING)
            await asyncio.sleep(RETRY_SECONDS)
        status = answer.status_code
        if status < 500:
            self._answered = time.monotonic()
        try:
            data = answer.json()
        except ValueError:
            data = None
        if 200 <= status < 300 and data is not None:
            return data
        detail = data.get("detail") if isinstance(data, dict) else None
        # 401 and 403 are about our own key. Passed on, they would sign the person out of CarePath
        if 400 <= status < 500 and status not in (401, 403) and isinstance(detail, str):
            raise HTTPException(status, detail)
        logger.warning("The guideline search answered %s", status)
        raise HTTPException(503 if status in (429, 503) else 502, FAILED)
