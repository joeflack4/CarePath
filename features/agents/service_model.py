"""
The scripted model, for the agent service: POST /agent-model/chat/completions, as OpenAI's API has it.

Where the app has no real model (staging, or a computer), the service can ask this one. So a whole case goes through the real service
and costs nothing. Its own mock model can't do that: it follows fixed steps, and order numbers are random.
"""
import hmac
import json
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from features.agents.model import ScriptedModel

router = APIRouter()
MAX_BODY = 1024 * 1024
NAME = ScriptedModel.name


class ModelForService:
    def __init__(self, key: str):
        self._key, self._model = key, ScriptedModel()

    def knows(self, header: str) -> bool:
        kind, _, key = header.partition(" ")
        return kind.lower() == "bearer" and hmac.compare_digest(key.strip().encode(), self._key.encode())

    async def answer(self, asked: Dict[str, Any]) -> Dict[str, Any]:
        reply = await self._model.reply([_readable(message) for message in asked["messages"]], asked["tools"])
        calls = [{"id": f"call_{uuid.uuid4().hex}", "type": "function", "function": {"name": c.name, "arguments": _for_service(c.name, c.arguments)}}
                 for c in reply.calls]
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex}", "object": "chat.completion", "created": int(time.time()), "model": NAME,
            "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": reply.text, "tool_calls": calls}}],
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cost": 0},
        }


def _readable(message: Dict[str, Any]) -> Dict[str, Any]:
    """What a tool answered is JSON, but the service says some refusals in plain words."""
    if message["role"] != "tool":
        return message
    try:
        if isinstance(json.loads(message["content"]), dict):
            return message
    except ValueError:
        pass
    return {**message, "content": json.dumps({"error": message["content"]})}


def _for_service(name: str, arguments: str) -> str:
    """The service has its own "finish", which calls the summary the answer."""
    if name != "finish":
        return arguments
    args = json.loads(arguments)
    return json.dumps({"outcome": args["outcome"], "answer": args["summary"]})


async def _read(request: Request) -> Optional[Dict[str, Any]]:
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            return None
    return json.loads(body)


@router.post("/agent-model/chat/completions", include_in_schema=False)
async def complete(request: Request) -> JSONResponse:
    model: Optional[ModelForService] = getattr(request.app.state, "agent_model", None)
    if not model:
        return _error(404, "Not found")
    if not model.knows(request.headers.get("authorization", "")):  # Before anything is read
        return _error(401, "Wrong key")
    try:
        asked = await _read(request)
        if asked is None:
            return _error(413, "Too long")
        return JSONResponse(await model.answer(asked), headers={"Cache-Control": "no-store"})
    except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
        return _error(400, "Wrong request")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": {"message": message}}, status, headers={"Cache-Control": "no-store"})
