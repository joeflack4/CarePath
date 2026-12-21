"""Starts, watches and stops the Node process that runs the apps."""
import asyncio
import contextlib
import json
import logging
import os
import time
from typing import Optional

from features.apps.config import Settings

logger = logging.getLogger(__name__)

STOP_SECONDS = 5
HEALTHY_SECONDS = 60  # A process that lived this long gets a fresh start: no growing delay


class NodeProcess:
    """One Node process, restarted when it exits. CarePath keeps running whatever happens to it."""

    def __init__(self, settings: Settings, max_delay: float = 30):
        self._settings = settings
        self._max_delay = max_delay
        self._process: Optional[asyncio.subprocess.Process] = None
        self._task: Optional[asyncio.Task] = None
        self._ready = asyncio.Event()
        self._url = ""

    @property
    def pid(self) -> Optional[int]:
        return self._process.pid if self._process else None

    async def url(self, timeout: float) -> Optional[str]:
        """The address of the running process, or None if it isn't ready in time."""
        if self._task is None:  # Switched off
            return None
        with contextlib.suppress(TimeoutError, asyncio.TimeoutError):
            await asyncio.wait_for(self._ready.wait(), timeout)
            return self._url
        return None

    def start(self) -> None:
        self._task = asyncio.create_task(self._keep_running())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _keep_running(self) -> None:
        delay = 0.5
        while True:
            started = time.monotonic()
            try:
                code = await self._run_once()
                logger.error("The apps' Node process exited with code %s", code)
            except OSError as error:  # Node isn't installed
                logger.error("The apps can't start: %s", error)
            if time.monotonic() - started > HEALTHY_SECONDS:
                delay = 0.5
            logger.info("Restarting the apps in %ss", delay)
            await asyncio.sleep(delay)
            delay = min(delay * 2, self._max_delay)

    async def _run_once(self) -> Optional[int]:
        settings = self._settings
        self._process = process = await asyncio.create_subprocess_exec(
            "node", f"--max-old-space-size={settings.NODE_HEAP_MB}", "--max-semi-space-size=2",
            "--disable-warning=ExperimentalWarning", settings.APPS_SERVER,
            stdin=asyncio.subprocess.PIPE,  # Closes if this process dies, which stops Node
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,  # Ctrl+C reaches only this process, which then stops Node in order
            env=self._environment(),
        )
        try:
            # Reading until the end keeps the pipe from filling up
            async for raw in process.stdout:
                self._handle_line(raw.decode(errors="replace").rstrip())
            return await process.wait()
        finally:
            self._ready.clear()
            await asyncio.shield(self._end(process))

    def _handle_line(self, line: str) -> None:
        if line.startswith('{"ready":true'):
            self._url = f"http://127.0.0.1:{json.loads(line)['port']}"
            self._ready.set()
            logger.info("The apps are ready at %s", self._url)
        elif line:
            logger.info("[node] %s", line)

    async def _end(self, process: asyncio.subprocess.Process) -> None:
        if process.returncode is not None:
            return
        with contextlib.suppress(ProcessLookupError):
            process.terminate()
            try:
                await asyncio.wait_for(process.wait(), STOP_SECONDS)
            except (TimeoutError, asyncio.TimeoutError):
                process.kill()
                await process.wait()

    def _environment(self) -> dict[str, str]:
        """Only what Node needs. CarePath's own environment holds tokens and database passwords."""
        settings = self._settings
        env = {
            "PATH": os.environ.get("PATH", ""),
            "NODE_ENV": "production",
            "APPS_STOP_WITH_PARENT": "1",
            "APP_URL": settings.APP_URL,
            "CAREPATH_URL": settings.CAREPATH_URL,
            "MLLP_PORT": str(settings.internal_port(settings.MLLP_PORT, 1)),
            "APPS_PORT": str(settings.internal_port(settings.APPS_PORT, 2)),
        }
        if settings.PORT:
            env["PORT"] = str(settings.PORT)
        return env


class RemoteNode:
    """A Node service that something else runs."""

    def __init__(self, url: str):
        self._url = url.rstrip("/")

    async def url(self, timeout: float) -> Optional[str]:
        return self._url
