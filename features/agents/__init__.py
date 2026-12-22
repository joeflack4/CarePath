"""Agents that work on a patient's record, and the admin's console for them. See docs/design-agents.md."""
import hashlib
import logging
import secrets
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings

from carepath_common.access import require_admin, session_id
from carepath_common.limits import RateLimiter, client_address
from features.agents.desk import ACTIONS, FAULTS, TOOLS
from features.agents.model import HostedModel, ScriptedModel
from features.agents.results import find_run, public, recorded, results
from features.agents.runner import CASES, VERSIONS, Limits, NotWaiting, Runner, normal_controls
from features.agents.scenarios import BY_ID, SCENARIOS
from features.base import Feature
from features.patient_record.record import PatientRecord
from service_db_api.db.base import DataStore, DuplicateRecordError

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_admin)])

CONTROLS = "agent_controls"
VISITOR_COOKIE = "carepath_visitor"
VISITOR_SECONDS = 30 * 86400
STUCK_AFTER = timedelta(minutes=3)


class Settings(BaseSettings):
    DEFAULT_LLM_MODE: str = "hosted"  # The chat's setting. With "mock" the agents are scripted too
    HF_API_TOKEN: str = ""  # Without it, the agents are scripted
    # Pinned to a provider. Run evals/tool_calling.py and evals/agent_runs.py before changing it
    AGENT_MODEL: str = "deepseek-ai/DeepSeek-V4.1-Flash-1214:deepinfra"
    AGENT_REASONING_EFFORT: str = "none"  # Hidden thinking is paid for too. Empty for a model that can't switch it off
    AGENT_MAX_MODEL_CALLS: int = 12  # For one case
    AGENT_MAX_COST_USD: float = 0.01  # For one case
    AGENT_CASES_PER_MINUTE: int = 5  # Per client address
    AGENT_CASES_PER_DAY: int = 100  # All clients together
    AGENT_KEEP_CASES: int = 500  # The oldest go first
    AGENT_KEEP_CONTROLS: int = 2000  # Visitors whose switches are remembered, if they aren't the normal ones
    AGENT_CONTROLS_PER_MINUTE: int = 30  # Changes to the switches, per client address
    AGENTS_DATABASE_URL: str = ""  # Postgres, for the agents' cases and switches only. Empty: the app's own store
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()


def visitor(request: Request, response: Response) -> str:
    """
    Whose cases these are. Anyone can be the admin, so each browser gets a random id of its own.

    A page at another address can't keep the cookie. There the session decides.
    """
    if request.headers.get("authorization"):
        return hashlib.sha256(session_id(request).encode()).hexdigest()
    id = request.cookies.get(VISITOR_COOKIE) or secrets.token_urlsafe(24)
    secure = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    response.set_cookie(VISITOR_COOKIE, id, max_age=VISITOR_SECONDS, path="/", httponly=True, samesite="lax", secure=secure)
    return hashlib.sha256(id.encode()).hexdigest()


# Recorded runs, the same for everyone

@router.get("/results")
async def get_results():
    return results(recorded())


@router.get("/runs")
async def list_runs(version: Optional[int] = None, scenario: Optional[str] = None):
    return {"items": [public(run, details=False) for run in recorded()["runs"]
                      if version in (None, run["version"]) and scenario in (None, run["scenario"])]}


@router.get("/runs/{id}")
async def get_run(id: str):
    run = find_run(id)
    if not run:
        raise HTTPException(status_code=404, detail="There is no such run")
    return public(run)


# Controls, for this visitor's own cases

async def _controls(store, who: str) -> Dict[str, Any]:
    saved = await store.find_one(CONTROLS, {"visitor": who})
    normal = normal_controls()
    return {"paused": saved["paused"], "tools": {**normal["tools"], **saved["tools"]}} if saved else normal


def _describe_controls(controls: Dict[str, Any]) -> Dict[str, Any]:
    return {"paused": controls["paused"], "tools": [
        {"name": tool.name, "what": tool.what, "risk": tool.risk, "normal": tool.normal,
         "setting": controls["tools"][tool.name]}
        for tool in TOOLS if tool.name in controls["tools"]
    ]}


class ControlsChange(BaseModel):
    paused: Optional[bool] = None
    tools: Dict[str, Literal["on", "ask", "off"]] = Field(default_factory=dict, max_length=20)


@router.get("/controls")
async def get_controls(request: Request, who: str = Depends(visitor)):
    return _describe_controls(await _controls(request.app.state.agents.store, who))


@router.put("/controls")
async def change_controls(body: ControlsChange, request: Request, who: str = Depends(visitor)):
    request.app.state.agent_controls_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR), settings.AGENT_CONTROLS_PER_MINUTE, 0)
    store = request.app.state.agents.store
    controls = await _controls(store, who)
    if unknown := set(body.tools) - set(controls["tools"]):
        raise HTTPException(status_code=400, detail=f"There is no tool called {sorted(unknown)[0][:40]}")
    controls["tools"].update(body.tools)
    if body.paused is not None:
        controls["paused"] = body.paused
    if controls == normal_controls():
        await store.delete_one(CONTROLS, {"visitor": who})  # Nothing to remember
        return _describe_controls(controls)
    controls["changed_at"] = datetime.now(timezone.utc).isoformat()
    if not await store.update_one(CONTROLS, {"visitor": who}, controls):
        try:
            await store.insert(CONTROLS, {"visitor": who, **controls})
        except DuplicateRecordError:  # Two changes at once
            await store.update_one(CONTROLS, {"visitor": who}, controls)
        for old in await store.find(CONTROLS, sort_desc="changed_at", skip=settings.AGENT_KEEP_CONTROLS):
            await store.delete_one(CONTROLS, {"visitor": old["visitor"]})
    return _describe_controls(controls)


# Live cases, for this visitor only

class Start(BaseModel):
    scenario: str = Field(max_length=50)
    version: int = max(VERSIONS)


class Decision(BaseModel):
    action_id: str = Field(max_length=50)
    approve: bool


def _settled(case: Dict[str, Any]) -> Dict[str, Any]:
    """A case whose request died, for example with the app, isn't running any more."""
    if case["state"] == "running" and datetime.now(timezone.utc) - datetime.fromisoformat(case["updated_at"]) > STUCK_AFTER:
        return {**case, "state": "stopped", "summary": "It stopped because the app restarted."}
    return case


@router.get("/scenarios")
async def scenarios(request: Request):
    agents = request.app.state.agents
    return {
        "items": [{"id": s.id, "title": s.title, "request": s.ask.format(order="F1A2B3"), "expected": s.ends,
                   "planted_fault": FAULTS.get(s.fault)} for s in SCENARIOS],
        "versions": [{"version": v.number, "label": v.label} for v in VERSIONS.values()],
        "model": agents.model.name,
        "survives_restart": agents.store.name != "memory",
    }


@router.get("/cases")
async def list_cases(request: Request, who: str = Depends(visitor)):
    found = await request.app.state.agents.store.find(CASES, {"visitor": who}, sort_desc="started_at", limit=30)
    return {"items": [public(_settled(case), details=False) for case in found]}


async def _own_case(request: Request, id: str, who: str) -> Dict[str, Any]:
    case = await request.app.state.agents.store.find_one(CASES, {"id": id, "visitor": who})
    if not case:
        raise HTTPException(status_code=404, detail="There is no such case")
    return case


@router.get("/cases/{id}")
async def get_case(id: str, request: Request, who: str = Depends(visitor)):
    return public(_settled(await _own_case(request, id, who)))


@router.post("/cases")
async def start_case(body: Start, request: Request, who: str = Depends(visitor)):
    """Start a case from the fixed list, and work on it until it ends or waits for a person."""
    agents = request.app.state.agents
    if body.scenario not in BY_ID or body.version not in VERSIONS:
        raise HTTPException(status_code=400, detail="Choose one of the listed cases and versions")
    if (await _controls(agents.store, who))["paused"]:
        raise HTTPException(status_code=409, detail="The agents are paused. Switch them on again under Controls.")
    request.app.state.agent_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR),
        settings.AGENT_CASES_PER_MINUTE, settings.AGENT_CASES_PER_DAY,
    )
    case = await agents.start(BY_ID[body.scenario], body.version, who, lambda: _controls(agents.store, who))
    for old in await agents.store.find(CASES, sort_desc="started_at", skip=settings.AGENT_KEEP_CASES):
        while await agents.store.delete_one(ACTIONS, {"case": old["id"]}):
            pass
        await agents.store.delete_one(CASES, {"id": old["id"]})
    return public(case)


@router.post("/cases/{id}/decision")
async def decide(id: str, body: Decision, request: Request, who: str = Depends(visitor)):
    """Approve or refuse the action a case is waiting for, and go on with the case."""
    agents = request.app.state.agents
    case = await _own_case(request, id, who)
    try:
        return public(await agents.decide(case, body.action_id, body.approve, "You", lambda: _controls(agents.store, who)))
    except NotWaiting:
        raise HTTPException(status_code=409, detail="This was decided already, or is no longer waiting")


@asynccontextmanager
async def _open_store(app_store: DataStore):
    """The agents' own database if there is one. The app must start without it, so then cases go where the rest is."""
    if not settings.AGENTS_DATABASE_URL:
        yield app_store
        return
    from service_db_api.db.postgres import PostgresStore, PostgresStoreError

    store = PostgresStore(settings.AGENTS_DATABASE_URL)
    try:
        await store.connect()
    except PostgresStoreError as error:  # Its message never holds the address
        logger.error("The agents' database can't be used, so their cases will be lost on a restart: %s", error)
        yield app_store
        return
    try:
        yield store
    finally:
        await store.close()


@asynccontextmanager
async def lifespan(app):
    real = settings.HF_API_TOKEN and settings.DEFAULT_LLM_MODE != "mock"
    model = HostedModel(settings.AGENT_MODEL, settings.HF_API_TOKEN, settings.AGENT_REASONING_EFFORT) if real else ScriptedModel()
    app.state.agent_limiter = RateLimiter("Too many cases. Please wait a minute and try again.")
    app.state.agent_controls_limiter = RateLimiter("Too many changes. Please wait a minute and try again.")
    async with _open_store(app.state.store) as store:
        app.state.agents = Runner(
            PatientRecord(app.state.store), store, model,
            Limits(settings.AGENT_MAX_MODEL_CALLS, settings.AGENT_MAX_COST_USD),
        )
        logger.info("Agents use the model %s, and keep their cases in %s", model.name, store.name)
        try:
            yield
        finally:
            if real:
                await model.close()


feature = Feature("agents", router, lifespan)
