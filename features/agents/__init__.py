"""Agents that work on a patient's record, and the admin's console for them. See docs/design-agents.md."""
import asyncio
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Sequence

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator

from carepath_common.access import require_admin
from carepath_common.github_proof import HEADER, GitHubWorkflows, NotAllowed
from carepath_common.limits import RateLimiter, client_address
from carepath_common.settings import AppSettings
from features.agents import audit, messages, recheck, saved_tests
from features.agents.desk import ACTIONS, FAULTS, TOOLS
from features.agents.model import is_real, make_model
from features.agents.results import find_run, live, public, recorded, results
from features.agents.review import Reviewer, check_words, control_id_of
from features.agents.review_cases import BY_ID as REVIEW_BY_ID
from features.agents.review_cases import REVIEW_CASES
from features.agents.runner import CASES, VERSIONS, Limits, NotWaiting, Runner, normal_controls
from features.agents.missing import rejected_message
from features.agents.scenarios import BY_ID, SCENARIOS
from features.agents.second_opinion import MODEL, Jev, SecondOpinions, compared, tally
from features.agents.service_client import ServiceClient, access
from features.agents.service_file import AGENT_VERSION
from features.agents.service_model import ModelForService
from features.agents.service_model import router as model_router
from features.agents.service_runner import RESTARTED, ServiceRunner
from features.agents.service_tools import AgentTools
from features.agents.service_tools import router as service_router
from features.agents.undo import CantUndo, described, undo
from features.base import Feature
from features.lab_feed.ingest import Ingest
from features.patient_record.record import PatientRecord
from features.visitors import visitor
from service_db_api.db.base import DataStore, DuplicateRecordError

logger = logging.getLogger(__name__)
OWN_MODEL = "the agent service's own"
router = APIRouter(dependencies=[Depends(require_admin)])

CONTROLS = "agent_controls"
JEV_IS_GONE = timedelta(seconds=10)  # It answers in 2, or the app stopped meanwhile
CHECK_AUDIENCE = "carepath-match-check"  # What the token of the workflow that checks matches is made for


class Settings(AppSettings):
    DEFAULT_LLM_MODE: str = "hosted"  # The chat's setting. With "mock" the agents are scripted too
    HF_API_TOKEN: str = ""  # Without it, the agents are scripted
    AGENT_MODEL_PROVIDER: Literal["huggingface", "bedrock"]  # Another name, and the app doesn't start
    AGENT_MODEL: str
    BEDROCK_MODEL: str
    BEDROCK_REGION: str
    BEDROCK_ROLE_ARN: str = ""  # Only on Google Cloud: the AWS role that the app's Google identity is exchanged for
    HF_FALLBACK_PROVIDERS: str  # The chat's
    USE_SECOND_MODEL: bool  # carepath_common/settings.py puts it in the first one's place
    SECOND_MODEL: str
    SECOND_FALLBACK_PROVIDERS: str
    AGENT_REASONING_EFFORT: str
    AGENT_MAX_MODEL_CALLS: int
    AGENT_MAX_COST_USD: float
    AGENT_DEFAULT_VERSION: int
    AGENT_CASES_PER_MINUTE: int
    AGENT_CASES_PER_DAY: int
    AGENT_REVIEWS_PER_DAY: int
    AGENT_WIDER_WORD_CHECKS: bool
    TYPESAFE_API_KEY: str = ""  # For second opinions from Jev. Without it, the rules work alone
    AGENT_SECOND_OPINIONS_PER_DAY: int
    AGENT_KEEP_CASES: int
    AGENT_KEEP_CONTROLS: int
    AGENT_CONTROLS_PER_MINUTE: int
    AGENTS_DATABASE_URL: str = ""  # Postgres, for the agents' cases and switches only. Empty: the app's own store
    # MultiPaaS, for the loop of version 2 cases. All three or none: without them the built-in loop runs every case
    AGENT_SERVICE_URL: str = ""
    AGENT_SERVICE_APP_KEY: str = ""
    AGENT_SERVICE_PASS_KEY: str = ""
    # Who may start the later check of code matches: workflow files on GitHub with their branch, comma-separated. Empty: nobody
    MATCH_CHECK_WORKFLOWS: str = ""
    TRUST_X_FORWARDED_FOR: bool = False  # Only behind a proxy that appends the real client address

    @field_validator("AGENT_DEFAULT_VERSION")
    @classmethod
    def _known(cls, number: int) -> int:
        if number not in VERSIONS:  # Better no start, which stops a deploy, than cases that can't
            raise ValueError(f"has to be one of {', '.join(map(str, VERSIONS))}")
        return number


settings = Settings()


# Recorded runs, the same for everyone

@router.get("/results")
async def get_results(request: Request):
    """The recorded runs, and only totals of the cases that all visitors started."""
    cases = await request.app.state.agents.store.find(CASES, leave_out=("messages", "steps", "raw", "queue"))
    return {**results(recorded()), "live": live(cases), "default_version": settings.AGENT_DEFAULT_VERSION}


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


@router.get("/second-opinion")
async def second_opinion_trial(request: Request):
    """How Jev did on the test sets, and how often it agreed with the rules in the app."""
    agents = request.app.state.agents
    return {"on": agents.second is not None, "model": MODEL, "compared": compared(), "live": await tally(agents.store)}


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
    version: Optional[int] = None  # Without it, AGENT_DEFAULT_VERSION


class Decision(BaseModel):
    action_id: str = Field(max_length=50)
    approve: bool


def _settled(case: Dict[str, Any]) -> Dict[str, Any]:
    """A case whose request died, for example with the app, isn't running any more."""
    age = datetime.now(timezone.utc) - datetime.fromisoformat(case["updated_at"])
    if case["state"] == "running" and age > messages.STUCK_AFTER:
        return {**case, "state": "stopped", "summary": RESTARTED}
    if case["state"] == "waiting" and case["pending"].get("asking_jev") and age > JEV_IS_GONE:
        return {**case, "pending": {**case["pending"], "asking_jev": False}}
    return case


@router.get("/scenarios")
async def scenarios(request: Request):
    agents = request.app.state.agents
    agents.wake()  # The page has just been opened
    return {
        "items": [{"id": s.id, "title": s.title, "request": s.ask.format(order="F1A2B3"), "expected": s.ends,
                   "planted_fault": FAULTS.get(s.fault)} for s in SCENARIOS],
        "versions": [{"version": v.number, "label": v.label} for v in VERSIONS.values()],
        "default_version": settings.AGENT_DEFAULT_VERSION,
        # On AWS only the agent service has a model for them, and this app isn't told which until a case runs
        "model": OWN_MODEL if isinstance(agents, ServiceRunner) and agents.model.name == "scripted" and settings.DEFAULT_LLM_MODE != "mock"
        else agents.model.name,
        "agent_version": AGENT_VERSION,  # For scripts/check_agents.py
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
    return await _with_matches(request, await _own_case(request, id, who))


async def _with_matches(request: Request, case: Dict[str, Any]) -> Dict[str, Any]:
    return {**public(_settled(case)), "code_matches": await described(request.app.state.agents.record, case)}


@router.get("/cases/{id}/audit")
async def get_audit_trail(id: str, request: Request, who: str = Depends(visitor)):
    """Who did what in a case, as a FHIR Bundle of AuditEvents and Provenances. It outlasts the case itself."""
    found = await audit.trail(request.app.state.agents.store, who, id)
    if not found["entry"]:
        await _own_case(request, id, who)  # 404 if there is no such case
    return JSONResponse(found, media_type="application/fhir+json")


class Undo(BaseModel):
    local_code: str = Field(max_length=80)


@router.post("/cases/{id}/undo-match")
async def undo_match(id: str, body: Undo, request: Request, who: str = Depends(visitor)):
    """Undo a code match of an ended case, and take back the results that were read with it."""
    request.app.state.agent_controls_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR), settings.AGENT_CONTROLS_PER_MINUTE, 0)
    agents = request.app.state.agents
    try:
        case = await undo(agents.record, agents.store, await _own_case(request, id, who), body.local_code, "You")
    except CantUndo as why:
        raise HTTPException(status_code=409, detail=f"{why}.")
    return await _with_matches(request, case)


@router.post("/cases")
async def start_case(body: Start, request: Request, who: str = Depends(visitor)):
    """Start a case from the fixed list, and work on it until it ends or waits for a person."""
    agents = request.app.state.agents
    version = settings.AGENT_DEFAULT_VERSION if body.version is None else body.version
    if body.scenario not in BY_ID or version not in VERSIONS:
        raise HTTPException(status_code=400, detail="Choose one of the listed cases and versions")
    if (await _controls(agents.store, who))["paused"]:
        raise HTTPException(status_code=409, detail="The agents are paused. Switch them on again under Controls.")
    _count_case(request)
    case = await agents.start(BY_ID[body.scenario], version, who, lambda: _controls(agents.store, who))
    await _drop_old_cases(agents.store)
    return public(case)


def _count_case(request: Request) -> None:
    request.app.state.agent_limiter.check(client_address(request, settings.TRUST_X_FORWARDED_FOR),
                                          settings.AGENT_CASES_PER_MINUTE, settings.AGENT_CASES_PER_DAY)


async def _drop_old_cases(store: DataStore) -> None:
    for old in await store.find(CASES, sort_desc="started_at", skip=settings.AGENT_KEEP_CASES):
        while await store.delete_one(ACTIONS, {"case": old["id"]}):
            pass
        await store.delete_one(CASES, {"id": old["id"]})


@router.post("/cases/{id}/decision")
async def decide(id: str, body: Decision, request: Request, who: str = Depends(visitor)):
    """Approve or refuse the action a case is waiting for, and go on with the case."""
    agents = request.app.state.agents
    case = await _own_case(request, id, who)
    noting = asyncio.create_task(messages.note_decision(agents.store, who, "approval", case["updated_at"], body.approve)) \
        if case["state"] == "waiting" and case["waiting_for"] == body.action_id else None
    try:
        return await _with_matches(request, await agents.decide(case, body.action_id, body.approve, "You", lambda: _controls(agents.store, who)))
    except NotWaiting:
        raise HTTPException(status_code=409, detail="This was decided already, or is no longer waiting")
    finally:
        if noting:
            await noting


# Test cases made from cases that went wrong, for this visitor only

class SaveTest(BaseModel):
    case: str = Field(max_length=50)


async def _own_test(request: Request, id: str, who: str) -> Dict[str, Any]:
    test = await request.app.state.agents.store.find_one(saved_tests.TESTS, {"id": id, "visitor": who})
    if not test:
        raise HTTPException(status_code=404, detail="There is no such test case")
    return test


@router.get("/tests")
async def list_tests(request: Request, who: str = Depends(visitor)):
    found = await request.app.state.agents.store.find(saved_tests.TESTS, {"visitor": who}, sort_desc="created_at", limit=30)
    return {"items": [saved_tests.public(test) for test in found]}


@router.get("/tests/{id}")
async def get_test(id: str, request: Request, who: str = Depends(visitor)):
    return saved_tests.public(await _own_test(request, id, who))


@router.post("/tests")
async def save_test(body: SaveTest, request: Request, who: str = Depends(visitor)):
    """Make a test case from one of the visitor's own cases that went wrong. No model is asked."""
    request.app.state.agent_controls_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR), settings.AGENT_CONTROLS_PER_MINUTE, 0)
    case = await _own_case(request, body.case, who)
    if problem := saved_tests.why_not(case):
        raise HTTPException(status_code=400, detail=problem)
    return saved_tests.public(await saved_tests.save(request.app.state.agents.store, case))


@router.post("/tests/{id}/run")
async def run_test(id: str, request: Request, who: str = Depends(visitor)):
    """Try the test case on every version. Each counts as a case, so the limits stay what they are."""
    agents = request.app.state.agents
    test = await _own_test(request, id, who)
    if test["scenario"] not in BY_ID:
        raise HTTPException(status_code=409, detail="What this test case was about isn't in the app any more")
    if (await _controls(agents.store, who))["paused"]:
        raise HTTPException(status_code=409, detail="The agents are paused. Switch them on again under Controls.")
    for _ in VERSIONS:
        _count_case(request)
    return saved_tests.public(await saved_tests.run(agents.store, test, agents.model, agents.limits))


# The later check of code matches

async def may_check(request: Request) -> None:
    """FastAPI dependency: what starts the check. It goes through every visitor's cases, so being the admin isn't enough."""
    try:
        await request.app.state.match_check_workflows.check(request.headers.get(HEADER, ""))
    except NotAllowed as error:
        logger.warning("Somebody without permission tried to check the code matches: %s", error)
        raise HTTPException(status_code=403, detail="Only the owner of this app can start this check")


@router.post("/match-checks", dependencies=[Depends(may_check)])
async def check_matches(request: Request):
    """Check the matches that are due. Only counts come back: the findings are in each visitor's own queue and audit trail."""
    agents = request.app.state.agents
    counts = await recheck.check_matches(agents.record, agents.store, datetime.now(timezone.utc))
    return {**counts, "survives_restart": agents.store.name != "memory"}


# The admin's queue

async def _queue(request: Request, who: str) -> Dict[str, Any]:
    """The queue. An item about a match that looks wrong also gets the match and its results, as they are now."""
    agents = request.app.state.agents
    found = await messages.queue(agents.store, who)
    for item in found["items"]:
        if item["kind"] == "check" and item["state"] == "open":
            case = await agents.store.find_one(CASES, {"id": item["case_id"], "visitor": who})
            codes = (item["check"]["local_code"], item["check"]["standard_code"])
            item["match"] = next((m for m in await described(agents.record, case) if (m["local_code"], m["standard_code"]) == codes), None) \
                if case else None
    return found


@router.get("/queue")
async def get_queue(request: Request, who: str = Depends(visitor)):
    return await _queue(request, who)


class Close(BaseModel):
    how: Literal["done", "send_draft", "send_own", "send_standard", "dont_send"]


RESOLUTIONS = {"done": "Marked as done", "send_draft": "You sent the model's words to the patient", "send_own": "You sent your own words to the patient",
               "send_standard": "You sent the standard wording to the patient", "dont_send": "Closed without telling the patient"}


@router.post("/queue/{id}/close")
async def close_item(id: str, body: Close, request: Request, who: str = Depends(visitor)):
    """Decide about an item. What reaches the patient is what the server saved, never words from the browser."""
    store = request.app.state.agents.store
    item = await store.find_one(messages.QUEUE, {"id": id, "visitor": who})
    if not item:
        raise HTTPException(status_code=404, detail="There is no such item")
    review = item["review"]
    if item["kind"] == "approval" or (body.how == "done") == (item["kind"] == "result"):
        raise HTTPException(status_code=400, detail="This item can't be closed that way")
    if body.how == "send_draft" and not review["draft"]:
        raise HTTPException(status_code=400, detail="There are no words of the model that passed the checks")
    if body.how == "send_own" and not item.get("own"):
        raise HTTPException(status_code=400, detail="Your words haven't passed the checks")
    if not await messages.close(store, who, id, RESOLUTIONS[body.how]):
        raise HTTPException(status_code=409, detail="This was closed already")
    # The words, and who wrote them
    words = {"send_draft": (review and review["draft"], "model"), "send_standard": (review and review["standard"], "standard"),
             "send_own": (item.get("own"), "person")}.get(body.how)
    if words:
        try:
            await messages.tell_patient(store, who, item["mrn"], "About your new lab results", *words,
                                        f"lab:{review['control_id']}")
        except Exception:
            await messages.reopen(store, who, id)  # It must not say "sent" if it wasn't
            raise
    if item["kind"] == "result":
        await messages.note_decision(store, who, "result", item["created_at"], body.how == "send_draft")
    return await _queue(request, who)


@router.post("/queue/{id}/look")
async def look_for_result(id: str, request: Request, who: str = Depends(visitor)):
    """
    Have the agent look for the result that a patient misses, in the newest message of the lab for this patient that was rejected.

    The agent gets our own words, with the test chosen from a fixed list. What the patient typed isn't kept anywhere.
    """
    agents = request.app.state.agents
    item = await agents.store.find_one(messages.QUEUE, {"id": id, "visitor": who})
    if not item:
        raise HTTPException(status_code=404, detail="There is no such item")
    if item.get("to") != "clinic":
        raise HTTPException(status_code=400, detail="The agent only looks for missing results")
    if (await _controls(agents.store, who))["paused"]:
        raise HTTPException(status_code=409, detail="The agents are paused. Switch them on again under Controls.")
    message = await rejected_message(agents.record.store, item["mrn"], item["test"])
    if not message:
        return {"case_id": None}  # It stays open, for a person
    _count_case(request)
    if not await messages.close(agents.store, who, id, "The agent is looking for it"):
        raise HTTPException(status_code=409, detail="This was closed already")
    try:
        case = await agents.look_for(item["mrn"], item["test"], message, settings.AGENT_DEFAULT_VERSION, who, lambda: _controls(agents.store, who))
    except Exception:
        await messages.reopen(agents.store, who, id)
        raise
    await messages.link_case(agents.store, who, id, case["id"], "The agent looked for it")
    await _drop_old_cases(agents.store)
    return {"case_id": case["id"]}


class Words(BaseModel):
    text: str = Field(max_length=1000)


@router.post("/queue/{id}/words")
async def check_own_words(id: str, body: Words, request: Request, who: str = Depends(visitor)):
    """Check what a person wrote for the patient, by the rules for a model's words. What passes is kept, and can then be sent."""
    request.app.state.agent_controls_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR), settings.AGENT_CONTROLS_PER_MINUTE, 0)
    store = request.app.state.agents.store
    item = await store.find_one(messages.QUEUE, {"id": id, "visitor": who})
    if not item:
        raise HTTPException(status_code=404, detail="There is no such item")
    if not (item["review"] or {}).get("about"):
        raise HTTPException(status_code=400, detail="There are no results here to write about")
    text = " ".join(body.text.split())
    checks = check_words(text, item["review"]["about"], settings.AGENT_WIDER_WORD_CHECKS)
    passed = all(check["ok"] for check in checks)
    if not await messages.keep_own_words(store, who, id, text if passed else None):
        raise HTTPException(status_code=409, detail="This was closed already")
    return {"text": text, "passed": passed, "checks": checks}


# Lab review

@router.get("/reviews/scenarios")
async def review_scenarios():
    return {"items": [{"id": c.id, "title": c.title, "patient_name": f"{c.child.given} {c.child.family}"} for c in REVIEW_CASES]}


class StartReview(BaseModel):
    scenario: str = Field(max_length=50)


@router.post("/reviews")
async def start_review(body: StartReview, request: Request, who: str = Depends(visitor)):
    """Have the lab send new results from the fixed list, and the agent review them."""
    if body.scenario not in REVIEW_BY_ID:
        raise HTTPException(status_code=400, detail="Choose one of the listed results")
    request.app.state.agent_limiter.check(
        client_address(request, settings.TRUST_X_FORWARDED_FOR),
        settings.AGENT_CASES_PER_MINUTE, settings.AGENT_CASES_PER_DAY,
    )
    case, stem = REVIEW_BY_ID[body.scenario], uuid.uuid4().hex[:8].upper()
    sent = case.messages(stem, datetime.now(timezone.utc))
    feed = Ingest(PatientRecord(request.app.state.store))
    for raw in sent:
        await feed.process(raw)
    done = await request.app.state.new_results(who, sent[-1:], case.compare_with(stem))
    if not done:
        raise HTTPException(status_code=500, detail="The lab's message could not be stored")
    return done[0]


def _within(limiter: RateLimiter, per_day: int) -> bool:
    try:
        limiter.check("all", 0, per_day)
        return True
    except HTTPException:
        return False


def _on_new_results(app, reviewer: Reviewer):
    """What the lab feed calls with the messages that a visitor had the lab send."""
    def may_use_model() -> bool:
        """Asked only when there is something to explain. Without a model a person still sees every unusual result."""
        return _within(app.state.review_limiter, settings.AGENT_REVIEWS_PER_DAY)

    async def look(who: str, raw_messages: List[str], compare_with: Sequence[str] = ()) -> List[Dict[str, Any]]:
        paused = (await _controls(reviewer.store, who))["paused"]

        async def one(control_id: str) -> Optional[Dict[str, Any]]:
            try:
                return await reviewer.review(control_id, who, (lambda: False) if paused else may_use_model, compare_with,
                                             may_ask_second=not paused)
            except Exception:  # The results are stored, and the other messages still count
                logger.exception("A new result could not be reviewed")
                return None

        ids = dict.fromkeys(filter(None, map(control_id_of, raw_messages)))
        return [found for found in await asyncio.gather(*map(one, ids)) if found]
    return look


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
    real = is_real(settings)
    model = make_model(settings)
    # For short texts that somebody waits for, and can do without
    quick = make_model(settings, quick=True) if real else model
    app.state.match_check_workflows = GitHubWorkflows(
        [w.strip() for w in settings.MATCH_CHECK_WORKFLOWS.split(",") if w.strip()], CHECK_AUDIENCE)
    app.state.agent_limiter = RateLimiter("Too many cases. Please wait a minute and try again.")
    app.state.agent_controls_limiter = RateLimiter("Too many changes. Please wait a minute and try again.")
    jev = Jev(settings.TYPESAFE_API_KEY) if real and settings.TYPESAFE_API_KEY else None
    opinion_limiter = RateLimiter()
    allowed = access(settings.AGENT_SERVICE_URL, settings.AGENT_SERVICE_APP_KEY, settings.AGENT_SERVICE_PASS_KEY)
    service = ServiceClient(allowed.url, allowed.app_key) if allowed else None
    async with _open_store(app.state.store) as store:
        second = SecondOpinions(jev, store, lambda: _within(opinion_limiter, settings.AGENT_SECOND_OPINIONS_PER_DAY)) if jev else None
        parts = (PatientRecord(app.state.store), store, model, Limits(settings.AGENT_MAX_MODEL_CALLS, settings.AGENT_MAX_COST_USD))
        more = {"on_rest": lambda case: messages.follow_case(store, case), "second": second}
        app.state.agents = ServiceRunner(*parts, service=service, **more) if service else Runner(*parts, **more)
        app.state.agent_tools = AgentTools(allowed.pass_key, *parts[:2], lambda who: _controls(store, who)) if service else None
        app.state.agent_model = ModelForService(allowed.app_key) if service and not real else None  # The service may ask it, at no cost
        app.state.review_limiter = RateLimiter()
        reviewer = Reviewer(PatientRecord(app.state.store), store, quick, second, settings.AGENT_WIDER_WORD_CHECKS)
        app.state.new_results = _on_new_results(app, reviewer)
        app.state.quick_model = quick if real else None
        left_behind = asyncio.create_task(app.state.agents.stop_left_behind()) if service else None
        logger.info("Agents use the model %s, and keep their cases in %s. Loop: %s", model.name, store.name, app.state.agents.loop(max(VERSIONS)))
        try:
            yield
        finally:
            if real:
                await model.close()
                await quick.close()
            if jev:
                await jev.close()
            if service:
                left_behind.cancel()
                await asyncio.gather(left_behind, return_exceptions=True)
                await service.close()


outside = APIRouter()  # For the agent service only
outside.include_router(service_router)
outside.include_router(model_router)
feature = Feature("agents", router, lifespan, outside=outside)
