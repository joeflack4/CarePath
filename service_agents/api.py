"""
The API: the same as the agent service on MultiPaaS, which features/agents/service_client.py speaks. Run it as service_agents.api:app, port 8003.

It keeps nothing itself but the count of the last minute's starts. A run is read from its workflow, which works while no worker runs.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import re
import time
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Literal, Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from temporalio.client import Client, WorkflowExecutionStatus
from temporalio.common import WorkflowIDConflictPolicy, WorkflowIDReusePolicy
from temporalio.exceptions import WorkflowAlreadyStartedError
from temporalio.service import RPCError, RPCStatusCode

from features.agents import model as models
from service_agents import temporal_client as temporal
from service_agents.config import Settings
from service_agents.workflow import CaseWorkflow

logger = logging.getLogger(__name__)
MAX_BODY = 64 * 1024
MAX_WAIT = 25.0  # Seconds
LOOK_EVERY = 0.3
RUN_ID = re.compile(r"case-[A-Za-z0-9_.:-]{1,100}")
WAITING = "waiting_for_approval"
Run = Dict[str, Any]


class Start(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,100}$")
    agent: str = Field(max_length=100)
    user_id: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=4000)
    tools: Dict[str, Literal["ask", "off"]] = Field(default_factory=dict, max_length=20)  # Only stricter than the agents file


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_id: str = Field(max_length=100)
    approve: bool
    by: str = Field(min_length=1, max_length=200)


class Stop(BaseModel):
    model_config = ConfigDict(extra="forbid")
    by: str = Field(min_length=1, max_length=200)


class Guard:
    """Asked before anything of /v1 is read: the key, the company, and the size of the body."""

    def __init__(self, app: Any, key: str, org: str):
        self.app, self.key, self.org = app, key.encode(), org.encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not scope["path"].startswith("/v1"):
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        kind, _, key = headers.get(b"authorization", b"").partition(b" ")
        if kind.lower() != b"bearer" or not hmac.compare_digest(key.strip(), self.key) or headers.get(b"x-org-id") != self.org:
            return await JSONResponse({"detail": "Wrong key"}, 401)(scope, receive, send)
        body, more = b"", True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body, more = body + message.get("body", b""), message.get("more_body", False)
            if len(body) > MAX_BODY:
                return await JSONResponse({"detail": "Too long"}, 413)(scope, receive, send)
        sent = False

        async def again():
            nonlocal sent
            if sent:
                return await receive()
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}
        await self.app(scope, again, send)


class Cases:
    """The workflows, as the API sees them."""

    def __init__(self, settings: Settings, client: Optional[Client] = None):
        self.settings, self._client = settings, client
        self._connecting = asyncio.Lock()
        self._starting = asyncio.Lock()
        self._starts: deque = deque()
        with open(settings.AGENTS_FILE, encoding="utf-8") as file:
            self.agents = json.load(file)["agents"]
        self.model = "mock"
        if models.is_real(settings):
            self.model = models.make_model(settings).name

    async def client(self) -> Client:
        async with self._connecting:
            if not self._client:
                try:
                    self._client = await asyncio.wait_for(temporal.connect(self.settings.TEMPORAL_ADDRESS, self.settings.TEMPORAL_NAMESPACE), 5)
                except Exception as error:  # The SDK raises RuntimeError when the server can't be reached
                    logger.warning("Temporal can't be reached (%s)", type(error).__name__)
                    raise HTTPException(503, "Temporal can't be reached") from None
        return self._client

    async def read(self, id: str) -> tuple:
        """The run and what was asked for it, or None."""
        if not RUN_ID.fullmatch(id):
            return None, None
        handle = (await self.client()).get_workflow_handle(id)
        try:
            described = await handle.describe(rpc_timeout=temporal.RPC)
        except RPCError as error:
            if error.status == RPCStatusCode.NOT_FOUND:
                return None, None
            raise
        run = await described.memo_value("run")
        if described.status != WorkflowExecutionStatus.RUNNING and run["status"] in ("running", WAITING):
            run.update(status="failed", reason="The run was ended", approval=None)
        elif run["status"] == WAITING and await self._decided(handle, run["approval"]["id"]):
            run.update(status="running", approval=None)  # No worker has taken the decision up yet
        return run, await described.memo_value("asked")

    async def _decided(self, handle: Any, approval: str) -> bool:
        """Was a decision about this action sent? The history says so, also after the API was restarted."""
        async for event in handle.fetch_history_events(rpc_timeout=temporal.RPC):
            signal = event.workflow_execution_signaled_event_attributes
            if signal.signal_name == "decide":
                if (await (await self.client()).data_converter.decode(signal.input.payloads))[0] == approval:
                    return True
        return False

    async def run(self, id: str, wait: float = 0, until: tuple = (WAITING, "done", "stopped", "failed")) -> Run:
        """The run, as soon as it ends or needs a person, or after `wait` seconds."""
        deadline = time.monotonic() + min(max(wait, 0), MAX_WAIT)
        while True:
            run, _ = await self.read(id)
            if not run:
                raise HTTPException(404, "There is no such run")
            if run["status"] in until or time.monotonic() >= deadline:
                return run
            await asyncio.sleep(LOOK_EVERY)

    async def start(self, body: Start) -> str:
        spec = self.agents.get(body.agent)
        if not spec or set(body.tools) - {tool["name"] for tool in spec["tools"]}:
            raise HTTPException(422, "There is no such agent or tool")
        id = f"case-{body.request_id}"
        asked = hashlib.sha256(json.dumps([body.agent, body.user_id, body.message]).encode()).hexdigest()
        async with self._starting:  # One at a time, so that the limits count right
            found, before = await self.read(id)
            if not found:
                await self._limit()
                before = await self._begin(id, asked, body, spec)
                self._starts.append(time.monotonic())
        if before and before != asked:
            raise HTTPException(409, "This request id was used for something else")
        return id

    async def _limit(self) -> None:
        while self._starts and time.monotonic() - self._starts[0] >= 60:
            self._starts.popleft()
        if len(self._starts) >= self.settings.AGENTS_RUNS_PER_MINUTE:
            raise HTTPException(429, "Too many runs this minute")
        today = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
        found = await (await self.client()).count_workflows(f"WorkflowType = 'CaseWorkflow' AND StartTime >= '{today}'", rpc_timeout=temporal.RPC)
        if found.count >= self.settings.AGENTS_RUNS_PER_DAY:
            raise HTTPException(429, "Too many runs today")

    async def _begin(self, id: str, asked: str, body: Start, spec: Dict[str, Any]) -> Optional[str]:
        """Start the workflow. If another copy of the API was quicker, what was asked of that one comes back."""
        run = {
            "id": id, "request_id": body.request_id, "user_id": body.user_id, "tools": body.tools, "engine": "temporal",
            "agent_version": spec["version"], "model": self.model, "status": "running", "reason": None, "outcome": None, "answer": None,
            "refused_claims": 0, "approval": None, "steps": [], "model_calls": 0, "cost_usd": 0.0,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        }
        settings = self.settings
        case = {
            "run": run, "message": body.message, "spec": {key: spec[key] for key in ("instructions", "tools", "outcomes", "success", "check")},
            "limits": {"model_calls": settings.AGENTS_MODEL_CALLS_PER_RUN, "usd": settings.AGENTS_USD_PER_RUN},
            "approval_seconds": settings.AGENTS_APPROVAL_HOURS * 3600, "retry_seconds": settings.AGENTS_RETRY_SECONDS,
        }
        try:
            await (await self.client()).start_workflow(
                CaseWorkflow.run, case, id=id, task_queue=settings.TASK_QUEUE, memo={"run": run, "asked": asked},
                id_reuse_policy=WorkflowIDReusePolicy.REJECT_DUPLICATE, id_conflict_policy=WorkflowIDConflictPolicy.FAIL,
                rpc_timeout=temporal.RPC)
        except WorkflowAlreadyStartedError:
            return (await self.read(id))[1]
        return None

    async def signal(self, id: str, name: str, *args: Any) -> None:
        try:
            await (await self.client()).get_workflow_handle(id).signal(name, args=list(args), rpc_timeout=temporal.RPC)
        except RPCError as error:
            if error.status != RPCStatusCode.NOT_FOUND:  # It has ended meanwhile
                raise


def create_app(settings: Optional[Settings] = None, client: Optional[Client] = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.cases = Cases(settings, client)
        yield

    app = FastAPI(title="CarePath agents", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(Guard, key=settings.AGENTS_APP_KEY, org=settings.AGENTS_CLIENT)

    @app.exception_handler(RPCError)
    async def temporal_trouble(request: Request, error: RPCError):
        logger.warning("Temporal answered with an error (%s)", error.status.name)
        return JSONResponse({"detail": "Temporal can't be reached"}, 503)

    async def reachable(request: Request) -> bool:
        async def ask():
            await temporal.has_namespace(await request.app.state.cases.client())
        try:  # Sooner than a probe gives up, so that health always answers
            await asyncio.wait_for(ask(), 0.8)
            return True
        except (HTTPException, RPCError, TimeoutError):
            return False

    @app.get("/api/health")
    async def health(request: Request):
        """Always 200, so that Temporal being down doesn't restart the pod."""
        return {"status": "ok", "service": "carepath-agents", "engine": "temporal", "temporal": await reachable(request)}

    @app.get("/api/ready")
    async def ready(request: Request):
        ok = await reachable(request)
        return JSONResponse({"ready": ok}, 200 if ok else 503)

    @app.post("/v1/runs")
    async def start(body: Start, request: Request, wait: float = Query(0)):
        cases = request.app.state.cases
        return await cases.run(await cases.start(body), wait)

    @app.get("/v1/runs/{id}")
    async def get_run(id: str, request: Request, wait: float = Query(0)):
        return await request.app.state.cases.run(id, wait)

    @app.post("/v1/runs/{id}/decision")
    async def decide(id: str, body: Decision, request: Request, wait: float = Query(0)):
        cases = request.app.state.cases
        run = await cases.run(id)
        if run["status"] != WAITING or run["approval"]["id"] != body.approval_id:
            raise HTTPException(409, "Nothing waits for this decision")
        await cases.signal(id, "decide", body.approval_id, body.approve, body.by, datetime.now(timezone.utc).isoformat())
        return await cases.run(id, wait)

    @app.post("/v1/runs/{id}/stop")
    async def stop(id: str, body: Stop, request: Request, wait: float = Query(0)):
        cases = request.app.state.cases
        if (await cases.run(id))["status"] in ("running", WAITING):
            await cases.signal(id, "stop", body.by)
        return await cases.run(id, wait, until=("done", "stopped", "failed"))

    return app


def __getattr__(name: str) -> Any:
    """`app` is made when a server asks for it, so that importing this module needs no settings."""
    if name == "app":
        logging.basicConfig(level=logging.INFO)
        logging.getLogger("httpx").setLevel(logging.WARNING)
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
