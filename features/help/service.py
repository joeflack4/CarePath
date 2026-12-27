"""
Talks to the help part of our copy of MultiPaaS, and keeps its copy of the user guide up to date. See docs/help-assistant.md.

Only HTTP: the service's code isn't part of this repository.
"""
import asyncio
import logging
import time
from typing import Any, Dict, Optional

import httpx

from features.agents.service_client import CLIENT, PATIENCE
from features.help.pages import documents

logger = logging.getLogger(__name__)
STATIC_FILES = ("widget.js", "desk.js", "pages.js", "markdown.js")
CONFIG_SECONDS = 600  # How long what the robot shows is kept
OFF_SECONDS = 60  # And that the service has no help part, or didn't answer
STATIC_SECONDS = 600
RETRY_SECONDS = 30  # Between tries to send the guide
SEND_SECONDS = 140  # The service makes vectors of the whole guide before it answers


class Unreachable(Exception):
    pass


class HelpService:
    def __init__(self, url: str, app_key: str, transport: Optional[httpx.AsyncBaseTransport] = None):
        self._http = httpx.AsyncClient(base_url=url, transport=transport,
                                       headers={"Authorization": f"Bearer {app_key}", "X-Org-Id": CLIENT})
        self._docs = documents()
        if not self._docs:
            logger.error("The user guide isn't here, so none is sent to the help service")
        self.synced = self._docs is None
        self._sending: Optional[asyncio.Task] = None
        self._tried = float("-inf")
        self._config: Optional[Dict[str, Any]] = None  # None: no help part, as far as we know
        self._config_until = float("-inf")
        self._static: Dict[str, tuple] = {}

    @property
    def revision(self) -> Optional[str]:
        return self._docs and self._docs["revision"]

    async def close(self) -> None:
        if self._sending:
            self._sending.cancel()
            await asyncio.gather(self._sending, return_exceptions=True)
        await self._http.aclose()

    async def ask(self, method: str, path: str, *, timeout: float = PATIENCE, **more: Any) -> httpx.Response:
        """One request to /v1/help. Raises Unreachable if no answer came."""
        try:
            return await self._http.request(method, f"/v1/help{path}", timeout=timeout, **more)
        except httpx.HTTPError as error:
            logger.warning("The help service can't be reached (%s)", type(error).__name__)
            raise Unreachable from error

    async def config(self) -> Optional[Dict[str, Any]]:
        """What the robot shows, or None while there is no help to give."""
        if time.monotonic() < self._config_until:
            return self._config
        try:
            answer = await self.ask("GET", "/config")
            if answer.status_code == 200:
                self._config = answer.json()
                self._config_until = time.monotonic() + CONFIG_SECONDS
                if self._docs and (self._config.get("docs") or {}).get("revision") != self.revision:
                    self.synced = False  # The database is new, or an older copy of the app wrote to it
                    self.send_docs_soon()
                return self._config
            if answer.status_code < 500 and answer.status_code != 429:
                self._config = None  # No help part, or not for us
        except (Unreachable, ValueError):
            pass
        self._config_until = time.monotonic() + OFF_SECONDS
        return self._config

    def send_docs_soon(self) -> None:
        """In the background, if the guide may not be there and no try is under way or just failed."""
        if self.synced or (self._sending and not self._sending.done()) or time.monotonic() - self._tried < RETRY_SECONDS:
            return
        self._tried = time.monotonic()
        self._sending = asyncio.create_task(self.send_docs())

    async def send_docs(self) -> None:
        """Send the guide, unless this revision is there already."""
        try:
            there = await self.ask("GET", "/docs")
            if there.status_code != 200:
                logger.info("The user guide wasn't sent: the help service answered %s", there.status_code)
                return
            if there.json().get("revision") != self.revision:
                answer = await self.ask("PUT", "/docs", json=self._docs, timeout=SEND_SECONDS)
                if answer.status_code != 200:
                    logger.error("The help service didn't take the user guide (%s)", answer.status_code)
                    return
                logger.info("Sent the user guide to the help service, revision %s", self.revision)
                self._config_until = float("-inf")  # Its count of pages has changed
            self.synced = True
        except (Unreachable, ValueError):
            logger.warning("The user guide wasn't sent. It's tried again with a later request")

    async def static(self, name: str) -> Optional[bytes]:
        """One of the service's scripts, kept in memory. An old copy serves while the service can't be asked."""
        kept = self._static.get(name)
        if kept and time.monotonic() < kept[1]:
            return kept[0]
        try:
            answer = await self.ask("GET", f"/static/{name}")
        except Unreachable:
            return kept and kept[0]
        if answer.status_code != 200:
            return kept and kept[0]
        self._static[name] = (answer.content, time.monotonic() + STATIC_SECONDS)
        return answer.content
