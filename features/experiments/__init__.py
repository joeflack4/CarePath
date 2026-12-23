"""Experiments: what was tested, when, every conversation, how it was judged. See docs/design-experiments.md."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, Optional

import yaml
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings

from carepath_common.access import require_admin
from features.agents.model import HostedModel
from features.base import Feature
from features.experiments import chat_facts, chat_scope, scope_judge
from features.experiments.base import Experiment
from features.experiments.budget import Budget
from features.experiments.chat import open_chat
from features.experiments.proof import HEADER, GitHubWorkflows, NotAllowed
from features.experiments.recorded import recorded_tests
from features.experiments.runner import Limits, NotNow, Runner

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(require_admin)])

EXPERIMENTS = (chat_scope.EXPERIMENT, chat_facts.EXPERIMENT)


class Settings(BaseSettings):
    # Who may start and continue runs: workflow files on GitHub with their branch, comma-separated. Empty: nobody
    EXPERIMENT_WORKFLOWS: str = ""
    EXPERIMENT_OPEN: bool = False  # Any admin may, for a copy on your own computer. Has no effect on Cloud Run
    # For all runs together. Ask Joe before raising them
    EXPERIMENT_DAILY_USD: float = 0.05
    EXPERIMENT_RUNS_PER_DAY: int = 12
    EXPERIMENT_MAX_SESSIONS: int = 200  # For one run
    EXPERIMENT_AT_ONCE: int = 4  # Questions in one step
    EXPERIMENT_KEEP_RUNS: int = 300  # After that no run starts. Nothing is deleted by itself
    HF_API_TOKEN: str = ""  # For the model that judges, where code can't
    K_REVISION: str = "local"  # Cloud Run sets it. It names one deploy

    class Config:
        env_file = ".env"
        case_sensitive = True
        extra = "ignore"


settings = Settings()


# What is acceptable and what we aim for, by measure. Only shown: nothing here changes how a run is asked or judged
TARGETS = yaml.safe_load((Path(__file__).parents[2] / "agent-metrics.yaml").read_text(encoding="utf-8"))


# Recorded tests whose measures are the ones that agent-metrics.yaml means. The early chat tests share ids with the chat-facts
# experiment, but asked other questions and judged them otherwise, so they aren't held against its values
WITH_TARGETS = ("lost-results", "rate-limits")


def _targets(measure_id: str) -> Optional[Dict[str, Any]]:
    entry = TARGETS["metrics"].get(measure_id)
    if not entry:
        return None
    defaults = TARGETS.get("defaults") or {}
    return {
        "acceptable": entry["acceptable"], "target": entry.get("target"), "better": entry["better"],
        "proposed": entry.get("status", defaults.get("status", "proposed")) == "proposed",
        "min_samples": entry.get("min_samples", defaults.get("min_samples", 30)), "critical": bool(entry.get("critical")),
    }


def _describe(runner: Runner, experiment: Experiment, runs) -> Dict[str, Any]:
    """An experiment, with its newest run and its newest numbers for each part."""
    mine = [run for run in runs if run["experiment"] == experiment.id]
    return {
        "id": experiment.id, "title": experiment.title, "question": experiment.question, "subject": experiment.subject,
        "about": experiment.about, "limits": experiment.limits,
        "questions_version": experiment.questions_version, "judge_version": experiment.judge_version,
        "measures": [{"id": m.id, "title": m.title, "success": m.success, "judged_by": m.judged_by, "targets": _targets(m.id)}
                     for m in experiment.measures],
        "parts": [{
            "id": part.id, "title": part.title, "about": part.about, "purpose": part.purpose, "sessions": len(part.questions),
            "expected_usd": runner.expected_usd(experiment, part.id, runs),
            "latest": next((run for run in mine if run["part"] == part.id and run["counted"]), None),
        } for part in experiment.parts],
        "runs": len(mine), "last_run": mine[0] if mine else None,
    }


async def _status(runner: Runner) -> Dict[str, Any]:
    why_not = runner.why_not()
    return {
        "can_run": why_not is None, "why_not": why_not,
        "real_model": bool(runner.chat and runner.chat.costs_money),
        "model": runner.chat.versions()["model"] if runner.chat else None,
        "survives_restart": runner.store.name != "memory",
        "limits": {**await runner.budget.status(), "sessions_per_run": runner.limits.sessions},
    }


def _experiment(runner: Runner, id: str) -> Experiment:
    if id not in runner.experiments:
        raise HTTPException(status_code=404, detail="There is no such experiment")
    return runner.experiments[id]


async def _run(runner: Runner, id: str) -> Dict[str, Any]:
    run = await runner.run(id)
    if not run:
        raise HTTPException(status_code=404, detail="There is no such run")
    return run


@router.get("")
async def list_experiments(request: Request):
    runner = request.app.state.experiments
    runs = await runner.runs()
    return {"items": [_describe(runner, e, runs) for e in runner.experiments.values()], **await _status(runner)}


@router.get("/recorded")
def list_recorded():
    """The tests that were run before experiments or beside them, from their files. Before "/{id}", which would take it."""
    return {"items": [{**test, "groups": [{**group, "rows": [
        {**row, "measures": [{**m, "targets": _targets(m["id"]) if test["id"] in WITH_TARGETS else None} for m in row["measures"]]}
        for row in group["rows"]]} for group in test["groups"]]} for test in recorded_tests()]}


@router.get("/{id}")
async def get_experiment(id: str, request: Request):
    """One experiment with all its runs, newest first. A chart over time needs nothing else."""
    runner = request.app.state.experiments
    experiment = _experiment(runner, id)
    runs = await runner.runs(id)
    return {"experiment": _describe(runner, experiment, runs), "runs": runs, **await _status(runner)}


class Start(BaseModel):
    experiment: str = Field(max_length=50)
    part: str = Field(max_length=50)


async def may_run(request: Request) -> Dict[str, str]:
    """FastAPI dependency: what starts or continues a run. Being signed in as the admin isn't enough, because anyone can be."""
    if settings.EXPERIMENT_OPEN and settings.K_REVISION == "local":
        return {"kind": "local"}
    try:
        return await request.app.state.experiment_workflows.check(request.headers.get(HEADER, ""))
    except NotAllowed as error:
        logger.warning("Somebody without permission tried to run an experiment: %s", error)
        raise HTTPException(status_code=403, detail="Only the owner of this app can start or continue a run")


def _refuse(error: NotNow) -> HTTPException:
    return HTTPException(status_code=429 if error.over_limit else 409, detail=str(error))


@router.post("/runs", status_code=201)
async def start_run(body: Start, request: Request, started_by: Dict[str, str] = Depends(may_run)):
    """Start a run from the fixed list. It asks nothing yet: ask for its steps."""
    runner = request.app.state.experiments
    experiment = _experiment(runner, body.experiment)
    if not experiment.part(body.part):
        raise HTTPException(status_code=404, detail="There is no such part")
    try:
        return runner.view(await runner.start(experiment, body.part, started_by))
    except NotNow as error:
        raise _refuse(error)


@router.post("/runs/{id}/step", dependencies=[Depends(may_run)])
async def step(id: str, request: Request):
    """Ask the next few questions of a run. Repeat until its state is "finished" or there is a problem."""
    runner = request.app.state.experiments
    try:
        return await runner.step(await _run(runner, id))
    except NotNow as error:
        raise _refuse(error)


@router.get("/runs/{id}")
async def get_run(id: str, request: Request):
    """A run and its sessions, without their conversations."""
    runner = request.app.state.experiments
    run = await _run(runner, id)
    return {"run": runner.view(run), "sessions": await runner.sessions(id)}


@router.get("/runs/{id}/sessions/{n}")
async def get_session(id: str, n: int, request: Request):
    """One conversation, how it was judged, and the record that the chat had."""
    session = await request.app.state.experiments.session(id, n)
    if not session:
        raise HTTPException(status_code=404, detail="There is no such session")
    return session


@asynccontextmanager
async def lifespan(app):
    store = app.state.agents.store  # The agents' database, or memory if there is none
    app.state.experiment_workflows = GitHubWorkflows([w.strip() for w in settings.EXPERIMENT_WORKFLOWS.split(",") if w.strip()])
    live = settings.K_REVISION != "local"
    chat = open_chat(app)
    judge_model = HostedModel(scope_judge.JUDGE_MODEL, settings.HF_API_TOKEN, scope_judge.JUDGE_REASONING,
                              fallbacks=scope_judge.JUDGE_PROVIDERS) if chat and chat.costs_money and settings.HF_API_TOKEN else None
    app.state.experiments = Runner(
        store, chat, EXPERIMENTS, Budget(store, settings.EXPERIMENT_DAILY_USD, settings.EXPERIMENT_RUNS_PER_DAY),
        Limits(settings.EXPERIMENT_MAX_SESSIONS, settings.EXPERIMENT_AT_ONCE, settings.EXPERIMENT_KEEP_RUNS),
        app_version=settings.K_REVISION, live=live, judge_model=judge_model,
    )
    logger.info("Experiments keep their results in %s", store.name)
    try:
        yield
    finally:
        if judge_model:
            await judge_model.close()


feature = Feature("experiments", router, lifespan)
