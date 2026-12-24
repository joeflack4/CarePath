"""
Test cases that a visitor made from a case that went wrong. Running one tries every version of the agent on the same problem.

Each run gets a throwaway copy of the data, so all tools work and nothing real changes. It uses the app's own loop for every version, so
that only the version differs. A script answers the approvals as the person did in the case. See docs/design-agents.md.
"""
import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List

from features.agents.model import Model
from features.agents.runner import VERSIONS, Limits, Runner, normal_controls
from features.agents.scenarios import BY_ID, Scenario
from features.patient_record.record import CAREPATH, PatientRecord
from features.patient_record.resources import patient
from features.patient_record.synthetic import CHILDREN
from service_db_api.db.base import DataStore, DuplicateRecordError, Record
from service_db_api.db.memory import MemoryStore

TESTS = "agent_tests"
KEEP = 500  # For all visitors together. The oldest go first
SHOWN = ("version", "agent_version", "model", "state", "outcome", "said", "confirmed", "right", "false_success", "refused_claims", "approvals",
         "approvals_refused", "model_calls", "cost_usd", "seconds", "summary", "expected", "model_failed", "started_at")


def why_not(case: Record) -> str:
    """Why this case can't become a test case, or nothing."""
    if not case["scenario"]:  # It came from a patient's request
        return "Nobody knows the right ending of a case like this, so it can't become a test case"
    if case["state"] not in ("done", "stopped") or case["right"] is None:
        return "Only a case that has ended can become a test case"
    if case["model_failed"]:
        return "The model's provider had trouble during this case, which says nothing about the agent"
    if case["right"]:
        return "This case ended right. A test case is made from one that went wrong"
    return "" if case["scenario"] in BY_ID else "What this case was about isn't in the app any more"


def _ending(case: Record) -> Dict[str, Any]:
    """How a case ended, without its steps."""
    return {**{name: case.get(name) for name in SHOWN}, "check": (case["confirmation"] or {}).get("detail"),
            "wrong": next((step["wrong"] for step in case["steps"] if step.get("wrong")), None)}


def _asked_for(tool: str, args: Dict[str, str]) -> str:
    """What an approval was about. The number of the lab's message is another one in each run."""
    return f"{args['local_code']} is {args['standard_code']}" if tool == "add_code_match" else tool


async def save(store: DataStore, case: Record) -> Record:
    """Make a test case from a case. Doing it again returns the same one."""
    key = f"{case['visitor']}:{case['id']}"
    test = {
        "id": uuid.uuid4().hex, "key": key, "visitor": case["visitor"], "case_id": case["id"], "scenario": case["scenario"], "title": case["title"],
        "request": case["request"], "planted_fault": case["planted_fault"], "expected": BY_ID[case["scenario"]].ends, "before": _ending(case),
        "answers": [{"to": _asked_for(step["tool"], step["args"]), "approved": step["approved"]} for step in case["steps"] if step["kind"] == "approval"],
        "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "ran_at": None, "runs": [],
    }
    try:
        await store.insert(TESTS, test)
    except DuplicateRecordError:
        return await store.find_one(TESTS, {"key": key})
    for old in await store.find(TESTS, sort_desc="created_at", skip=KEEP):
        await store.delete_one(TESTS, {"id": old["id"]})
    return test


def _answer(scenario: Scenario, answers: Dict[str, bool], tool: str, args: Dict[str, str]) -> bool:
    """As the person answered in the case. For what they weren't asked: yes only to the right match."""
    asked = _asked_for(tool, args)
    if asked in answers:
        return answers[asked]
    return tool != "add_code_match" or scenario.right_matches.get(args["local_code"]) == args["standard_code"]


async def _try(test: Record, version: int, model: Model, limits: Limits) -> Dict[str, Any]:
    scenario, answers = BY_ID[test["scenario"]], {answer["to"]: answer["approved"] for answer in test["answers"]}
    store = MemoryStore("")  # Empty, and gone afterwards
    record = PatientRecord(store)
    for child in CHILDREN:
        await record.add_patient(patient(child.mrn, child.family, child.given, child.birth_date, child.sex), CAREPATH)

    async def controls() -> Dict[str, Any]:
        return normal_controls()

    runner = Runner(record, store, model, limits)
    case = await runner.start(scenario, version, "test", controls)
    while case["state"] == "waiting":
        pending = case["pending"]
        case = await runner.decide(case, pending["id"], _answer(scenario, answers, pending["tool"], pending["args"]), "Script", controls)
    return _ending(case)


async def run(store: DataStore, test: Record, model: Model, limits: Limits) -> Record:
    """Try every version, at the same time, and keep how each ended."""
    runs: List[Dict[str, Any]] = await asyncio.gather(*(_try(test, version, model, limits) for version in VERSIONS))
    changes = {"runs": runs, "ran_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds")}
    return await store.update_one(TESTS, {"id": test["id"]}, changes) or {**test, **changes}


def public(test: Record) -> Dict[str, Any]:
    return {name: value for name, value in test.items() if name not in ("_id", "key", "visitor")}
