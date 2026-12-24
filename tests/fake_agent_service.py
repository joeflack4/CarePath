"""A small stand-in for MultiPaaS, because CI can't have the real one. It keeps to its API (docs/api.md there), its rules and its words."""
import asyncio
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone

import httpx
import jwt

from features.agents.service_file import content

APP_KEY, PASS_KEY = "app-key-for-tests-0123456789-0123456789", "pass-key-for-tests-0123456789-0123456789"
SPEC = content()["agents"]["clinic_service"]
FILE = {tool["name"]: tool for tool in SPEC["tools"]}


def make_pass(tool, body, sub, run="r" * 32, key=PASS_KEY, algorithm="HS256", without=(), **changes):
    now = int(time.time())
    claims = {"iss": "agent-service", "aud": "carepath", "iat": now, "exp": now + 60, "jti": "1", "org": "carepath", "sub": sub, "run": run,
              "tool": tool, "key": "k", "body_sha256": hashlib.sha256(body).hexdigest(), **changes}
    return jwt.encode({name: value for name, value in claims.items() if name not in without}, key, algorithm=algorithm)


class FakeService:
    def __init__(self, model):
        self.model, self.app = model, None  # The app with /agent-tools is set later
        self.runs, self.tasks, self.asked, self.troubles = {}, {}, [], []
        self.woken, self.version = 0, SPEC["version"]
        self.before_tool = None  # An async function of the tool's name, to change something in the middle of a run
        self.transport = httpx.MockTransport(self.answer)

    # Its API

    async def answer(self, request):
        if request.url.path == "/api/health":
            self.woken += 1
            return httpx.Response(200)
        path, body = request.url.path.removeprefix("/v1/runs").strip("/"), json.loads(request.content or b"{}")
        self.asked.append((request.method, path.partition("/")[2] or ("run" if path else "start"), body))
        assert request.headers["authorization"] == f"Bearer {APP_KEY}" and request.headers["x-org-id"] == "carepath"
        trouble = self.troubles.pop(0) if self.troubles else None
        if isinstance(trouble, int):
            return httpx.Response(trouble)
        response = await self._answer(path, body, float(request.url.params.get("wait", 0)))
        if trouble:  # It did what was asked, but the answer got lost
            raise trouble
        return response

    async def _answer(self, path, body, wait):
        id, _, what = path.partition("/")
        if not id:
            run = next((r for r in self.runs.values() if r["request_id"] == body["request_id"]), None) or self._start(body)
            id = run["id"]
        run = self.runs.get(id)
        if not run:
            return httpx.Response(404)
        if what == "decision":
            if run["status"] != "waiting_for_approval" or run["approval"]["id"] != body["approval_id"]:
                return httpx.Response(409)
            self._go(run, (body["approve"], body["by"]))
        if what == "stop" and run["status"] == "waiting_for_approval":
            run.update(status="stopped", reason=f"Stopped by {body['by']}", approval=None)
        elif what == "stop":
            run["stop"] = True
        if wait:
            await asyncio.wait({self.tasks[id]}, timeout=wait)
        return httpx.Response(200, json={k: v for k, v in run.items() if k not in ("messages", "call", "stop")})

    # Its loop

    def _start(self, body):
        assert set(body) <= {"request_id", "agent", "user_id", "message", "tools"} and body["agent"] == "clinic_service"
        assert set(body.get("tools", {})) <= set(FILE) and set(body.get("tools", {}).values()) <= {"ask", "off"}
        run = {"id": uuid.uuid4().hex, "request_id": body["request_id"], "user_id": body["user_id"], "tools": body.get("tools", {}),
               "agent_version": self.version,
               "model": "mock", "status": "running", "reason": None, "outcome": None, "answer": None, "refused_claims": 0, "approval": None,
               "steps": [], "model_calls": 0, "cost_usd": 0.0, "created_at": self._now(), "stop": False, "call": None,
               "messages": [{"role": "system", "content": SPEC["instructions"]}, {"role": "user", "content": body["message"]}]}
        self.runs[run["id"]] = run
        self._go(run)
        return run

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    def _go(self, run, decision=None):
        run["status"] = "running"
        self.tasks[run["id"]] = asyncio.create_task(self._work(run, decision))

    def _step(self, run, **details):
        run["steps"].append({"n": len(run["steps"]) + 1, "at": self._now(), **details})

    async def _work(self, run, decision):
        if decision:
            (approve, by), asked = decision, run["approval"]
            run["approval"] = None
            self._step(run, kind="approval", tool=asked["tool"], arguments=asked["arguments"], evidence=asked["evidence"], approved=approve, by=by,
                       rule="This tool is set to ask, so a person decides")
            result = await self._use(run, asked["tool"], asked["arguments"], "Allowed: a person approved it") if approve \
                else {"error": "A person refused this. Don't ask for it again"}
            self._tell(run, result)
        while run["status"] == "running":
            await asyncio.sleep(0)
            if run["stop"]:
                run.update(status="stopped", reason="Stopped on request")
                return
            reply = await self.model.reply(run["messages"], [{"function": {"name": name}} for name in (*FILE, "finish")])
            run["model_calls"] += 1
            run["cost_usd"] = round(run["cost_usd"] + reply.cost_usd, 8)
            self._step(run, kind="model", tokens_in=1, tokens_out=1, cost_usd=reply.cost_usd, text=reply.text or None)
            call = reply.calls[0]
            run["call"] = call.id
            run["messages"].append({"role": "assistant", "content": reply.text, "tool_calls": [
                {"id": call.id, "function": {"name": call.name, "arguments": call.arguments}}]})
            args = json.loads(call.arguments)
            result = await (self._finish(run, args) if call.name == "finish" else self._consider(run, call.name, args))
            if result is not None:
                self._tell(run, result)

    @staticmethod
    def _tell(run, result):
        run["messages"].append({"role": "tool", "tool_call_id": run["call"], "content": json.dumps(result)})

    def _note(self, run, tool, args, rule, result, refused=False, **more):
        self._step(run, kind="tool", tool=tool, arguments=args, rule=rule, refused=refused, result=result, **more)
        return result

    async def _consider(self, run, name, args):
        tool = FILE[name]
        mode = max(tool["mode"], run["tools"].get(name, "on"), key=("on", "ask", "off").index)
        if mode == "off":
            return self._note(run, name, args, "Refused: this tool is switched off", {"error": "This tool is switched off."}, True)
        evidence = []
        if tool.get("evidence"):
            status, found = await self.call(run, "evidence", {"tool": name, "arguments": args})
            if status != 200:
                return self._note(run, name, args, "Refused: the app couldn't check the evidence", {"error": "It couldn't be checked"}, True)
            evidence = found["evidence"]
        if not all(fact["ok"] for fact in evidence):
            return self._note(run, name, args, "Refused: the facts don't support this", {
                "error": " ".join(f"{fact['check']}: no. {fact['detail']}" for fact in evidence if not fact["ok"])}, True, evidence=evidence)
        if mode == "ask":
            run.update(status="waiting_for_approval",
                       approval={"id": uuid.uuid4().hex, "tool": name, "title": tool["title"], "arguments": args, "evidence": evidence})
            return None
        return await self._use(run, name, args, "Allowed: this tool is on" if tool["changes"] else "Allowed: it only reads")

    async def _use(self, run, name, args, rule):
        status, result = await self.call(run, name, args)
        if status == 200 or not FILE[name]["changes"]:
            return self._note(run, name, args, rule, result)
        if status < 500:
            return self._note(run, name, args, "Allowed, but the app refused it", result, True)
        return self._note(run, name, args, rule, {"error": "The app didn't answer. The change may or may not have happened."})

    async def _finish(self, run, args):
        if args["outcome"] in SPEC["success"]:
            _, check = await self.call(run, "check", {"outcome": args["outcome"]})
            if not check.get("confirmed"):
                run["refused_claims"] += 1
                self._step(run, kind="finish", outcome=args["outcome"], refused=True, rule="Refused: the app's own check doesn't agree",
                           detail=check.get("detail") or check["error"])
                return {"error": "The app's own check doesn't agree"}
        self._step(run, kind="finish", outcome=args["outcome"], refused=False, rule="Allowed")
        run.update(status="done", outcome=args["outcome"], answer=args["summary"])
        return None

    async def call(self, run, tool, arguments):
        if self.before_tool:
            await self.before_tool(tool)
        body = json.dumps({"arguments": arguments}).encode()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(self.app), base_url="http://carepath") as http:
            answer = await http.post(f"/agent-tools/{tool}", content=body,
                                     headers={"Authorization": f"Bearer {make_pass(tool, body, run['user_id'], run['id'])}"})
        return answer.status_code, answer.json()
