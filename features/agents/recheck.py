"""
Check a code match again, some time after it was approved. By fixed rules, without a model. It changes nothing in the record.

Two questions: do the lab's name and unit still fit the standard test by the rules of today, and do the results read with the match look
like that test, compared with the patient's other results of it? A match that looks wrong gets one item in the queue of the visitor whose
case it is, where it can be undone. Every check is kept in the audit trail. See docs/design-agents.md.
"""
import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from features.agents import audit
from features.agents.desk import ACTIONS, Desk
from features.agents.messages import QUEUE, ask_person
from features.agents.review import big_change, place_of
from features.agents.runner import CASES
from features.agents.undo import ENDED, affected, matches_of
from features.lab_feed.catalog import BY_LOINC
from features.lab_feed.hl7 import Hl7Error, Message
from features.patient_record.record import LABS, PatientRecord
from service_db_api.db.base import DataStore, DuplicateRecordError, Record

logger = logging.getLogger(__name__)

DAYS = (7, 30)  # After a match was approved
LOOKS_WRONG, NO_PROBLEM, GONE = "looks_wrong", "no_problem_found", "results_gone"
# Of what Desk.evidence checks, the parts that a rule of today can change
RULES = ("The standard test exists", "The lab's name for the test fits", "The unit fits")
NO_RESULTS = "The results are no longer there"


class _KeptDesk(Desk):
    """A desk that can still read the lab's message when the record has lost it: the case keeps a copy of its own."""

    async def messages(self, order: str) -> List[Dict[str, Any]]:
        if found := await super().messages(order):
            return found
        raw = self.case["raw"]
        if not raw or order != self.case["order"]:
            return []
        try:
            id = Message(raw).first("MSH").field(10)
        except Hl7Error:
            return []
        return [{"control_id": id, "raw": raw, "mrn": self.case["mrn"], "status": "processed", "error": None, "received_at": ""}]


async def check_matches(record: PatientRecord, store: DataStore, at: datetime) -> Dict[str, int]:
    """
    Check every match that is due at `at` and hasn't been checked for that day yet, so that a missed run is caught up.

    Returns counts only. `still_open` are cases with a match that is due, which can't be undone until they end: they are left for later.
    """
    counts = {"checked": 0, LOOKS_WRONG: 0, NO_PROBLEM: 0, GONE: 0, "still_open": 0, "failed": 0}
    for found in await store.find(CASES, leave_out=("messages", "queue")):
        try:
            if not await _due(store, found, at):
                continue
            if found["state"] not in ENDED:
                counts["still_open"] += 1
                continue
            async with record.lock([f"undo:{found['id']}"]):  # So that nothing is undone halfway through a check
                case = await store.find_one(CASES, {"id": found["id"]})
                for match, days in await _due(store, case, at) if case else []:
                    finding = await _check(record, store, case, match, days, at)
                    counts["checked"] += 1
                    counts[finding] += 1
        except Exception:  # The others still get theirs, and this one is tried again next time
            logger.exception("The matches of case %s could not be checked", found["id"])
            counts["failed"] += 1
    logger.info("Code matches checked again: %s", counts)
    return counts


def _key(case: Record, match: Dict[str, Any], days: int) -> str:
    return f"{case['id']}:check:{match['local_code']}:{match['standard_code']}:{days}"


async def _due(store: DataStore, case: Record, at: datetime) -> List[Tuple[Dict[str, Any], List[int]]]:
    """The case's matches that are still in force and old enough, each with the days it hasn't been checked for."""
    due = []
    for match in {m["local_code"]: m for m in matches_of(case)}.values():  # A later match of a code replaces the earlier one
        if match["undone"] and match["undone"]["finished"]:
            continue
        age = at - datetime.fromisoformat(match["at"])
        days = [d for d in DAYS if age >= timedelta(days=d) and not await store.find_one(ACTIONS, {"key": _key(case, match, d)})]
        if days:
            due.append((match, days))
    return due


async def _check(record: PatientRecord, store: DataStore, case: Record, match: Dict[str, Any], days: List[int], at: datetime) -> str:
    """Check one match, tell a person if it looks wrong, and write it down. Returns the finding."""
    results = await affected(record, case, match)
    rules = await _KeptDesk(record, store, case).evidence(match["message_id"], match["local_code"], match["standard_code"])
    readable = any(e["check"] == "The lab's message uses this code" and e["ok"] for e in rules)
    problems = [f"{e['check']}: no. {e['detail']}." for e in rules if e["check"] in RULES and not e["ok"]] if readable else []
    unlike, unsaid = await _compare(record, case, match, results)
    problems += unlike

    if problems:
        finding, detail = LOOKS_WRONG, " ".join(problems) + ("" if results else f" {NO_RESULTS}.")
    elif not results:
        finding = GONE
        detail = f"{NO_RESULTS}, so their values couldn't be compared. " + (
            "The lab's name and unit still fit the test." if readable else "Nor is the lab's message, so its name and unit couldn't be checked.")
    else:
        finding = NO_PROBLEM
        detail = " ".join(["The lab's name and unit still fit the test." if readable else "The lab's name and unit couldn't be checked.", unsaid])

    if problems:
        await _tell(store, case, match, max(days), problems, detail)
    await audit.checked(store, case, match, max(days), finding, detail, results)
    for d in days:  # Last, so that a check that was cut short is made again
        try:
            await store.insert(ACTIONS, {"key": _key(case, match, d), "case": case["id"], "state": "done",
                                         "result": {"finding": finding, "at": at.isoformat()}})
        except DuplicateRecordError:
            pass
    return finding


async def _compare(record: PatientRecord, case: Record, match: Dict[str, Any], results: List[Record]) -> Tuple[List[str], str]:
    """
    Do the results read with the match look like this test? Returns what doesn't, and else what can be said.

    Each is compared with the patient's other result of the same test that is nearest in time, by the lab review's fixed rules.
    """
    test = BY_LOINC.get(match["standard_code"])
    if not test or not results:
        return [], ""
    ours = {r["id"] for r in results}
    others = [r["resource"] for r in await record.observations(case["mrn"], LABS)
              if r["id"] not in ours and r["resource"]["code"]["coding"][0]["code"] == test.loinc
              and r["resource"].get("valueQuantity", {}).get("unit") == test.unit]
    problems, compared, alone = [], 0, 0
    for result in (r["resource"] for r in results):
        if "valueQuantity" not in result:
            continue
        value, taken = result["valueQuantity"]["value"], datetime.fromisoformat(result["effectiveDateTime"])
        limits = (result.get("referenceRange") or [{}])[0]
        low, high = limits.get("low", {}).get("value", test.low), limits.get("high", {}).get("value", test.high)
        shown = f"{test.name.split(' [')[0]} {value:g} {test.unit}"
        if not others:
            alone += 1
            if place_of(value, test.low, test.high)[2]:  # By the range of the test that it's read as
                problems.append(f"{shown} is far outside the usual range of this test, and there's no other result to compare with.")
            continue
        compared += 1
        nearest = min(others, key=lambda o: abs(datetime.fromisoformat(o["effectiveDateTime"]) - taken))["valueQuantity"]["value"]
        if big_change(value, low, high, nearest):
            problems.append(f"{shown} is a big change from {nearest:g}, the patient's nearest other result.")
        elif place_of(value, low, high)[2] and not any(place_of(o["valueQuantity"]["value"], low, high)[2] for o in others):
            problems.append(f"{shown} is far outside its range, and no other result of the patient is.")
    if compared:
        return problems, "Compared with the patient's other results, the values look like it."
    if alone:
        return problems, "There is no other result of this test to compare with, and no value is far outside its usual range."
    return problems, "The values are words, not numbers, so they weren't compared."


async def _tell(store: DataStore, case: Record, match: Dict[str, Any], days: int, problems: List[str], detail: str) -> None:
    """One item for each match. One that a person has closed is opened again only for a reason it didn't give before."""
    ref = f"check:{case['id']}:{match['local_code']}:{match['standard_code']}"
    earlier = await store.find_one(QUEUE, {"key": f"{case['visitor']}:{ref}"})
    if earlier and earlier["state"] == "closed" and set(problems) <= set(earlier["check"]["problems"]):
        return
    await ask_person(
        store, case["visitor"], "check", ref, mrn=case["mrn"], patient_name=case["patient_name"], case_id=case["id"],
        title=f"A code match looks wrong: {match['local_code']} read as {match['test']}",
        reason=f"Checked {days} days after it was approved. {detail}",
        check={"local_code": match["local_code"], "standard_code": match["standard_code"], "problems": problems},
    )
