"""Asks CarePath's own copy of MultiPaaS, the service that can run the clinic service agent's loop. See docs/design-agents.md."""
import asyncio
import logging
from typing import Any, Dict, NamedTuple, Optional
from urllib.parse import urlsplit

import httpx

from features.agents.model import ModelError

logger = logging.getLogger(__name__)
CLIENT = "carepath"  # CarePath's name there, and its only company
AGENT = "clinic_service"  # In agents/agents.json
WAITS = (0.5, 2, 5)  # Seconds before asking again
PATIENCE = 30  # Seconds for one answer, beside what we asked it to wait. It may have to start first
LOCAL = ("localhost", "127.0.0.1", "::1")
MIN_KEY = 32  # Characters. The service asks for as many
IN_CLUSTER = ".svc.cluster.local"  # A service of the same Kubernetes cluster. Its traffic stays inside it

Run = Dict[str, Any]


class Access(NamedTuple):
    url: str
    app_key: str  # We show this to the service
    pass_key: str  # It signs each tool call with this


class ServiceError(ModelError):
    """The service can't be used. The message is fit to show. `transient`: it may work again in a moment."""


def access(url: str, app_key: str, pass_key: str) -> Optional[Access]:
    """What is needed to use the service, or None for the built-in loop. The log names what's wrong, never a value."""
    given = {"AGENT_SERVICE_URL": url.strip().rstrip("/"), "AGENT_SERVICE_APP_KEY": app_key.strip(), "AGENT_SERVICE_PASS_KEY": pass_key.strip()}
    if not any(given.values()):
        return None
    missing = [name for name, value in given.items() if not value]
    parts = urlsplit(given["AGENT_SERVICE_URL"])
    if missing:
        problem = f"{', '.join(missing)} not set"
    elif parts.scheme != "https" and not (parts.scheme == "http" and (parts.hostname in LOCAL or (parts.hostname or "").endswith(IN_CLUSTER))):
        problem = "AGENT_SERVICE_URL needs https, except on this computer or inside a cluster"
    elif short := [name for name, value in list(given.items())[1:] if len(value) < MIN_KEY]:
        problem = f"{', '.join(short)} needs at least {MIN_KEY} characters"
    else:
        return Access(*given.values())
    logger.error("The agent service isn't used, so the built-in loop runs all cases: %s", problem)
    return None


class ServiceClient:
    def __init__(self, url: str, app_key: str, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._http = httpx.AsyncClient(base_url=url, transport=transport,
                                       headers={"Authorization": f"Bearer {app_key}", "X-Org-Id": CLIENT})

    async def close(self) -> None:
        await self._http.aclose()

    async def wake(self) -> None:
        """Have the service start if it's asleep, which takes 13 seconds. Somebody may be about to start a case."""
        try:
            await self._http.get("/api/health", timeout=PATIENCE)
        except httpx.HTTPError as error:
            logger.warning("The agent service didn't wake up (%s)", type(error).__name__)

    async def start(self, case: str, message: str, tools: Dict[str, str]) -> Run:
        """Start a case's run. Asking again returns the same run. `tools`: stricter modes than in the agents file."""
        body = {"request_id": f"case-{case}", "agent": AGENT, "user_id": case, "message": message, **({"tools": tools} if tools else {})}
        return (await self._ask("POST", "", json=body)).json()

    async def get(self, id: str, wait: float = 0) -> Run:
        """The run, as soon as it ends or needs a person, or after `wait` seconds."""
        return (await self._ask("GET", f"/{id}", wait)).json()

    async def look(self, id: str) -> Optional[Run]:
        """The run as it is now, or None if that didn't work at once."""
        try:
            return (await self._ask("GET", f"/{id}", waits=())).json()
        except ServiceError:
            return None

    async def decide(self, id: str, approval: str, approve: bool, by: str) -> Run:
        answer = await self._ask("POST", f"/{id}/decision", also=409, json={"approval_id": approval, "approve": approve, "by": by})
        # 409: it was decided already. That was us, if the first answer got lost
        return await self.get(id) if answer.status_code == 409 else answer.json()

    async def stop(self, id: str, wait: float = 5) -> Run:
        return (await self._ask("POST", f"/{id}/stop", wait, waits=(), json={"by": CLIENT})).json()

    async def _ask(self, method: str, path: str, wait: float = 0, waits=WAITS, also: int = 200, **more: Any) -> httpx.Response:
        for pause in (*waits, None):
            try:
                answer = await self._http.request(method, f"/v1/runs{path}", params={"wait": wait} if wait else None, timeout=PATIENCE + wait, **more)
                problem = answer.status_code
            except httpx.HTTPError as error:
                problem = type(error).__name__
            if problem in (200, also):
                return answer
            if isinstance(problem, int) and problem < 500 and problem != 429:
                logger.error("The agent service refused a request (%s)", problem)
                raise ServiceError("The agent service doesn't have this case any more" if problem == 404 and path
                                   else "The agent service didn't accept the case")
            if pause is None:
                logger.warning("The agent service can't be reached (%s)", problem)
                raise ServiceError("The agent service is busy. Please try again in a minute" if problem == 429
                                   else "The agent service did not answer", transient=True)
            await asyncio.sleep(pause)
        raise AssertionError
