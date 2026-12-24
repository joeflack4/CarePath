"""
A password in front of everything that staging and UAT serve: the page, its files and every API address.

The live site has none. HTTP Basic, with any user name. The one exception is the agent service's own calls (KEYED). See docs/deploy-cloudrun.md.
"""
import base64
import binascii
import hashlib
import hmac
import re
import time
from collections import deque
from typing import Deque, Dict

import httpx
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from carepath_common.limits import client_address

GATED = ("staging", "uat")
OPEN = ("", "production")
MIN_PASSWORD = 16
MAX_WRONG = 10  # Wrong passwords from one address before it must wait
WRONG_SECONDS = 300
# The agent service calls these (POST). The routes check its signed pass or its key
KEYED = re.compile(r"/agent-tools/[a-z_]{1,60}|/agent-model/chat/completions")
IN_PROCESS = "carepath.in_process"  # Set on the app's own calls to itself. Nothing from the network can set it


def checked_password(environment: str, password: str) -> str:
    """
    The password that the environment asks for, or "" for an open one.

    Raises, so that the app doesn't start, rather than serve a closed environment to everyone.
    """
    if environment in OPEN:
        return ""
    if environment not in GATED:
        raise RuntimeError(f"ENVIRONMENT must be one of {', '.join(GATED)}, or empty for the live site")
    password = password.strip()  # A secret may end with a line break
    if len(password) < MIN_PASSWORD:
        raise RuntimeError(f"{environment} needs GATE_PASSWORD, with at least {MIN_PASSWORD} characters")
    return password


def in_process(app) -> httpx.AsyncBaseTransport:
    """A transport for the app's requests to itself, which have already passed the gate."""

    async def marked(scope, receive, send):
        await app({**scope, IN_PROCESS: True}, receive, send)

    return httpx.ASGITransport(app=marked)


def _sent_password(header: str) -> str:
    try:
        return base64.b64decode(header, validate=True).decode().partition(":")[2]
    except (binascii.Error, UnicodeDecodeError):
        return ""


class Gate:
    """ASGI middleware. Add it last, so that it's asked first."""

    def __init__(self, app, password: str, name: str, trust_forwarded: bool = False):
        self.app = app
        self._expected = hashlib.sha256(password.encode()).digest()  # Same length whatever is sent
        self._challenge = {"WWW-Authenticate": f'Basic realm="CarePath {name}", charset="UTF-8"'}
        self._trust_forwarded = trust_forwarded
        self._wrong: Dict[str, Deque[float]] = {}

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan" or scope.get(IN_PROCESS):
            return await self.app(scope, receive, send)
        if scope["type"] != "http":  # The app has no websockets
            return await send({"type": "websocket.close", "code": 1008})
        if scope["method"] == "POST" and KEYED.fullmatch(scope["path"]):
            return await self.app(scope, receive, send)
        refusal = self._refusal(Request(scope))
        if refusal:
            return await refusal(scope, receive, send)

        # The app reads this header too, as a session. It must behave as on the live site, so it never sees the password
        scope = {**scope, "headers": [(name, value) for name, value in scope["headers"] if name != b"authorization"]}

        async def unlisted(message):
            if message["type"] == "http.response.start":
                message["headers"] = [*message.get("headers", []), (b"x-robots-tag", b"noindex, nofollow")]
            await send(message)

        await self.app(scope, receive, unlisted)

    def _refusal(self, request: Request):
        """The response to turn the request away with, or None to let it in."""
        now = time.monotonic()
        self._wrong = {who: times for who, times in self._wrong.items() if times[-1] > now - WRONG_SECONDS}
        who = client_address(request, self._trust_forwarded)
        times = self._wrong.get(who, deque())
        while times and times[0] <= now - WRONG_SECONDS:
            times.popleft()
        headers = {"X-Robots-Tag": "noindex, nofollow", "Cache-Control": "no-store"}
        if len(times) >= MAX_WRONG:
            return PlainTextResponse("Too many wrong passwords. Please wait a few minutes.", 429,
                                     {**headers, "Retry-After": str(WRONG_SECONDS)})
        kind, _, value = request.headers.get("authorization", "").partition(" ")
        if kind.lower() == "basic":
            sent = hashlib.sha256(_sent_password(value.strip()).encode()).digest()
            if hmac.compare_digest(sent, self._expected):
                return None
            times.append(now)
            self._wrong[who] = times
        return PlainTextResponse("This copy of CarePath needs a password.", 401, {**headers, **self._challenge})
