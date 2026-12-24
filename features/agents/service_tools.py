"""
What MultiPaaS calls when its loop wants to use a tool of the clinic service agent: POST /agent-tools/{tool}.

No one signs in here, and the password of staging and UAT doesn't apply. A signed pass, good for a minute and for one call, protects it.
The pass says which case this is about. Nothing in the body does, because a model wrote that.
"""
import hashlib
import hmac
import json
import logging
from typing import Any, Awaitable, Callable, Dict, Optional, Tuple

import jwt
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from features.agents.desk import BY_NAME, NO_SUCH_MESSAGE, OTHER_PATIENT, OTHER_VALUE, Desk
from features.agents.runner import CASES, MULTIPAAS, fitting
from features.agents.service_client import CLIENT
from features.agents.service_steps import ASKS_NOW, OFF, PAUSED_NOW, REJECTED
from features.patient_record.record import PatientRecord
from service_db_api.db.base import DataStore

logger = logging.getLogger(__name__)
router = APIRouter()
MAX_BODY = 64 * 1024
CLOCKS = 5  # Seconds that the two clocks may differ
CLAIMS = ["exp", "iat", "iss", "aud", "org", "sub", "run", "tool", "key", "body_sha256"]

Answer = Dict[str, Any]


class Refused(Exception):
    """Nothing was changed. The service gives the model the message."""

    def __init__(self, why: str, status: int = 409):
        super().__init__(why)
        self.status = status


class Unknown(Exception):
    """Nobody knows whether it happened, so the service won't try it again."""


class AgentTools:
    def __init__(self, pass_key: str, record: Optional[PatientRecord], store: Optional[DataStore],
                 controls: Callable[[str], Awaitable[Dict[str, Any]]]):
        self._pass_key, self._record, self._store = pass_key, record, store
        self._controls = controls  # A visitor's switches, as they are now

    async def find(self, case_id: str) -> Tuple[Optional[Dict[str, Any]], PatientRecord, DataStore]:
        return await self._store.find_one(CASES, {"id": case_id}), self._record, self._store

    def read_pass(self, tool: str, header: str) -> Dict[str, Any]:
        """The pass's claims, if it's really the service's, for us, for this tool, and still good."""
        kind, _, token = header.partition(" ")
        try:
            claims = jwt.decode(token.strip(), self._pass_key, algorithms=["HS256"], audience=CLIENT, issuer="agent-service", leeway=CLOCKS,
                                options={"require": CLAIMS})
        except (jwt.PyJWTError, ValueError):
            raise Refused("Wrong pass", 401) from None
        if kind.lower() != "bearer" or claims["tool"] != tool or claims["org"] != CLIENT:
            raise Refused("Wrong pass", 401)
        return claims

    async def answer(self, tool: str, claims: Dict[str, Any], body: bytes) -> Answer:
        if not hmac.compare_digest(hashlib.sha256(body).hexdigest().encode(), str(claims["body_sha256"]).encode()):
            raise Refused("Wrong pass", 401)
        try:
            args = json.loads(body)["arguments"]
        except (ValueError, KeyError, TypeError, RecursionError):
            args = None
        if not isinstance(args, dict):
            raise Refused("Wrong request", 400)
        case, record, store = await self.find(claims["sub"])
        if not case or case.get("loop") != MULTIPAAS or case["state"] != "running" or case["run_id"] not in (None, claims["run"]):
            raise Refused("This case isn't running")
        rules, desk = await self._controls(case["visitor"]), Desk(record, store, case)
        if rules["paused"]:
            if tool == "evidence":  # A refusal here would only say that nothing could be checked
                return {"evidence": [{"check": "The agents are running", "ok": False, "detail": PAUSED_NOW}]}
            raise Refused(PAUSED_NOW)
        if tool == "check":
            found = await desk.confirm(case["matches"])  # All that anyone can know here
            return {"confirmed": found["confirmed"], "detail": found["detail"]}
        if tool == "evidence":
            wanted = fitting(BY_NAME["add_code_match"], args.get("arguments")) if args.get("tool") == "add_code_match" else None
            if not wanted:
                raise Refused("There is no evidence for this", 400)
            return {"evidence": await desk.evidence(wanted["message_id"], wanted["local_code"], wanted["standard_code"])}
        return await self._use(desk, tool, args, rules["tools"])

    async def _use(self, desk: Desk, name: str, args: Any, settings: Dict[str, str]) -> Answer:
        tool = BY_NAME.get(name) if name in settings else None
        args = fitting(tool, args) if tool else None
        if args is None:
            raise Refused("Wrong arguments" if tool else "Unknown tool", 400)
        # The service applied the switches as they were when the run began. These are the ones of now
        if settings[name] == "off":
            raise Refused(OFF)
        if settings[name] == "ask" and not _approved(desk.case, name, args) and not await desk.done_before(name, args):
            raise Refused(ASKS_NOW)
        if name == "draft_note_to_lab" and args["text"] in desk.case["notes_to_lab"]:
            return {"status": "saved with the case, for a person to send"}  # The same call again
        # A repeated change gets its first answer from the desk. Its key is the case and the change, so it holds for the pass's `key` too
        result, _ = await desk.run(name, args)
        for field, changed_by in (("matches", "add_code_match"), ("notes_to_lab", "draft_note_to_lab")):
            if name == changed_by:
                await desk.store.update_one(CASES, {"id": desk.case["id"]}, {field: desk.case[field]})
        if tool.risk not in ("medium", "high"):
            return result
        if result.get("status") == "rejected":
            raise Refused(f"{REJECTED}{result['reason']}")  # Not an answer to keep: after a match it may work
        if "error" in result:
            raise Refused(result["error"]) if result["error"].startswith((NO_SUCH_MESSAGE, OTHER_PATIENT, OTHER_VALUE)) else Unknown(result["error"])
        return result


def _approved(case: Dict[str, Any], name: str, args: Dict[str, str]) -> bool:
    """Did a person approve exactly this? The case says so, whatever the service thinks."""
    return any(step["kind"] == "approval" and step["approved"] and (step["tool"], step["args"]) == (name, args) for step in case["steps"])


async def _read(request: Request) -> bytes:
    body = b""
    async for part in request.stream():
        body += part
        if len(body) > MAX_BODY:
            raise Refused("Too long", 413)
    return body


@router.post("/agent-tools/{tool}", include_in_schema=False)
async def use_tool(tool: str, request: Request) -> JSONResponse:
    tools: Optional[AgentTools] = getattr(request.app.state, "agent_tools", None)
    status, answer = 200, None
    try:
        if not tools:
            raise Refused("Not found", 404)
        claims = tools.read_pass(tool, request.headers.get("authorization", ""))
        answer = await tools.answer(tool, claims, await _read(request))
    except Refused as no:
        status, answer = no.status, {"error": str(no)}
    except Unknown as error:
        status, answer = 504, {"error": str(error)}
    except Exception:  # The answer must be one that the service takes for "nobody knows"
        logger.exception("The agent service's call of a tool failed")
        status, answer = 500, {"error": "Something went wrong in the app"}
    return JSONResponse(answer, status, headers={"Cache-Control": "no-store"})
