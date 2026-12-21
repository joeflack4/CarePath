"""The Apps page's API, and the apps themselves.

The apps are TypeScript, in /apps, and run in one Node process. This feature runs that process and passes
requests for /apps/<name>/ to it. See docs/apps.md.
"""
import logging
from contextlib import asynccontextmanager

import httpx
from fastapi import APIRouter, Request

from features.apps.config import settings
from features.apps.node import NodeProcess, RemoteNode
from features.apps.proxy import AppProxy
from features.apps.proxy import router as pages
from features.base import Feature

logger = logging.getLogger(__name__)

# Startup waits this long for Node, because Cloud Run gives little CPU between requests. CarePath starts without it
# after that.
START_SECONDS = 15

router = APIRouter()


@router.get("/status")
async def status(request: Request):
    """Whether the apps are running, and what the Apps page shows about them."""
    return {"available": False} if (found := await request.app.state.apps.status()) is None else {"available": True, **found}


@asynccontextmanager
async def lifespan(app):
    node = RemoteNode(settings.APPS_URL) if settings.APPS_URL else NodeProcess(settings)
    # Not an httpx client: that would keep one visitor's cookies and send them with everyone's requests
    async with httpx.AsyncHTTPTransport(limits=httpx.Limits(max_connections=50, keepalive_expiry=30)) as transport:
        app.state.apps = AppProxy(node, transport)
        runs_here = isinstance(node, NodeProcess) and settings.APPS_ENABLED
        if runs_here:
            node.start()
            if await node.url(START_SECONDS) is None:
                logger.error("The apps aren't ready yet. The rest of CarePath is starting without them.")
        try:
            yield
        finally:
            if runs_here:
                await node.stop()


feature = Feature("apps", router, lifespan, pages=pages)
