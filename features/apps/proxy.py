"""Passes requests for /apps/<name>/ to Node.

The destination is fixed and only these apps' paths are passed on, so this can't be used to reach anything else.
"""
import logging
from html import escape
from typing import Optional

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from starlette.background import BackgroundTask

logger = logging.getLogger(__name__)

APPS = ("growth-chart", "lab-feed")
MAX_BODY_BYTES = 64 * 1024
WAIT_SECONDS = 10  # How long a visitor waits while Node is restarting

REQUEST_HEADERS = {
    "accept", "accept-language", "authorization", "content-type", "cookie", "host", "if-modified-since",
    "if-none-match", "range", "user-agent", "x-forwarded-proto",
}
# These describe one connection, not the response
CONNECTION_HEADERS = {
    b"connection", b"date", b"keep-alive", b"proxy-authenticate", b"proxy-connection", b"server", b"te", b"trailer",
    b"transfer-encoding", b"upgrade",
}

router = APIRouter(include_in_schema=False)


class AppProxy:
    def __init__(self, node, transport: httpx.AsyncHTTPTransport):
        self._node = node
        self._transport = transport

    async def _send(self, method: str, url: httpx.URL, headers=(), body: bytes = b"") -> httpx.Response:
        request = httpx.Request(
            method, url, headers=list(headers), content=body or None,
            extensions={"timeout": httpx.Timeout(30, connect=3).as_dict()},
        )
        return await self._transport.handle_async_request(request)

    async def status(self) -> Optional[dict]:
        url = await self._node.url(timeout=0.1)
        if url is None:
            return None
        try:
            response = await self._send("GET", httpx.URL(f"{url}/status"))
            try:
                await response.aread()
            finally:
                await response.aclose()
            return response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            return None

    async def forward(self, request: Request) -> Response:
        body = b""
        async for chunk in request.stream():
            body += chunk
            if len(body) > MAX_BODY_BYTES:
                return JSONResponse({"error": "payload_too_large"}, status_code=413)

        url = await self._node.url(timeout=WAIT_SECONDS)
        if url is None:
            return unavailable(request)
        # The path exactly as the browser sent it. It only replaces the path, never the host.
        target = request.scope.get("raw_path") or request.url.path.encode()
        if query := request.scope["query_string"]:
            target += b"?" + query
        headers = [(k, v) for k, v in request.headers.items() if k in REQUEST_HEADERS]
        try:
            upstream = await self._send(request.method, httpx.URL(url).copy_with(raw_path=target), headers, body)
        except httpx.HTTPError as error:
            logger.warning("An app didn't answer: %r", error)
            return unavailable(request)

        response = StreamingResponse(
            upstream.aiter_raw(), status_code=upstream.status_code, background=BackgroundTask(upstream.aclose)
        )
        # The raw list keeps repeated headers, such as several Set-Cookie
        response.raw_headers = [
            (k.lower(), v) for k, v in upstream.headers.raw if k.lower() not in CONNECTION_HEADERS
        ]
        return response


def unavailable(request: Request) -> Response:
    message = "This app isn't running right now. It restarts by itself, so try again in a moment."
    headers = {"Retry-After": "5", "Cache-Control": "no-store"}
    if "text/html" not in request.headers.get("accept", ""):
        return JSONResponse({"error": "app_unavailable", "message": message}, status_code=503, headers=headers)
    page = (
        '<!doctype html><html lang="en"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1"><title>App not running</title>'
        f'<h1>App not running</h1><p>{escape(message)}</p><p><a href="">Try again</a></p>'
    )
    return HTMLResponse(page, status_code=503, headers=headers)


def add_app(name: str) -> None:
    @router.get(f"/{name}")
    async def add_slash():
        return RedirectResponse(f"/apps/{name}/", status_code=307)

    @router.api_route(f"/{name}/{{path:path}}", methods=["GET", "HEAD", "POST"])
    async def forward(request: Request):
        return await request.app.state.apps.forward(request)


for app_name in APPS:
    add_app(app_name)
