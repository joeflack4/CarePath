"""Calls the data hub (service_hub/). The contract is in docs/design-data-hub.md."""
import asyncio
import base64
import json
import logging
import time
from typing import Any, Dict, NamedTuple, Optional
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException

logger = logging.getLogger(__name__)
LOCAL = ("localhost", "127.0.0.1", "::1")
IN_CLUSTER = ".svc.cluster.local"  # A service of the same Kubernetes cluster. Its traffic stays inside it
MIN_KEY = 32  # Characters. The hub asks for as many
AWAKE_SECONDS = 15 * 60  # After this long without an answer, the hub may have stopped and have to start again
METADATA = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
RETRY_SECONDS = 1.0
EARLY = 5 * 60  # A new Google token this long before the old one expires

STARTING = "The data hub did not answer in time. It may still be starting: try again in a minute."
FAILED = "The data hub could not do that. Please try again in a minute."


class Access(NamedTuple):
    url: str
    app_key: str


def access(url: str, app_key: str) -> Optional[Access]:
    """What is needed to use the hub, or None if it isn't set up. The log names what's wrong, never a value."""
    url, app_key = url.strip().rstrip("/"), app_key.strip()
    if not url and not app_key:
        return None
    parts = urlsplit(url)
    host = parts.hostname or ""
    if not url or not app_key:
        problem = f"{'HUB_URL' if not url else 'HUB_APP_KEY'} not set"
    elif not host or parts.scheme != "https" and not (parts.scheme == "http" and (host in LOCAL or host.endswith(IN_CLUSTER))):
        problem = "HUB_URL needs https, except on this computer or inside a cluster"
    elif len(app_key) < MIN_KEY:
        problem = f"HUB_APP_KEY needs at least {MIN_KEY} characters"
    else:
        return Access(url, app_key)
    logger.error("The data hub isn't used: %s", problem)
    return None


class HubClient:
    def __init__(self, to: Access, timeout: float, start_timeout: float, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._to = to
        self._timeout = timeout
        self._start_timeout = start_timeout
        self._http = httpx.AsyncClient(transport=transport)
        self._answered = float("-inf")
        self._token = ("", 0.0)  # Google's identity token, and when to ask for the next one
        parts = urlsplit(to.url)
        # On Cloud Run, Google lets only CarePath's own identity in
        self._audience = f"{parts.scheme}://{parts.netloc}" if (parts.hostname or "").endswith(".run.app") else None

    async def close(self) -> None:
        await self._http.aclose()

    async def _identity(self) -> str:
        token, until = self._token
        if time.time() < until:
            return token
        try:
            answer = await self._http.get(METADATA, params={"audience": self._audience},
                                          headers={"Metadata-Flavor": "Google"}, timeout=10)
            answer.raise_for_status()
            token = answer.text.strip()
            claims = token.split(".")[1]
            until = json.loads(base64.urlsafe_b64decode(claims + "=" * (-len(claims) % 4)))["exp"] - EARLY
        except (httpx.HTTPError, IndexError, KeyError, TypeError, ValueError) as error:
            logger.error("No identity token for the data hub (%s)", type(error).__name__)
            raise HTTPException(503, FAILED) from None
        self._token = (token, until)
        return token

    def _refused_by_google(self, answer: httpx.Response) -> bool:
        """While its instance starts, Cloud Run lets a request wait for some 10 to 20 seconds, and then refuses it with a page of its
        own. The hub never saw that request, so it's safe to send again. The hub's own errors aren't HTML."""
        return bool(self._audience) and answer.status_code in (429, 500) and "text/html" in answer.headers.get("content-type", "")

    async def ask(self, method: str, path: str, workspace: str, user: str,
                  params: Optional[Dict[str, Any]] = None, body: Optional[Dict[str, Any]] = None) -> Any:
        """One call, with our own headers only. A refusal of the hub (4xx) keeps its words. Anything else is 502 or 503."""
        headers = {"Authorization": f"Bearer {self._to.app_key}", "X-Workspace": workspace, "X-User": user}
        if self._audience:
            headers["X-Serverless-Authorization"] = f"Bearer {await self._identity()}"
        began = time.monotonic()
        limit = self._start_timeout if began - self._answered > AWAKE_SECONDS else self._timeout
        while True:
            try:
                answer = await self._http.request(method, f"{self._to.url}{path}", headers=headers, params=params, json=body,
                                                  timeout=max(began + limit - time.monotonic(), 1))
            except httpx.TimeoutException:
                logger.warning("The data hub did not answer in time")
                raise HTTPException(503, STARTING) from None
            except httpx.HTTPError as error:
                logger.warning("The data hub can't be reached (%s)", type(error).__name__)
                raise HTTPException(502, FAILED) from None
            if not self._refused_by_google(answer):
                break
            limit = self._start_timeout
            if time.monotonic() + RETRY_SECONDS > began + limit:
                logger.warning("The data hub did not start in time")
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
        logger.warning("The data hub answered %s", status)
        raise HTTPException(503 if status in (429, 503) else 502, FAILED)
