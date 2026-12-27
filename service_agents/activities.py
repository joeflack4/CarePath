"""
Everything that uses the network: one call of the model, and one call of an app's tool.

Temporal may run either of them again: after a failure that may pass, or if the worker stopped before it could say how it went.
"""
import hashlib
import json
import time
import uuid
from typing import Any, Dict

import httpx
import jwt
from temporalio import activity
from temporalio.exceptions import ApplicationError

from features.agents import model as models
from features.agents.model import ModelError
from service_agents.config import Settings

TOOL_TRIES = 3
PASS_SECONDS = 60
SCRIPTED = "scripted"  # The scripted model's name. The API calls it "mock", as the service on MultiPaaS does
MAY_PASS = (408, 429)  # The app did nothing, and asking again may work
UNSURE = (500, 502, 503, 504)  # A change may have happened. Asking again is safe: the app makes each change of a case once


class Activities:
    def __init__(self, settings: Settings, model: Any, transport: httpx.AsyncBaseTransport = None):
        self.settings, self.model = settings, model
        self.http = httpx.AsyncClient(timeout=20, transport=transport)

    async def close(self) -> None:
        await self.http.aclose()
        if close := getattr(self.model, "close", None):
            await close()

    @activity.defn(name="ask_model")
    async def ask_model(self, asked: Dict[str, Any]) -> Dict[str, Any]:
        """One call of the model. If its answer is lost on the way back, it's asked again and paid again: that's accepted."""
        try:
            reply = await self.model.reply(asked["messages"], asked["tools"])
        except ModelError as error:
            raise ApplicationError(str(error), type="ModelError", non_retryable=not error.transient) from None
        return {
            "text": reply.text, "calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in reply.calls],
            "tokens_in": reply.tokens_in, "tokens_out": reply.tokens_out, "cost_usd": reply.cost_usd,
            "model": "mock" if self.model.name == SCRIPTED else self.model.name,
        }

    @activity.defn(name="call_tool")
    async def call_tool(self, asked: Dict[str, Any]) -> Dict[str, Any]:
        """The app's answer: its status and body. Status 0: it couldn't be reached."""
        tool, run = asked["tool"], asked["run"]
        body = json.dumps({"arguments": asked["arguments"]}, sort_keys=True).encode()
        try:
            answer = await self.http.post(f"{self.settings.AGENTS_TOOLS_URL.rstrip('/')}/{tool}", content=body, headers={
                "Authorization": f"Bearer {self._pass(tool, body, asked['user'], run)}", "Content-Type": "application/json"})
            status, found = answer.status_code, answer.json()
            if not isinstance(found, dict):
                raise ValueError
        except httpx.HTTPError as error:
            status, found = 0, {"error": f"The app couldn't be reached ({type(error).__name__})"}
        except ValueError:  # Not the app's words, such as a proxy's page
            status, found = 502, {"error": "The app's answer couldn't be read"}
        if status in (0, *MAY_PASS, *UNSURE) and activity.info().attempt < TOOL_TRIES:
            raise ApplicationError(f"The app answered {status}", type="ToolError")
        return {"status": status, "body": found}

    def _pass(self, tool: str, body: bytes, user: str, run: str) -> str:
        """Good for one call and a minute. Its key is the same when the call is made again."""
        now = int(time.time())
        key = hashlib.sha256(f"{run}\n{tool}\n".encode() + body).hexdigest()
        return jwt.encode({
            "iss": "agent-service", "aud": self.settings.AGENTS_CLIENT, "iat": now, "exp": now + PASS_SECONDS, "jti": uuid.uuid4().hex,
            "org": self.settings.AGENTS_CLIENT, "sub": user, "run": run, "tool": tool, "key": key, "body_sha256": hashlib.sha256(body).hexdigest(),
        }, self.settings.AGENTS_PASS_KEY, algorithm="HS256")


def make_model(settings: Settings) -> Any:
    return models.make_model(settings)
